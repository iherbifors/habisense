"""Validated settings for the opt-in stage 3 monitor."""

from dataclasses import dataclass, fields
from pathlib import Path
import tomllib
from typing import ClassVar

from config.settings import DEFAULT_CONFIG


HABIT_KEYS = ("left_leg_shaking", "right_leg_shaking", "nail_biting", "face_touching")


def sensitivity_value(value: object) -> float:
    if type(value) not in (int, float) or not 0.75 <= value <= 1.25:
        raise ValueError("sensitivity는 0.75~1.25 사이 숫자여야 합니다.")
    return float(value)


def _check_ranges(config) -> None:
    for name, (low, high) in config.RANGES.items():
        value = getattr(config, name)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{name}은(는) {low}~{high} 사이 숫자여야 합니다.")


@dataclass(frozen=True)
class LegConfig:
    window_s: float = 2.4
    ema_s: float = 0.045
    min_amplitude: float = 0.035
    max_amplitude: float = 0.45
    min_hz: float = 1.25
    max_hz: float = 4.0
    max_period_variation: float = 0.28
    min_relative_motion: float = 1.4
    min_torso_px: float = 24.0

    RANGES: ClassVar = {
        "window_s": (1.5, 5), "ema_s": (0.01, 0.2),
        "min_amplitude": (0.01, 0.20), "max_amplitude": (0.10, 1),
        "min_hz": (0.8, 3), "max_hz": (1.5, 6),
        "max_period_variation": (0.10, 0.5), "min_relative_motion": (1, 4),
        "min_torso_px": (12, 200),
    }

    def __post_init__(self):
        _check_ranges(self)
        if self.min_amplitude >= self.max_amplitude or self.min_hz >= self.max_hz:
            raise ValueError("다리 진폭과 주파수의 최댓값은 최솟값보다 커야 합니다.")


@dataclass(frozen=True)
class FaceConfig:
    window_s: float = 1.0
    min_eye_distance_px: float = 24.0
    mouth_distance: float = 0.20
    min_near_ratio: float = 0.70
    tip_reversal_distance: float = 0.020
    min_tip_speed: float = 0.08
    max_tip_speed: float = 2.0
    min_lip_opening_range: float = 0.025
    max_cover_ratio: float = 0.35
    touch_radius_scale: float = 1.0
    touch_max_speed: float = 1.35

    RANGES: ClassVar = {
        "window_s": (0.7, 3), "min_eye_distance_px": (12, 150),
        "mouth_distance": (0.08, 0.40), "min_near_ratio": (0.50, 0.95),
        "tip_reversal_distance": (0.005, 0.10), "min_tip_speed": (0.02, 0.7),
        "max_tip_speed": (0.5, 4), "min_lip_opening_range": (0.005, 0.12),
        "max_cover_ratio": (0.05, 0.6), "touch_radius_scale": (0.65, 1.4),
        "touch_max_speed": (0.25, 3),
    }

    def __post_init__(self):
        _check_ranges(self)
        if self.min_tip_speed >= self.max_tip_speed:
            raise ValueError("손끝 속도 최댓값은 최솟값보다 커야 합니다.")


@dataclass(frozen=True)
class HabitConfig:
    confirm_s: float = 0.5
    release_s: float = 0.5
    lost_s: float = 1.5
    max_gap_s: float = 0.24
    min_valid_ratio: float = 0.70
    sensitivity: float = 1.0
    enabled: tuple[str, ...] = HABIT_KEYS
    leg: LegConfig = LegConfig()
    face: FaceConfig = FaceConfig()

    RANGES: ClassVar = {
        "confirm_s": (0.25, 2), "release_s": (0.25, 2),
        "lost_s": (0.5, 5), "max_gap_s": (0.10, 0.4),
        "min_valid_ratio": (0.55, 0.95),
    }

    def __post_init__(self):
        _check_ranges(self)
        sensitivity_value(self.sensitivity)
        if (not isinstance(self.enabled, tuple) or any(key not in HABIT_KEYS for key in self.enabled)
                or len(set(self.enabled)) != len(self.enabled)):
            raise ValueError("활성 행동 목록에 중복되거나 알 수 없는 항목이 있습니다.")
        if self.lost_s < max(self.confirm_s, self.release_s, self.max_gap_s):
            raise ValueError("lost_s는 confirm_s, release_s, max_gap_s 이상이어야 합니다.")


def _table(value: object, allowed, section: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"[{section}] 설정은 TOML 테이블이어야 합니다.")
    for key in value:
        if key not in allowed:
            raise ValueError(f"[{section}]에 알 수 없는 설정이 있습니다: {key}")
    return value


def load_habit_config(path: str | Path = DEFAULT_CONFIG) -> HabitConfig:
    with Path(path).expanduser().open("rb") as stream:
        config = tomllib.load(stream).get("habits", {})
    config = dict(_table(config, {f.name for f in fields(HabitConfig)}, "habits"))
    for name, cls in (("leg", LegConfig), ("face", FaceConfig)):
        section = _table(config.pop(name, {}), {f.name for f in fields(cls)}, f"habits.{name}")
        config[name] = cls(**section)
    enabled = config.pop("enabled", list(HABIT_KEYS))
    if not isinstance(enabled, list):
        raise ValueError("habits.enabled는 행동 이름의 배열이어야 합니다.")
    return HabitConfig(enabled=tuple(enabled), **config)
