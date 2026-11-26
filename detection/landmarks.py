"""Immutable tracking output in image space. No MediaPipe dependency."""

from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from types import MappingProxyType
from typing import Mapping, Protocol

from camera.frame import Frame


POSE_NAMES = (
    "nose", "left_eye_inner", "left_eye", "left_eye_outer",
    "right_eye_inner", "right_eye", "right_eye_outer", "left_ear", "right_ear",
    "mouth_left", "mouth_right", "left_shoulder", "right_shoulder",
    "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_pinky", "right_pinky", "left_index", "right_index",
    "left_thumb", "right_thumb", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
    "left_heel", "right_heel", "left_foot_index", "right_foot_index",
)
LEG_JOINTS = ("hip", "knee", "ankle", "heel", "foot_index")
MIN_LANDMARK_SCORE = 0.5
HAND_NAMES = (
    "wrist", "thumb_cmc", "thumb_mcp", "thumb_ip", "thumb_tip",
    "index_mcp", "index_pip", "index_dip", "index_tip",
    "middle_mcp", "middle_pip", "middle_dip", "middle_tip",
    "ring_mcp", "ring_pip", "ring_dip", "ring_tip",
    "pinky_mcp", "pinky_pip", "pinky_dip", "pinky_tip",
)
# Unique vertices of MediaPipe FaceLandmarksConnections.FACE_LANDMARKS_LIPS.
MOUTH_INDICES = (
    0, 13, 14, 17, 37, 39, 40, 61, 78, 80, 81, 82, 84, 87, 88, 91,
    95, 146, 178, 181, 185, 191, 267, 269, 270, 291, 308, 310,
    311, 312, 314, 317, 318, 321, 324, 375, 402, 405, 409, 415,
)


class Handedness(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Landmark:
    """x/y normalized by image size; z is local to each model, not meters.

    z origins differ: pose=hip center, hand=wrist, face=head center.
    Never subtract z across model types. Missing scores stay None.
    """

    x: float
    y: float
    z: float
    visibility: float | None = None
    presence: float | None = None

    def __post_init__(self) -> None:
        if not all(isfinite(v) for v in (self.x, self.y, self.z)):
            raise ValueError("관절 좌표는 유한한 수여야 합니다.")
        for score in (self.visibility, self.presence):
            if score is not None and (not isfinite(score) or not 0 <= score <= 1):
                raise ValueError("가시성과 존재 확률은 0~1이어야 합니다.")

    def is_in_frame(self) -> bool:
        return 0 <= self.x <= 1 and 0 <= self.y <= 1

    def is_usable(self, min_score: float = MIN_LANDMARK_SCORE) -> bool:
        """Require an in-frame point and passing scores wherever available."""
        return self.is_in_frame() and all(
            score is None or score >= min_score
            for score in (self.visibility, self.presence)
        )


@dataclass(frozen=True)
class HandLandmarks:
    handedness: Handedness
    handedness_score: float | None
    points: Mapping[str, Landmark]

    def __post_init__(self) -> None:
        object.__setattr__(self, "points", MappingProxyType(dict(self.points)))


@dataclass(frozen=True)
class FaceLandmarks:
    # Retain every face landmark by its official index, including iris points.
    points: tuple[Landmark, ...]

    @property
    def mouth(self) -> tuple[Landmark, ...]:
        return tuple(self.points[i] for i in MOUTH_INDICES if i < len(self.points))

    @property
    def bounds(self) -> tuple[float, float, float, float] | None:
        points = [p for p in self.points if p.is_usable()]
        if not points:
            return None
        return (min(p.x for p in points), min(p.y for p in points),
                max(p.x for p in points), max(p.y for p in points))


@dataclass(frozen=True)
class YuNetFace:
    """Five image landmarks and a detection score. Point z is a 2D placeholder."""

    right_eye: Landmark
    left_eye: Landmark
    nose: Landmark
    right_mouth: Landmark
    left_mouth: Landmark
    # Clipped x1, y1, x2, y2 in the same normalized image plane as the points.
    bounds: tuple[float, float, float, float]
    score: float

    @property
    def points(self) -> tuple[Landmark, ...]:
        return self.right_eye, self.left_eye, self.nose, self.right_mouth, self.left_mouth


@dataclass(frozen=True)
class TrackingResult:
    timestamp_ms: int
    # Size after aspect-preserving downscale; same normalized coordinate plane.
    image_size: tuple[int, int]
    pose: Mapping[str, Landmark] = field(default_factory=dict)
    hands: tuple[HandLandmarks, ...] = ()
    face: FaceLandmarks | YuNetFace | None = None
    # Distinguish disabled tasks from enabled tasks that found nothing.
    enabled_tasks: tuple[str, ...] = ("pose", "hand", "face")

    def __post_init__(self) -> None:
        object.__setattr__(self, "pose", MappingProxyType(dict(self.pose)))


class LandmarkTracker(Protocol):
    def start(self) -> None: ...

    def process(self, frame: Frame) -> TrackingResult: ...

    def close(self) -> None: ...
