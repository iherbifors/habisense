"""Fail closed while the camera integration is disabled."""

from camera.frame import Frame


class CameraDisabledError(RuntimeError):
    pass


class DisabledCamera:
    def open(self) -> None:
        raise CameraDisabledError("현재 카메라 입력은 비활성 상태입니다.")

    def read_frame(self) -> Frame | None:
        raise CameraDisabledError("현재 카메라 입력은 비활성 상태입니다.")

    def close(self) -> None:
        """No resources were acquired."""
