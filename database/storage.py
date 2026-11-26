"""SQLite connections, atomic migration and event persistence."""

from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3

from detection.habit_events import LiveHabitEvent


SCHEMA_VERSION = 1
LEGACY_COLUMNS = {"id", "habit_type", "started_at", "ended_at", "duration_seconds",
                  "repetition_count", "created_at"}


def utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("UTC로 변환할 수 있는 시각이 필요합니다.")
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _legacy_time(text: str) -> str:
    value = datetime.fromisoformat(text)
    return utc_text(value if value.tzinfo is not None else value.replace(tzinfo=UTC))


@contextmanager
def connect(path: Path):
    with closing(sqlite3.connect(path, timeout=1.0)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db


def initialize_database(path: Path) -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        columns = {row["name"] for row in db.execute("PRAGMA table_info(habit_events)")}
        if version != 0 or (columns and columns != LEGACY_COLUMNS):
            raise ValueError("지원하지 않는 습관 DB 스키마입니다.")
        if columns:
            db.execute("ALTER TABLE habit_events RENAME TO habit_events_legacy")
            db.execute("DROP INDEX IF EXISTS idx_habit_events_type_started")
        for statement in schema.split(";"):
            if statement.strip():
                db.execute(statement)
        if columns:
            _migrate_legacy(db)
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _migrate_legacy(db: sqlite3.Connection) -> None:
    for row in db.execute("SELECT * FROM habit_events_legacy"):
        ended = _legacy_time(row["ended_at"])
        db.execute(
            """INSERT INTO habit_events
               (id, event_id, habit_type, side, started_at, ended_at, last_observed_at,
                duration_seconds, repetition_count, status, end_reason, created_at)
               VALUES (?, ?, ?, 'unknown', ?, ?, ?, ?, ?, 'ended', 'legacy', ?)""",
            (row["id"], f"legacy-{row['id']}", row["habit_type"], _legacy_time(row["started_at"]),
             ended, ended, row["duration_seconds"], row["repetition_count"],
             _legacy_time(row["created_at"])),
        )
    db.execute("DROP TABLE habit_events_legacy")


class EventStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        initialize_database(path)

    def record(self, event: LiveHabitEvent, observed_at: datetime, now: datetime, *,
               alert_mode: str | None = None, cooldown_seconds: float = 0) -> bool:
        """Commit an observation and its optional warning in the same transaction."""
        timestamp = utc_text(now)
        observed = utc_text(observed_at)
        with connect(self.path) as db:
            cursor = db.execute(
                """INSERT INTO habit_events
                   (event_id, habit_type, side, started_at, detected_at, ended_at, last_observed_at,
                    duration_seconds, repetition_count, detection_score, score_type, status, end_reason, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(event_id) DO UPDATE SET
                       ended_at = excluded.ended_at, last_observed_at = excluded.last_observed_at,
                       duration_seconds = excluded.duration_seconds, repetition_count = excluded.repetition_count,
                       status = excluded.status, end_reason = excluded.end_reason
                   WHERE habit_events.status = 'active'
                     AND habit_events.habit_type = excluded.habit_type AND habit_events.side = excluded.side
                     AND habit_events.started_at = excluded.started_at
                     AND habit_events.last_observed_at <= excluded.last_observed_at
                     AND habit_events.duration_seconds <= excluded.duration_seconds
                     AND habit_events.repetition_count <= excluded.repetition_count""",
                (event.event_id, event.habit_type, event.side, utc_text(event.started_at),
                 utc_text(event.detected_at), utc_text(event.ended_at) if event.ended_at else None,
                 observed, event.duration_seconds, event.repetition_count, event.detection_score,
                 event.score_type, event.status, event.end_reason, timestamp),
            )
            if cursor.rowcount and event.status == "reclassified":
                db.execute("""UPDATE notifications SET status = 'cancelled', reason = 'reclassified', updated_at = ?
                              WHERE event_id = ? AND status = 'pending'""", (timestamp, event.event_id))
            if not cursor.rowcount or event.status != "active" or alert_mode is None:
                return False
            return self._enqueue_alert(db, event, timestamp, utc_text(now - timedelta(seconds=cooldown_seconds)),
                                       alert_mode)

    @staticmethod
    def _enqueue_alert(db: sqlite3.Connection, event: LiveHabitEvent, now: str,
                       cutoff: str, mode: str) -> bool:
        cooling_down = db.execute(
            """SELECT 1 FROM notifications WHERE habit_type = ? AND event_id <> ? AND mode = ?
               AND created_at > ? AND status NOT IN ('cancelled', 'suppressed') LIMIT 1""",
            (event.habit_type, event.event_id, mode, cutoff),
        ).fetchone() is not None
        result = db.execute(
            """INSERT INTO notifications
               (event_id, kind, habit_type, side, mode, status, reason, created_at, updated_at, next_attempt_at)
               VALUES (?, 'habit', ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING""",
            (event.event_id, event.habit_type, event.side, mode,
             "suppressed" if cooling_down else "pending", "cooldown" if cooling_down else None,
             now, now, now),
        )
        return bool(result.rowcount)

    def recover(self, now: datetime) -> None:
        with connect(self.path) as db:
            db.execute("""UPDATE habit_events SET status = 'unobservable', end_reason = 'program_interrupted',
                          ended_at = last_observed_at WHERE status = 'active'""")
            db.execute("""UPDATE notifications SET status = 'uncertain', reason = 'program_interrupted', updated_at = ?
                          WHERE status = 'sending'""", (utc_text(now),))
            db.execute("""UPDATE notifications SET status = 'cancelled', reason = 'program_interrupted', updated_at = ?
                          WHERE status = 'pending'""", (utc_text(now),))
