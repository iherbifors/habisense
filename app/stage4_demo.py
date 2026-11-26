"""Exercise persistence, statistics and dry-run notifications in a disposable DB."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.stage4 import Stage4Runtime
from config.alerts import ALERT_HABITS, AlertConfig
from database.statistics import HabitStatistics, HistoryQuery, SEOUL, history
from detection.base import HabitType
from detection.habit_events import LiveHabitEvent, ScoreType


def stage4_demo() -> dict:
    now = datetime.now(UTC)
    start = now - timedelta(seconds=10)
    with TemporaryDirectory(prefix="habisense-stage4-demo-") as temporary:
        path = Path(temporary) / "demo.sqlite3"
        with Stage4Runtime(path, AlertConfig(), clock=lambda: now, background=False) as runtime:
            for habit, side in zip(ALERT_HABITS, ("left", "right", "left")):
                repetitions = 12 if habit == HabitType.LEG_SHAKING else 0
                active = LiveHabitEvent(uuid4().hex, habit, side, start, start + timedelta(seconds=.5),
                                        None, 8, .8, ScoreType.RULE_SCORE, repetition_count=repetitions)
                runtime.observe(active, now - timedelta(seconds=2), True)
                ended = replace(active, ended_at=now, duration_seconds=10, status="ended", end_reason="normal")
                runtime.observe(ended, now, False)
            while runtime.dispatch_one():
                pass
            stats = HabitStatistics(path).period(start.astimezone(SEOUL).date(), now.astimezone(SEOUL).date())
            return {"demo": True, "mode": "dry_run", "events": history(path, HistoryQuery()),
                    "statistics": stats, "notifications": history(path, HistoryQuery(), notifications=True)}
