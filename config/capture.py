"""Validated USB capture requests for the integrated dashboard."""

from dataclasses import dataclass
import re


CAPTURE_SIZES = ((320, 240), (640, 480), (1280, 720), (1920, 1080))


@dataclass(frozen=True)
class CaptureConfig:
    device: str = "/dev/video0"
    width: int = 640
    height: int = 480
    fps: int = 15

    def __post_init__(self) -> None:
        if not isinstance(self.device, str) or not re.fullmatch(r"/dev/video[0-9]{1,3}", self.device):
            raise ValueError("카메라 장치는 /dev/video0 형식이어야 합니다.")
        if (type(self.width) is not int or type(self.height) is not int
                or (self.width, self.height) not in CAPTURE_SIZES):
            raise ValueError("목록에서 지원하는 입력 해상도를 선택하세요.")
        if type(self.fps) is not int or not 5 <= self.fps <= 30:
            raise ValueError("목표 FPS는 5~30 사이 정수여야 합니다.")
