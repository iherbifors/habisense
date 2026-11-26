"""Explicit OpenCV/V4L2 USB input. Import and construction are inert."""

import time

from camera.frame import Frame


class USBCamera:
    def __init__(self, device: str = "/dev/video0", width: int = 640,
                 height: int = 480, fps: int = 15) -> None:
        self.device = device
        self.width, self.height, self.fps = width, height, fps
        self._capture = None
        self._last_timestamp = -1
        self.negotiated: dict[str, float] = {}

    def open(self) -> None:
        import cv2

        if self._capture is not None:
            return
        capture = cv2.VideoCapture()
        try:
            if not capture.open(self.device, cv2.CAP_V4L2) or not capture.isOpened():
                raise OSError(
                    f"카메라 연결 실패: {self.device}. USB 연결, 장치 경로, "
                    "접근 권한과 다른 프로세스의 카메라 사용 여부를 확인하세요."
                )
            # These are requests: some USB devices choose a different mode.
            capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            capture.set(cv2.CAP_PROP_FPS, self.fps)
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.negotiated = {
                "width": capture.get(cv2.CAP_PROP_FRAME_WIDTH),
                "height": capture.get(cv2.CAP_PROP_FRAME_HEIGHT),
                "fps": capture.get(cv2.CAP_PROP_FPS),
            }
        except BaseException:
            capture.release()
            raise
        self._capture = capture
        self._last_timestamp = -1

    def read_frame(self) -> Frame | None:
        if self._capture is None:
            raise RuntimeError("카메라를 먼저 열어야 합니다.")
        ok, pixels = self._capture.read()
        if not ok or pixels is None or pixels.size == 0:
            return None
        timestamp = max(time.monotonic_ns() // 1_000_000, self._last_timestamp + 1)
        self._last_timestamp = timestamp
        return Frame(pixels, timestamp)

    def close(self) -> None:
        capture, self._capture = self._capture, None
        if capture is not None:
            capture.release()
