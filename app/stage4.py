"""Manage one database writer and an independent notification worker."""

from dataclasses import asdict
from datetime import UTC, datetime
import fcntl
import logging
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread

from config.alerts import AlertConfig
from database.notifications import NotificationStore
from database.storage import EventStore, connect, utc_text
from detection.habit_events import LiveHabitEvent
from notifications.ntfy import Delivery, NtfyTransport, message_for


logger = logging.getLogger(__name__)


class Stage4Runtime:
    def __init__(self, path: Path, config: AlertConfig, *, clock=None, transport=None,
                 background: bool = True, demo: bool = False) -> None:
        if demo and config.mode != "dry_run":
            raise ValueError("데모 알림은 Dry Run만 사용할 수 있습니다.")
        self.path = path.resolve()
        self.config = config
        self.clock = clock if clock is not None else lambda: datetime.now(UTC)
        self.transport = transport if transport is not None else NtfyTransport(config)
        self._transport_override = transport
        self.background = background
        self.demo = demo
        self._guard = Lock()
        self._wake = Event()
        self._stop = Event()
        self._checkpoints: dict[str, tuple[datetime, bool]] = {}
        self._thread: Thread | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._owner = self.path.with_suffix(self.path.suffix + ".lock").open("a")
        try:
            try:
                fcntl.flock(self._owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("이 DB를 이미 다른 HabiSense 서버가 사용 중입니다.") from exc
            self.events = EventStore(self.path)
            # Keep streamed history readers from blocking the capture writer.
            with connect(self.path) as db:
                db.execute("PRAGMA journal_mode = WAL").fetchone()
            self.notifications = NotificationStore(self.path)
            self.policy = self.notifications.load_policy(self.config.policy)
            self.events.recover(self.clock())
            if self.background:
                self.start_dispatcher()
        except BaseException:
            self._owner.close()
            raise
        return self

    def start_dispatcher(self) -> None:
        worker = Thread(target=self._dispatch, name="habisense-alerts", daemon=True)
        worker.start()
        self._thread = worker

    def __exit__(self, exc_type, exc, traceback) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is None:
            self._owner.close()
        else:
            self._thread.join(timeout=self.config.timeout_seconds + 1)
            if self._thread.is_alive():
                logger.warning("알림 작업 종료 대기 중입니다. 진행 중인 전송은 재시작 시 복구합니다.")

    def public_settings(self, changes=None) -> dict:
        with self._guard:
            if changes is not None:
                policy = self.policy.revised(changes)
                self.notifications.save_policy(policy, self.clock())
                self.policy = policy
            return {"policy": asdict(self.policy), "mode": self.config.mode,
                    "ntfy_server": self.config.ntfy_server,
                    "timeout_seconds": self.config.timeout_seconds, "max_attempts": self.config.max_attempts}

    def queue_test(self) -> int | None:
        with self._guard:
            if not self.policy.enabled:
                return None
            job = self.notifications.queue_test(self.config.mode, self.clock())
        self._wake.set()
        return job

    def change_delivery(self, config: AlertConfig, persist) -> None:
        with self._guard:
            if self.demo and config.mode != "dry_run":
                raise ValueError("데모 알림은 Dry Run만 사용할 수 있습니다.")
            changed = config != self.config
            persist(changed)
            if changed:
                self.config = config
                self.transport = (self._transport_override if self._transport_override is not None
                                  else NtfyTransport(config))

    def clear_demo_history(self) -> bool:
        if not self.demo:
            raise ValueError("데모 전용 기능입니다.")
        with self._guard, connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM notifications WHERE status = 'sending' LIMIT 1").fetchone():
                return False
            db.execute("DELETE FROM notifications")
            db.execute("DELETE FROM habit_events")
            self._checkpoints.clear()
        return True

    def observe(self, event: LiveHabitEvent, observed_at: datetime, matched: bool) -> None:
        """Save new events, one-second checkpoints, threshold crossings and terminal records."""
        with self._guard:
            checkpoint = self._checkpoints.get(event.event_id)
            attempted = checkpoint[1] if checkpoint else False
            rule = self.policy.rule(event.habit_type)
            warn = (event.status == "active" and matched and self.policy.enabled and rule.enabled and not attempted
                    and event.duration_seconds + 1e-9 >= rule.threshold_seconds)
            if (event.status == "active" and not warn and checkpoint is not None and
                    (observed_at - checkpoint[0]).total_seconds() < 1):
                return
            try:
                self.events.record(event, observed_at, self.clock(), alert_mode=self.config.mode if warn else None,
                                   cooldown_seconds=self.policy.cooldown_seconds)
            except sqlite3.Error:
                logger.exception("습관 이벤트 저장 실패")
                if event.status != "active":
                    self._checkpoints.pop(event.event_id, None)
                return
            if event.status == "active":
                self._checkpoints[event.event_id] = observed_at, attempted or warn
            else:
                self._checkpoints.pop(event.event_id, None)
        if warn:
            self._wake.set()

    def dispatch_one(self) -> bool:
        with self._guard:
            config, transport = self.config, self.transport
            job = self.notifications.claim(config.mode, self.policy, self.clock())
        if job is None:
            return False
        try:
            delivery = transport.send(message_for(job))
        except Exception:
            # Never log library exceptions that could contain credentials or request data.
            delivery = Delivery("uncertain", "transport_exception")
        status, delay = delivery.status, 0
        with self._guard:
            if (config is self.config and delivery.retry_delay is not None
                    and job["attempts"] < config.max_attempts):
                status = "pending"
                delay = max(delivery.retry_delay, 2 ** (job["attempts"] - 1))
            outcome = (job["id"], status, delivery.reason, self.clock(), delay)
            try:
                self.notifications.finish(*outcome)
            except sqlite3.OperationalError:
                # The network outcome is already known. Retry only the SQLite update.
                self.notifications.finish(*outcome)
        return True

    def _dispatch(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    if self.dispatch_one():
                        continue
                except sqlite3.Error:
                    logger.exception("알림 상태 저장 실패")
                self._wake.wait(.5)
                self._wake.clear()
        finally:
            self._owner.close()
