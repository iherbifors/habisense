"""Tracking-only options; does not change the stage 1 camera/CLI settings."""

from dataclasses import dataclass
from pathlib import Path

from config.settings import PROJECT_ROOT


FACE_BACKENDS = ("yunet", "mediapipe")


@dataclass(frozen=True)
class TrackingConfig:
    model_dir: Path = PROJECT_ROOT / "models"
    enable_hands: bool = True
    enable_face: bool = True
    max_width: int = 640
    max_height: int = 480
    min_detection_confidence: float = 0.5
    min_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    face_backend: str = "yunet"
    yunet_min_score: float = 0.9

    def __post_init__(self) -> None:
        path = Path(self.model_dir).expanduser()
        object.__setattr__(self, "model_dir", path if path.is_absolute() else PROJECT_ROOT / path)
        for value in (self.max_width, self.max_height):
            if type(value) is not int or value <= 0:
                raise ValueError("추론 영상 최대 크기는 양의 정수여야 합니다.")
        for value in (self.enable_hands, self.enable_face):
            if type(value) is not bool:
                raise ValueError("추적 활성화 옵션은 bool이어야 합니다.")
        for value in (self.min_detection_confidence, self.min_presence_confidence,
                      self.min_tracking_confidence, self.yunet_min_score):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError("추적 신뢰도 임계값은 0~1이어야 합니다.")
        if self.face_backend not in FACE_BACKENDS:
            raise ValueError("얼굴 모델은 yunet 또는 mediapipe여야 합니다.")

    @property
    def enabled_tasks(self) -> tuple[str, ...]:
        return ("pose",) + (("hand",) if self.enable_hands else ()) + (("face",) if self.enable_face else ())

    @property
    def model_tasks(self) -> tuple[str, ...]:
        return tuple("yunet" if name == "face" and self.face_backend == "yunet" else name
                     for name in self.enabled_tasks)
