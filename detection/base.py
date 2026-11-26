"""Shared habit types, labels and detection contracts."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class HabitType(StrEnum):
    LEG_SHAKING = "leg_shaking"
    HAND_TO_FACE = "hand_to_face"
    NAIL_BITING = "nail_biting"
    FACE_TOUCHING = "face_touching"


HABIT_LABELS = {
    HabitType.LEG_SHAKING: "다리 떨기",
    HabitType.NAIL_BITING: "손톱 물어뜯기 의심 행동",
    HabitType.FACE_TOUCHING: "얼굴 만지기",
    HabitType.HAND_TO_FACE: "손·얼굴 접근 (이전 기록)",
}


@dataclass(frozen=True)
class HabitEvent:
    """One completed episode; timestamps will be stored in UTC."""

    habit_type: HabitType
    started_at: datetime
    ended_at: datetime
    duration_seconds: float
    repetition_count: int


class HabitDetector(Protocol):
    def process(self, landmarks: object, timestamp_ms: int) -> list[HabitEvent]: ...

    def reset(self) -> None: ...
