"""Sequential MediaPipe VIDEO tasks and a selectable face model."""

from contextlib import ExitStack
from pathlib import Path

from camera.frame import ColorSpace, Frame
from config.tracking import TrackingConfig
from detection.conversion import convert_results
from detection.landmarks import TrackingResult
from detection.model_assets import model_paths
from detection.yunet import YuNetDetector


def _prepare_pixels(frame: Frame, config: TrackingConfig):
    """Validate and downscale without cropping, stretching or changing color order."""
    import cv2
    import numpy as np

    pixels = frame.pixels
    if (not isinstance(pixels, np.ndarray) or pixels.dtype != np.uint8
            or pixels.ndim != 3 or pixels.shape[2] != 3
            or min(pixels.shape[:2]) <= 0):
        raise ValueError("프레임은 비어 있지 않은 H×W×3 uint8 NumPy 배열이어야 합니다.")
    height, width = pixels.shape[:2]
    scale = min(1.0, config.max_width / width, config.max_height / height)
    if scale < 1:
        pixels = cv2.resize(pixels, (max(1, round(width * scale)), max(1, round(height * scale))),
                            interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(pixels)


def prepare_rgb(frame: Frame, config: TrackingConfig) -> object:
    import cv2

    pixels = _prepare_pixels(frame, config)
    return cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB) if frame.color_space == ColorSpace.BGR else pixels


def _as_mp_image(rgb: object) -> object:
    import mediapipe as mp

    return mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)


def _create_landmarkers(
    config: TrackingConfig, paths: dict[str, Path], stack: ExitStack,
) -> dict[str, object]:
    from mediapipe.tasks.python import BaseOptions, vision

    def base(name: str) -> BaseOptions:
        return BaseOptions(model_asset_path=str(paths[name]), delegate=BaseOptions.Delegate.CPU)

    # All tasks use the same input image and capture timestamp. Optional outputs
    # that allocate large buffers are off; only one person / two hands are kept.
    options = {
        "pose": vision.PoseLandmarkerOptions(
            base_options=base("pose"), running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=config.min_detection_confidence,
            min_pose_presence_confidence=config.min_presence_confidence,
            min_tracking_confidence=config.min_tracking_confidence,
            output_segmentation_masks=False,
        ),
    }
    classes = {"pose": vision.PoseLandmarker, "hand": vision.HandLandmarker,
               "face": vision.FaceLandmarker}
    if config.enable_hands:
        options["hand"] = vision.HandLandmarkerOptions(
            base_options=base("hand"), running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=config.min_detection_confidence,
            min_hand_presence_confidence=config.min_presence_confidence,
            min_tracking_confidence=config.min_tracking_confidence,
        )
    if "face" in paths:
        options["face"] = vision.FaceLandmarkerOptions(
            base_options=base("face"), running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=config.min_detection_confidence,
            min_face_presence_confidence=config.min_presence_confidence,
            min_tracking_confidence=config.min_tracking_confidence,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
        )
    tasks = {}
    for name, option in options.items():
        task = classes[name].create_from_options(option)
        stack.callback(task.close)
        tasks[name] = task
    return tasks


class MediaPipeTracker:
    """One caller, one unmirrored single-person stream per instance.

    Construction/import is inert. start() explicitly verifies local assets and
    loads models, and process() performs inference only on caller-supplied data.
    No downloads, frame acquisition, worker thread, or unbounded history here.
    Habit analysis owns any history derived from tracking results.
    """

    def __init__(self, config: TrackingConfig | None = None) -> None:
        self.config = config if config is not None else TrackingConfig()
        self._stack: ExitStack | None = None
        self._tasks: dict[str, object] = {}
        self._yunet: YuNetDetector | None = None
        self._last_timestamp: int | None = None

    def start(self) -> None:
        if self._stack is not None:
            return
        paths = model_paths(self.config.model_dir, self.config.model_tasks)
        with ExitStack() as stack:
            tasks = _create_landmarkers(self.config, paths, stack)
            if "yunet" in paths:
                self._yunet = YuNetDetector(paths["yunet"], self.config.yunet_min_score)
            self._stack = stack.pop_all()
            self._tasks = tasks
            self._last_timestamp = None

    def process(self, frame: Frame) -> TrackingResult:
        if self._stack is None:
            raise RuntimeError("추적기 start() 또는 with 문으로 먼저 모델을 준비하세요.")
        if self._last_timestamp is not None and frame.timestamp_ms <= self._last_timestamp:
            raise ValueError("프레임 timestamp_ms는 이전 프레임보다 커야 합니다.")
        import cv2

        pixels = _prepare_pixels(frame, self.config)
        is_bgr = frame.color_space == ColorSpace.BGR
        rgb = cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB) if is_bgr else pixels
        image = _as_mp_image(rgb)
        self._last_timestamp = frame.timestamp_ms
        try:
            raw = {name: task.detect_for_video(image, frame.timestamp_ms)
                   for name, task in self._tasks.items()}
            yunet_face = None
            if self._yunet is not None:
                bgr = pixels if is_bgr else cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)
                yunet_face = self._yunet.detect(bgr)
            return convert_results(
                timestamp_ms=frame.timestamp_ms,
                image_size=(rgb.shape[1], rgb.shape[0]),
                pose_result=raw.get("pose"), hand_result=raw.get("hand"),
                face_result=raw.get("face"), enabled_tasks=self.config.enabled_tasks,
                yunet_face=yunet_face,
            )
        except Exception:
            # A subset of tasks may already have consumed this timestamp.
            # Recreate all VIDEO task state before accepting another frame.
            self.close()
            raise

    def close(self) -> None:
        stack, self._stack = self._stack, None
        self._tasks = {}
        self._yunet = None
        self._last_timestamp = None
        if stack is not None:
            stack.close()

    def __enter__(self) -> "MediaPipeTracker":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
