"""A future USB/CSI backend can implement this interface explicitly."""

from typing import Protocol

from camera.frame import Frame


class Camera(Protocol):
    def open(self) -> None: ...

    def read_frame(self) -> Frame | None:
        """Return a frame, or None on end of stream / unavailable input."""
        ...

    def close(self) -> None: ...
