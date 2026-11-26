"""Single-owner camera/inference worker with a bounded latest-JPEG stream."""

from collections import deque
from contextlib import ExitStack
import logging
import math
import signal
from threading import Condition, Event, Thread
import time
from typing import TYPE_CHECKING

from camera.frame import Frame
from camera.usb import USBCamera
from config.capture import CaptureConfig
from config.habits import FaceConfig, HabitConfig
from config.tracking import TrackingConfig
from detection.habit_face import face_geometry
from detection.habits import EventObserver, HabitFrame, HabitMonitor
from detection.landmarks import YuNetFace
from detection.overlay import LandmarkOverlay, OverlayLayers, draw_habit_overlay, leg_tracking, tracking_counts
from detection.tracker import MediaPipeTracker

if TYPE_CHECKING:
    from app.stage4 import Stage4Runtime

logger = logging.getLogger(__name__)
ACTIVE_STATES = {"starting", "running"}


class CameraTestService:
    """All native calls run on one worker, never in HTTP request threads.

    Only the latest encoded JPEG and 30 timing samples are retained in RAM.
    A browser disconnect does not stop the shared camera; use the Stop button.
    """

    def __init__(self, *, camera_factory=None, tracker_factory=MediaPipeTracker,
                 overlay_factory=None, habit_config: HabitConfig | None = None,
                 event_observer: EventObserver | None = None,
                 tracking_config: TrackingConfig | None = None) -> None:
        self._camera_factory = camera_factory
        self._tracker_factory = tracker_factory
        self._overlay_factory = overlay_factory
        self._tracking_config = tracking_config or TrackingConfig()
        self._condition = Condition()
        self._stop = Event()
        self._thread: Thread | None = None
        self._closed = False
        self._session = 0
        self._sequence = 0
        self._jpeg: bytes | None = None
        self._status = self._initial_status()
        self._observer = event_observer
        self._capture = CaptureConfig()
        self._pending_settings = None
        self._layers = OverlayLayers()
        self._habits = (HabitMonitor(habit_config, event_observer=event_observer)
                        if habit_config is not None else None)
        self._habit_revision = 0

    @property
    def habit_enabled(self) -> bool:
        return self._habits is not None

    @staticmethod
    def _initial_status() -> dict:
        return {
            "state": "stopped", "error": None, "device": "/dev/video0",
            "requested_size": [640, 480], "target_fps": 15, "fps": 0.0,
            "capture_size": None, "output_size": None, "camera_reported_fps": None,
            "frames_processed": 0, "pose_points": 0, "hands": 0,
            "hand_points": 0, "face_points": 0, "pose_detected_points": 0, "legs": None,
        }

    def status(self) -> dict:
        with self._condition:
            return self._snapshot()

    def _snapshot(self) -> dict:
        status = {**self._status, "session_id": self._session}
        if self._habits is not None:
            status["habits"] = self._habits.snapshot()
        return status

    def stage_settings(self, capture: CaptureConfig, habits: HabitConfig,
                       sensitivities: dict[str, float]) -> None:
        with self._condition:
            self._pending_settings = capture, habits, dict(sensitivities)
            if self._status["state"] in {"stopped", "error"}:
                self._status.update(device=capture.device, requested_size=[capture.width, capture.height],
                                    target_fps=capture.fps)

    def configure_overlay(self, layers: OverlayLayers) -> None:
        with self._condition:
            self._layers = layers

    def configure_habits(self, changes: dict) -> dict:
        with self._condition:
            self._habits.configure(changes)
            self._habit_revision += 1
            return self._snapshot()

    def reset_habits(self) -> dict:
        with self._condition:
            self._habits.reset_statistics()
            self._habit_revision += 1
            return self._snapshot()

    def start(self) -> dict:
        with self._condition:
            if self._closed:
                raise RuntimeError("서버가 종료 중입니다.")
            if self._thread is not None and self._thread.is_alive():
                return self._snapshot()
            self._stop.clear()
            self._session += 1
            self._sequence = 0
            self._jpeg = None
            self._status = self._initial_status()
            self._status["state"] = "starting"
            if self._pending_settings is not None:
                self._capture, habits, sensitivities = self._pending_settings
                self._pending_settings = None
                self._habits = HabitMonitor(habits, event_observer=self._observer, sensitivities=sensitivities)
            elif self._habits is not None:
                self._habits.new_session()
            self._status.update(device=self._capture.device, target_fps=self._capture.fps,
                                requested_size=[self._capture.width, self._capture.height])
            self._thread = Thread(target=self._run, name="camera-test", daemon=True)
            self._thread.start()
            return self._snapshot()

    def stop(self, timeout: float = 5.0) -> dict:
        with self._condition:
            self._stop.set()
            self._jpeg = None
            self._status.update(fps=0.0, pose_points=0, hands=0, hand_points=0,
                                face_points=0, pose_detected_points=0, legs=None)
            if self._status["state"] in ACTIVE_STATES:
                self._status["state"] = "stopping"
                if self._habits is not None:
                    self._habits.finish("camera_stopped")
            thread = self._thread
            self._condition.notify_all()
        # Never release a capture concurrently with a native read/inference.
        if thread is not None:
            thread.join(timeout=timeout)
        return self.status()

    def close(self) -> None:
        with self._condition:
            self._closed = True
        status = self.stop()
        if status["state"] == "stopping":
            logger.warning("장치 호출이 아직 반환되지 않아 정리 대기 중입니다.")

    def stream(self):
        """Slow viewers skip frames. A previous session never resumes on restart."""
        with self._condition:
            session = self._session
        sequence = -1
        while True:
            with self._condition:
                self._condition.wait_for(lambda: (
                    session != self._session or self._status["state"] not in ACTIVE_STATES
                    or (self._jpeg is not None and sequence != self._sequence)
                ), timeout=1.0)
                if session != self._session or self._status["state"] not in ACTIVE_STATES:
                    return
                if self._jpeg is None or sequence == self._sequence:
                    continue
                jpeg, sequence = self._jpeg, self._sequence
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpeg)).encode("ascii") + b"\r\n\r\n" + jpeg + b"\r\n")

    def _run(self) -> None:
        error = None
        try:
            import cv2

            config = self._tracking_config
            capture = self._capture
            face_config = FaceConfig()
            interval = 1 / capture.fps
            with ExitStack() as stack:
                tracker = self._tracker_factory(config)
                stack.callback(tracker.close)
                # Missing/invalid assets fail before opening the camera.
                tracker.start()
                if self._stop.is_set():
                    return
                overlay = self._overlay_factory() if self._overlay_factory is not None else LandmarkOverlay()
                if self._stop.is_set():
                    return
                camera = (self._camera_factory() if self._camera_factory is not None else
                          USBCamera(capture.device, capture.width, capture.height, capture.fps))
                stack.callback(camera.close)
                camera.open()
                reported_fps = camera.negotiated.get("fps", 0)
                with self._condition:
                    self._status["camera_reported_fps"] = (
                        reported_fps if math.isfinite(reported_fps) and reported_fps > 0 else None
                    )
                completions = deque(maxlen=30)
                while not self._stop.is_set():
                    started = time.monotonic()
                    frame = camera.read_frame()
                    if self._stop.is_set():
                        break
                    if frame is None:
                        raise OSError("카메라 영상 읽기 실패. USB 연결과 장치 상태를 확인한 후 다시 시작하세요.")
                    pixels = frame.pixels
                    height, width = pixels.shape[:2]
                    scale = min(1.0, config.max_width / width, config.max_height / height)
                    if scale < 1:
                        pixels = cv2.resize(pixels, (max(1, round(width * scale)),
                                                    max(1, round(height * scale))),
                                            interpolation=cv2.INTER_AREA)
                    result = tracker.process(Frame(pixels, frame.timestamp_ms, frame.color_space))
                    # Count completed output intervals; first FPS covers startup work for this frame.
                    with self._condition:
                        if self._stop.is_set():
                            break
                        previous_fps = self._status["fps"]
                        revision = self._habit_revision
                        layers = self._layers
                        habit_frame = self._habits.process(result) if self._habits is not None else None
                    if self._overlay_factory is None:
                        output = overlay.draw(pixels, result, previous_fps, layers=layers, target_fps=capture.fps)
                    else:
                        output = overlay.draw(pixels, result, previous_fps)
                    if habit_frame is None and layers.face and isinstance(result.face, YuNetFace):
                        face, _ = face_geometry(result, face_config)
                        if face is not None:
                            habit_frame = HabitFrame(face.zone_circles(face_config.touch_radius_scale))
                    if habit_frame is not None:
                        draw_habit_overlay(output, habit_frame, layers=layers)
                    ok, encoded = cv2.imencode(".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if not ok:
                        raise RuntimeError("브라우저 전송용 JPEG 인코딩 실패")
                    now = time.monotonic()
                    completions.append(now)
                    fps = ((len(completions) - 1) / (now - completions[0])
                           if len(completions) > 1 else 1 / max(now - started, interval))
                    with self._condition:
                        if self._stop.is_set():
                            break
                        if revision == self._habit_revision:
                            self._jpeg = encoded.tobytes()
                            self._sequence += 1
                            self._status.update(
                                state="running", fps=round(fps, 1),
                                capture_size=[width, height], output_size=list(result.image_size),
                                frames_processed=self._sequence, pose_detected_points=len(result.pose),
                                legs=leg_tracking(result), **tracking_counts(result),
                            )
                            self._condition.notify_all()
                    self._stop.wait(max(0.0, interval - (time.monotonic() - started)))
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            logger.exception("카메라 테스트 실패")
        finally:
            # ExitStack has closed the camera and every initialized model first.
            with self._condition:
                self._jpeg = None
                if error is not None and self._habits is not None:
                    self._habits.finish("camera_error")
                self._status.update(state="error" if error else "stopped", error=error,
                                    fps=0.0, pose_points=0, hands=0, hand_points=0,
                                    face_points=0, pose_detected_points=0, legs=None)
                self._condition.notify_all()


def run_camera_test(*, habit_config: HabitConfig | None = None,
                    stage4: "Stage4Runtime | None" = None,
                    tracking_config: TrackingConfig | None = None) -> None:
    """Local-only, one Flask process, no reloader and no implicit camera start."""
    from web.camera_test import create_camera_test_app

    service = CameraTestService(habit_config=habit_config, tracking_config=tracking_config,
                                event_observer=stage4.observe if stage4 is not None else None)
    serve_local(create_camera_test_app(service, stage4=stage4), service)


def serve_local(app, service: CameraTestService, *, host="127.0.0.1", port=5000, ready=None) -> None:
    """Serve a camera-enabled app and release its worker on exit."""
    previous_sigterm = signal.getsignal(signal.SIGTERM)

    def terminate(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    try:
        if ready is None:
            app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
        else:
            from werkzeug.serving import make_server

            if host != "127.0.0.1":
                app.config["TRUSTED_HOSTS"] = [host, *app.config["TRUSTED_HOSTS"]]
            with make_server(host, port, app, threaded=True) as server:
                ready()
                server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        service.close()
        signal.signal(signal.SIGTERM, previous_sigterm)
