"""Durable notification outbox and local alert policy."""

from dataclasses import asdict
from datetime import datetime, timedelta
import json
from pathlib import Path

from config.alerts import ALERT_HABITS, AlertPolicy
from database.storage import connect, utc_text


class NotificationStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load_policy(self, defaults: AlertPolicy) -> AlertPolicy:
        with connect(self.path) as db:
            saved = db.execute("SELECT policy_json FROM alert_settings WHERE id = 1").fetchone()
        return defaults.revised(json.loads(saved[0])) if saved is not None else defaults

    def save_policy(self, policy: AlertPolicy, now: datetime) -> None:
        with connect(self.path) as db:
            db.execute("""INSERT INTO alert_settings (id, policy_json) VALUES (1, ?)
                          ON CONFLICT(id) DO UPDATE SET policy_json = excluded.policy_json""",
                       (json.dumps(asdict(policy)),))
            cancellation = """UPDATE notifications SET status = 'cancelled', reason = 'disabled', updated_at = ?
                              WHERE status = 'pending'"""
            timestamp = utc_text(now)
            if policy.enabled:
                db.executemany(cancellation + " AND habit_type = ?",
                               [(timestamp, habit) for habit in ALERT_HABITS if not policy.rule(habit).enabled])
            else:
                db.execute(cancellation, (timestamp,))

    def queue_test(self, mode: str, now: datetime) -> int:
        timestamp = utc_text(now)
        with connect(self.path) as db:
            result = db.execute(
                """INSERT INTO notifications (kind, mode, status, created_at, updated_at, next_attempt_at)
                   VALUES ('test', ?, 'pending', ?, ?, ?)""", (mode, timestamp, timestamp, timestamp),
            )
            return result.lastrowid

    def claim(self, mode: str, policy: AlertPolicy, now: datetime) -> dict | None:
        timestamp = utc_text(now)
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            while row := db.execute(
                """SELECT id, kind, habit_type, side, attempts, mode FROM notifications
                   WHERE status = 'pending' AND next_attempt_at <= ? ORDER BY next_attempt_at, id LIMIT 1""",
                (timestamp,),
            ).fetchone():
                if (row["mode"] == mode and policy.enabled and
                        (row["kind"] == "test" or policy.rule(row["habit_type"]).enabled)):
                    db.execute("UPDATE notifications SET status = 'sending', attempts = attempts + 1, updated_at = ? "
                               "WHERE id = ?", (timestamp, row["id"]))
                    return {**dict(row), "attempts": row["attempts"] + 1}
                db.execute("UPDATE notifications SET status = 'cancelled', reason = 'disabled', updated_at = ? "
                           "WHERE id = ?", (timestamp, row["id"]))
        return None

    def finish(self, notification_id: int, status: str, reason: str | None,
               now: datetime, delay_seconds: float = 0) -> None:
        with connect(self.path) as db:
            db.execute("""UPDATE notifications SET status = ?, reason = ?, updated_at = ?, next_attempt_at = ?
                          WHERE id = ? AND status = 'sending'""",
                       (status, reason, utc_text(now), utc_text(now + timedelta(seconds=delay_seconds)),
                        notification_id))
