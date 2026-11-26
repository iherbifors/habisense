"""Synthetic event history and a coordinate-only camera substitute."""

from dataclasses import replace
from datetime import datetime, time, timedelta
from math import cos, sin, tau
import time as monotonic_time
from uuid import uuid4

from camera.frame import Frame
from config.alerts import ALERT_HABITS
from config.tracking import TrackingConfig
from database.statistics import SEOUL
from detection.base import HabitType
from detection.habit_events import LiveHabitEvent, ScoreType
from detection.landmarks import (
    FaceLandmarks, Handedness, HandLandmarks, Landmark, MOUTH_INDICES, TrackingResult, YuNetFace,
)


def seed_history(runtime) -> None:
    now = runtime.clock()
    today = now.astimezone(SEOUL).date()
    for days_ago in range(29, -1, -1):
        day = today - timedelta(days=days_ago)
        samples = (5, 8, 4, 7, 5, 9, 6, 0, 4, 8)[days_ago % 10]
        for index in range(samples):
            kind = ALERT_HABITS[(index + days_ago) % len(ALERT_HABITS)]
            start = datetime.combine(day, time(8 + index, (index * 11) % 60), SEOUL)
            if days_ago == 0:
                midnight = datetime.combine(day, time.min, SEOUL)
                start = max(midnight, min(start, now - timedelta(minutes=2 + index)))
            duration = (5 if kind == HabitType.LEG_SHAKING else 1.5) + (index + days_ago) % 9
            end = start + timedelta(seconds=duration)
            event = LiveHabitEvent(
                uuid4().hex, kind, "right" if index % 2 else "left", start,
                start + timedelta(seconds=.5), end, duration, .83, ScoreType.RULE_SCORE,
                status="ended", end_reason="normal",
                repetition_count=round(duration * 2) if kind == HabitType.LEG_SHAKING else 0,
            )
            if days_ago == 0 and index < 3:
                runtime.observe(replace(event, ended_at=None, status="active", end_reason=None), end, True)
                runtime.observe(event, end, False)
            else:
                runtime.events.record(event, end, now)


class DemoCamera:
    negotiated = {"fps": 0}

    def open(self) -> None:
        import numpy as np

        self._blank = np.zeros((480, 640, 3), dtype=np.uint8)
        self._last = -1

    def read_frame(self) -> Frame:
        self._last = max(self._last + 1, monotonic_time.monotonic_ns() // 1_000_000)
        return Frame(self._blank.copy(), self._last)

    def close(self) -> None:
        self._blank = None


def _point(x: float, y: float) -> Landmark:
    return Landmark(x / 640, y / 480, 0, .96, .98)


class DemoTracker:
    def __init__(self, config: TrackingConfig | None) -> None:
        self.config = config or TrackingConfig()
        self.start_ms = None

    def start(self) -> None:
        self.start_ms = None

    def close(self) -> None:
        self.start_ms = None

    def process(self, frame: Frame) -> TrackingResult:
        if self.start_ms is None:
            self.start_ms = frame.timestamp_ms
        now = (frame.timestamp_ms - self.start_ms) / 1000 % 33
        motion = 13 * sin(tau * 2 * now)
        pose = {}
        for side, x, moving in (("left", 265, 2 <= now < 12), ("right", 375, 9 <= now < 19)):
            lift = motion if moving else 0
            for name, px, py in (("shoulder", x, 126), ("hip", x, 260), ("knee", x, 333 + lift * .6),
                                 ("ankle", x, 406 + lift), ("heel", x - 5, 414 + lift), ("foot_index", x + 10, 418 + lift)):
                pose[f"{side}_{name}"] = _point(px, py)
        oral = 23 <= now < 31
        modulation = sin(tau * 3 * now) if oral else 0
        x, y = (320 + 5 * modulation, 179) if oral else (269, 161) if 13 <= now < 21 else (440, 275)
        hand = HandLandmarks(Handedness.LEFT, .99, {
            "index_tip": _point(x, y), "middle_tip": _point(x - 16, y + 46),
            "wrist": _point(x, y + 75), "index_mcp": _point(x - 12, y + 52),
        })
        if self.config.face_backend == "yunet":
            face = YuNetFace(_point(279, 126), _point(361, 126), _point(320, 151),
                             _point(302, 184), _point(338, 184),
                             (250 / 640, 89 / 480, 390 / 640, 224 / 480), .99)
        else:
            face = self._face_mesh(modulation)
        return TrackingResult(frame.timestamp_ms, (640, 480), pose, (hand,), face)

    @staticmethod
    def _face_mesh(modulation: float) -> FaceLandmarks:
        face = [_point(-1, -1)] * 478
        for number, index in enumerate(MOUTH_INDICES):
            angle = tau * number / len(MOUTH_INDICES)
            face[index] = _point(320 + 18 * cos(angle), 184 + 5 * sin(angle))
        for index, position in {
            33: (267, 126), 133: (291, 126), 362: (349, 126), 263: (373, 126),
            1: (320, 151), 50: (269, 161), 280: (371, 161), 152: (320, 219),
            13: (320, 180 - modulation), 14: (320, 188 + modulation),
        }.items():
            face[index] = _point(*position)
        return FaceLandmarks(tuple(face))


class DemoOverlay:
    def draw(self, pixels, _result, _fps):
        return pixels
