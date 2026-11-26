"""Episode state and event records, independent of I/O or feature extraction."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from config.habits import HabitConfig
from detection.base import HabitType


class HabitState(StrEnum):
    NORMAL = "NORMAL"
    CANDIDATE = "CANDIDATE"
    DETECTED = "DETECTED"
    UNKNOWN = "UNKNOWN"


class ScoreType(StrEnum):
    RULE_SCORE = "rule_score"
    ML_PROBABILITY = "ml_probability"


@dataclass(frozen=True)
class Decision:
    matched: bool | None
    reason: str
    score: float | None = None
    score_type: ScoreType = ScoreType.RULE_SCORE
    cycle_times: tuple[float, ...] = ()
    cycle_axis: str | None = None


@dataclass(frozen=True)
class LiveHabitEvent:
    event_id: str
    habit_type: HabitType
    side: str
    started_at: datetime
    detected_at: datetime
    ended_at: datetime | None
    duration_seconds: float
    detection_score: float
    score_type: ScoreType
    status: str = "active"
    end_reason: str | None = None
    repetition_count: int = 0

    def as_json(self) -> dict:
        values = asdict(self)
        for name in ("started_at", "detected_at", "ended_at"):
            value = values[name]
            values[name] = value.isoformat() if value is not None else None
        values["duration_seconds"] = round(self.duration_seconds, 3)
        return values


class Episode:
    """One stream of observations for one behavior and one anatomical side."""

    def __init__(self, habit_type: HabitType, side: str) -> None:
        self.habit_type = habit_type
        self.side = side
        self.state = HabitState.UNKNOWN
        self.reason = "awaiting_frame"
        self.count = 0
        self.repetitions = 0
        self.event: LiveHabitEvent | None = None
        self.counted = False
        self.candidate_at: float | None = None
        self.normal_at: float | None = None
        self.lost_at: float | None = None
        self.last_match: float | None = None
        self.last_observed_at: datetime | None = None
        self.last_cycle = 0.0
        self.cycle_axis: str | None = None

    def reset_statistics(self) -> None:
        self.count = self.repetitions = 0
        self.counted = False

    def finish(self, reason: str, state: HabitState = HabitState.UNKNOWN) -> LiveHabitEvent | None:
        event = self.event
        completed = None
        if event is not None:
            status = "unobservable" if reason == "tracking_lost" else "ended"
            if reason == "nail_priority":
                status = "reclassified"
            completed = replace(event, ended_at=self.last_observed_at, status=status, end_reason=reason)
        self.state, self.reason = state, reason
        self.event = None
        self.counted = False
        self.candidate_at = self.normal_at = self.lost_at = self.last_match = None
        self.cycle_axis = None
        self.last_observed_at = None
        return completed

    def update(self, now: float, decision: Decision, config: HabitConfig,
               anchor: datetime) -> tuple[LiveHabitEvent, ...]:
        ended = []
        if self.lost_at is not None and now - self.lost_at + 1e-9 >= config.lost_s:
            previous = self.finish("tracking_lost")
            if previous is not None:
                ended.append(previous)
        self.reason = decision.reason
        if decision.matched is None:
            self.state = HabitState.UNKNOWN
            self.candidate_at = self.normal_at = self.last_match = None
            if self.lost_at is None:
                self.lost_at = now
            return tuple(ended)
        self.lost_at = None

        if not decision.matched:
            self.candidate_at = self.last_match = None
            if self.normal_at is None:
                self.normal_at = now
            if self.event is None:
                self.state = HabitState.NORMAL
            elif now - self.normal_at + 1e-9 >= config.release_s:
                previous = self.finish("normal", HabitState.NORMAL)
                if previous is not None:
                    ended.append(previous)
            else:
                self.state = HabitState.DETECTED
            return tuple(ended)

        self.normal_at = None
        utc_now = anchor + timedelta(seconds=now)
        if self.event is None:
            if self.candidate_at is None:
                self.candidate_at = now
            elapsed = now - self.candidate_at
            if elapsed + 1e-9 < config.confirm_s:
                self.state = HabitState.CANDIDATE
                return tuple(ended)
            self.event = LiveHabitEvent(
                event_id=uuid4().hex, habit_type=self.habit_type, side=self.side,
                started_at=anchor + timedelta(seconds=self.candidate_at), detected_at=utc_now,
                ended_at=None, duration_seconds=elapsed, detection_score=decision.score or 0.0,
                score_type=decision.score_type,
            )
            self.last_cycle = self.candidate_at
            self.cycle_axis = decision.cycle_axis
            self.count += 1
            self.counted = True
        elif self.last_match is not None:
            self.event = replace(self.event, duration_seconds=self.event.duration_seconds + now - self.last_match)

        self.state = HabitState.DETECTED
        self.last_match = now
        # A different axis may report a different phase of the same motion.
        if self.cycle_axis != decision.cycle_axis:
            self.cycle_axis = decision.cycle_axis
            self.last_cycle = now
        new_cycles = [t for t in decision.cycle_times if t > self.last_cycle + 1e-9]
        if new_cycles:
            self.last_cycle = new_cycles[-1]
            if self.counted:
                self.repetitions += len(new_cycles)
        self.event = replace(self.event, repetition_count=self.event.repetition_count + len(new_cycles))
        self.last_observed_at = utc_now
        return tuple(ended)
