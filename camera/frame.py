"""Camera-independent frame contract; importing this never accesses hardware."""

from dataclasses import dataclass
from enum import StrEnum


class CameraBackend(StrEnum):
    DISABLED = "disabled"
    USB = "usb"
    RASPBERRY_PI = "raspberry_pi"


class ColorSpace(StrEnum):
    BGR = "BGR"
    RGB = "RGB"


@dataclass(frozen=True)
class Frame:
    """H×W×3 uint8 pixels and capture-time monotonic milliseconds.

    Adapters must return unmirrored pixels and strictly increasing timestamps
    from the same clock for an entire tracking session. Pixels are borrowed
    until process() returns, so a producer must not mutate them concurrently.
    USB/OpenCV normally uses BGR; a future Picamera2 adapter can declare RGB.
    """

    pixels: object
    timestamp_ms: int
    color_space: ColorSpace = ColorSpace.BGR

    def __post_init__(self) -> None:
        if type(self.timestamp_ms) is not int or self.timestamp_ms < 0:
            raise ValueError("timestamp_ms는 0 이상 정수여야 합니다.")
        if self.color_space not in (ColorSpace.BGR, ColorSpace.RGB):
            raise ValueError("color_space는 BGR 또는 RGB여야 합니다.")
