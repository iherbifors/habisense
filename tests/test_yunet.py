"""Regression tests for the default face backend without camera or network access."""

from contextlib import ExitStack, redirect_stdout
from dataclasses import replace
from io import BytesIO, StringIO
from math import sin, tau
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from app.camera_test import CameraTestService
from app.dashboard_demo import DemoCamera
from app.main import main
from camera.frame import ColorSpace, Frame
from config.habits import FaceConfig, HabitConfig
from config.tracking import TrackingConfig
from detection.geometry import hand_to_mouth_distance
from detection.habit_events import HabitState
from detection.habit_face import face_geometry
from detection.habits import HabitMonitor, NAIL_KEY, TOUCH_KEY
from detection.landmarks import Handedness, HandLandmarks, Landmark, TrackingResult, YuNetFace
from detection.model_assets import main as assets_main, read_manifest
from detection.overlay import LandmarkOverlay, OverlayLayers, draw_habit_overlay, tracking_counts
from detection.tracker import MediaPipeTracker, _create_landmarkers
from detection.yunet import YuNetDetector, decode_faces
from web.camera_test import create_camera_test_app


SIZE = (640, 480)
ANCHORS = ((279, 126), (361, 126), (320, 151), (302, 184), (338, 184))


def face_row(score=.97, transform=lambda x, y: (x, y)):
    coordinates = [value for point in ANCHORS for value in transform(*point)]
    return (250, 89, 140, 135, *coordinates, score)


def detected_face(score=.97, transform=lambda x, y: (x, y)):
    return decode_faces([face_row(score, transform)], SIZE, .9)


def hand(x, y, *, tip="index_tip", covering=False, side=Handedness.LEFT, transform=lambda x, y: (x, y)):
    tips = {tip: (x, y), "pinky_tip": (x - 16, y + 46)}
    palm = {"wrist": (320, 191), "index_mcp": (320, 187)} if covering else {"wrist": (x, y + 75)}
    return HandLandmarks(side, .99, {name: Landmark(px / SIZE[0], py / SIZE[1], 0)
                                   for name, xy in (tips | palm).items()
                                   for px, py in [transform(*xy)]})


class YuNetTrackingTests(TestCase):
    def test_decode_layout_confidence_and_clipping(self):
        strong = (-15, -3, 420, 250, *face_row(.96)[4:])
        rows = [face_row(.92), strong, face_row(.89), (*face_row()[:14], float("nan")), (1, 2),
                (100, 100, -1, 40, *face_row(.99)[4:])]
        face = decode_faces(rows, SIZE, .9)
        self.assertIsInstance(face, YuNetFace)
        self.assertAlmostEqual(face.score, .96)
        self.assertEqual(face.bounds, (0., 0., 405 / 640, 247 / 480))
        self.assertEqual(face.points, (face.right_eye, face.left_eye, face.nose, face.right_mouth, face.left_mouth))
        for landmark, expected in zip(face.points, ANCHORS):
            self.assertEqual((landmark.x, landmark.y), (expected[0] / 640, expected[1] / 480))
        self.assertIsNone(decode_faces(None, SIZE, .9))
        self.assertIsNone(decode_faces([], SIZE, .9))
        self.assertIsNone(detected_face(.899))

    def test_opencv_adapter_sets_input_size_and_filters_current_rows(self):
        self.assertTrue(callable(cv2.FaceDetectorYN.create))
        pixels = np.zeros((480, 640, 3), np.uint8)
        with patch("cv2.FaceDetectorYN") as api:
            native = api.create.return_value
            native.getInputSize.side_effect = [(320, 320), SIZE, SIZE]
            native.detect.side_effect = [(1, np.array([face_row(.9)], dtype=np.float32)),
                                         (1, np.array([face_row(.89)], dtype=np.float32)), (1, None)]
            detector = YuNetDetector(Path("test.onnx"), .9)
            self.assertAlmostEqual(api.create.call_args.args[3], .9)
            self.assertEqual(api.create.call_args.args[:3], ("test.onnx", "", (320, 320)))
            self.assertIsInstance(detector.detect(pixels), YuNetFace)
            self.assertIsNone(detector.detect(pixels))
            self.assertIsNone(detector.detect(pixels))
            native.setInputSize.assert_called_once_with(SIZE)
            self.assertIs(native.detect.call_args.args[0], pixels)

    def test_default_tracker_uses_verified_yunet_with_bgr_and_retains_pose_hand_tasks(self):
        config = TrackingConfig(max_width=4, max_height=3)
        tracker = MediaPipeTracker(config)
        models = {name: Path(name) for name in config.model_tasks}
        pose = Mock()
        pose.detect_for_video.return_value = SimpleNamespace(
            pose_landmarks=[[SimpleNamespace(x=.5, y=.5, z=0)]])
        hand_task = Mock()
        hand_task.detect_for_video.return_value = SimpleNamespace(hand_landmarks=[], handedness=[])
        pixels = np.full((6, 8, 3), (3, 2, 1), dtype=np.uint8)

        def create_tasks(_config, _paths, stack):
            stack.callback(pose.close)
            stack.callback(hand_task.close)
            return {"pose": pose, "hand": hand_task}

        with patch("detection.tracker.model_paths", return_value=models) as verify, \
             patch("detection.tracker._create_landmarkers", side_effect=create_tasks), \
             patch("detection.tracker._as_mp_image", side_effect=lambda rgb: tuple(rgb[0, 0])) as rgb, \
             patch("detection.tracker.YuNetDetector") as yunet:
            yunet.return_value.detect.side_effect = [detected_face(), None]
            with tracker:
                first = tracker.process(Frame(pixels, 1, ColorSpace.BGR))
                second = tracker.process(Frame(pixels[:, :, ::-1], 2, ColorSpace.RGB))
                self.assertIsInstance(first.face, YuNetFace)
                self.assertIsNone(second.face)
                self.assertIn("nose", second.pose)
                self.assertEqual(second.image_size, (4, 3))
                self.assertEqual(second.enabled_tasks, ("pose", "hand", "face"))
            verify.assert_called_once_with(config.model_dir, ("pose", "hand", "yunet"))
            yunet.assert_called_once_with(Path("yunet"), .9)
            for call in yunet.return_value.detect.call_args_list:
                self.assertEqual(call.args[0].shape, (3, 4, 3))
                self.assertEqual(tuple(call.args[0][0, 0]), (3, 2, 1))
            self.assertEqual(tuple(rgb.call_args.args[0][0, 0]), (1, 2, 3))
            for task in (pose, hand_task):
                task.detect_for_video.assert_called_with((1, 2, 3), 2)
                task.close.assert_called_once()

    def test_only_selected_face_backend_is_loaded_and_startup_failure_closes_tasks(self):
        from mediapipe.tasks.python import vision

        config = TrackingConfig()
        paths = {name: Path(name) for name in config.model_tasks}
        with patch.object(vision.PoseLandmarker, "create_from_options") as pose, \
             patch.object(vision.HandLandmarker, "create_from_options") as hands, \
             patch.object(vision.FaceLandmarker, "create_from_options") as legacy, \
             patch("detection.tracker.model_paths", return_value=paths), \
             patch("detection.tracker.YuNetDetector", side_effect=RuntimeError("invalid model")):
            with self.assertRaisesRegex(RuntimeError, "invalid model"):
                MediaPipeTracker(config).start()
            legacy.assert_not_called()
            pose.return_value.close.assert_called_once()
            hands.return_value.close.assert_called_once()
        self.assertEqual(TrackingConfig(enable_hands=False, enable_face=False).model_tasks, ("pose",))
        legacy_config = TrackingConfig(face_backend="mediapipe")
        self.assertEqual(legacy_config.model_tasks, ("pose", "hand", "face"))
        with ExitStack() as stack, patch.object(vision.PoseLandmarker, "create_from_options"), \
             patch.object(vision.HandLandmarker, "create_from_options"), \
             patch.object(vision.FaceLandmarker, "create_from_options") as legacy:
            _create_landmarkers(legacy_config, {name: Path(name) for name in legacy_config.model_tasks}, stack)
            legacy.assert_called_once()

    def test_cli_selects_face_backend_in_all_camera_modes(self):
        with patch("app.camera_test.run_camera_test") as camera, \
             patch("app.dashboard.run_dashboard") as dashboard, patch("app.stage4.Stage4Runtime"):
            for mode, target in (("--camera-test", camera), ("--habit-test", camera),
                                 ("--monitor", camera), ("--dashboard", dashboard)):
                with self.subTest(mode=mode):
                    self.assertEqual(main([mode, "--face-backend", "mediapipe"]), 0)
                    self.assertEqual(target.call_args.kwargs["tracking_config"].face_backend, "mediapipe")


class YuNetAssetTests(TestCase):
    def test_default_and_legacy_asset_commands(self):
        with TemporaryDirectory() as directory, redirect_stdout(StringIO()), \
             patch("detection.model_assets.download_model") as download:
            args = ["--download", "--model-dir", directory]
            self.assertEqual(assets_main(args), 0)
            self.assertEqual([call.args[1]["filename"] for call in download.call_args_list], [
                "pose_landmarker_lite.task", "hand_landmarker.task", "face_detection_yunet_2026may.onnx",
            ])
            download.reset_mock()
            self.assertEqual(assets_main([*args, "--tasks", "face"]), 0)
            self.assertEqual(download.call_args.args[1]["filename"], "face_landmarker.task")

    def test_official_manifest_rejects_pointer_and_same_size_corruption(self):
        asset = read_manifest()["yunet"]
        pointer = (f'version https://git-lfs.github.com/spec/v1\noid sha256:{asset["sha256"]}\n'
                   f'size {asset["size_bytes"]}\n').encode()
        with TemporaryDirectory() as directory, redirect_stdout(StringIO()) as status, \
             patch("detection.model_assets.urllib.request.urlopen", return_value=BytesIO(pointer)) as request:
            args = ["--model-dir", directory, "--tasks", "yunet"]
            self.assertEqual(assets_main(["--download", *args]), 1)
            request.assert_called_once_with(asset["url"], timeout=20)
            self.assertIn("크기 불일치", status.getvalue())
            self.assertEqual(list(Path(directory).iterdir()), [])
            path = Path(directory) / asset["filename"]
            path.write_bytes(bytes(asset["size_bytes"]))
            self.assertEqual(assets_main(args), 1)
            self.assertIn("SHA-256 불일치", status.getvalue())
            self.assertEqual(path.stat().st_size, asset["size_bytes"])


class YuNetHabitTests(TestCase):
    def feed(self, monitor, start, stop, make_hands, find_face=None):
        find_face = find_face or (lambda _: detected_face())
        for ms in range(start, stop, 67):
            monitor.process(TrackingResult(ms, SIZE, hands=make_hands(ms), face=find_face(ms)))
        return monitor.snapshot()["behaviors"]

    @staticmethod
    def moving_tip(ms, **options):
        return hand(320 + 5 * sin(tau * 3 * ms / 1000), 179, **options)

    def test_eye_normalization_and_mouth_segment_with_scaled_rotated_face(self):
        def transform(x, y):
            return 360 + (x - 320) * .56 - (y - 126) * .42, 116 + (x - 320) * .42 + (y - 126) * .56

        original, _ = face_geometry(TrackingResult(1, SIZE, face=detected_face()), FaceConfig())
        result = TrackingResult(1, SIZE, face=detected_face(transform=transform))
        rotated, _ = face_geometry(result, FaceConfig())
        self.assertAlmostEqual(rotated.eye_distance, 57.4)
        self.assertAlmostEqual(rotated.roll_degrees, 36.87, places=2)
        for (name, point, radius), (_, rotated_point, rotated_radius) in zip(original.zones, rotated.zones):
            with self.subTest(name=name):
                np.testing.assert_allclose(rotated.local(rotated_point), original.local(point), atol=1e-12)
                self.assertEqual(radius, rotated_radius)
        self.assertAlmostEqual(hand_to_mouth_distance(result, hand(320, 179, transform=transform)), 3.5)

    def test_nail_motion_uses_only_yunet_observations_and_preserves_other_hand_touch(self):
        monitor = HabitMonitor(HabitConfig())
        behaviors = self.feed(monitor, 0, 4000, lambda ms: (
            self.moving_tip(ms), hand(371, 155, side=Handedness.RIGHT)))
        self.assertEqual(behaviors[NAIL_KEY]["count"], 1)
        self.assertEqual(behaviors[TOUCH_KEY]["count"], 1)
        self.assertEqual(behaviors[TOUCH_KEY]["sides"]["left"]["reason"], "nail_priority")
        debug = behaviors[NAIL_KEY]["sides"]["left"]["debug"]
        self.assertGreaterEqual(debug["continuous_near_seconds"], .7)
        self.assertGreaterEqual(debug["tip_reversals"], 2)
        self.assertNotIn("mean_lip_opening", debug)
        self.assertNotIn("lip_opening_range", debug)

    def test_brief_approach_static_touch_and_palm_cover(self):
        monitor = HabitMonitor(HabitConfig())
        self.feed(monitor, 0, 250, lambda ms: (self.moving_tip(ms),))
        result = self.feed(monitor, 268, 1200, lambda _: (hand(440, 275),))
        self.assertEqual((result[NAIL_KEY]["count"], result[TOUCH_KEY]["count"]), (0, 0))
        result = self.feed(monitor, 1206, 3400, lambda _: (hand(320, 179),))
        self.assertEqual(result[NAIL_KEY]["reason"], "mouth_motion")
        self.assertEqual(result[TOUCH_KEY]["count"], 1)
        self.assertGreater(result[TOUCH_KEY]["sides"]["left"]["debug"]["dwell_seconds"], .5)
        result = self.feed(monitor, 3417, 5800, lambda ms: (self.moving_tip(ms, covering=True),))
        self.assertEqual(result[NAIL_KEY]["reason"], "mouth_covered")
        self.assertEqual(result[NAIL_KEY]["count"], 0)

    def test_changing_fingertips_cannot_combine_dwell_for_nail_detection(self):
        monitor = HabitMonitor(replace(HabitConfig(), enabled=(NAIL_KEY,)))
        result = self.feed(monitor, 0, 4000, lambda ms: (
            self.moving_tip(ms, tip="index_tip" if ms // 330 % 2 else "middle_tip"),))
        nail = result[NAIL_KEY]["sides"]["left"]
        self.assertEqual(nail["state"], HabitState.UNKNOWN)
        self.assertEqual(nail["reason"], "mouth_dwell")
        self.assertLess(nail["debug"]["continuous_near_seconds"], .34)
        self.assertEqual(result[NAIL_KEY]["count"], 0)

    def test_two_cheek_zones_cannot_combine_touch_dwell(self):
        monitor = HabitMonitor(replace(HabitConfig(), enabled=(TOUCH_KEY,)))
        result = self.feed(monitor, 0, 2200, lambda ms: (hand(269 if ms // 330 % 2 else 371, 155),))
        self.assertEqual(result[TOUCH_KEY]["count"], 0)
        self.assertLess(result[TOUCH_KEY]["sides"]["left"]["debug"]["dwell_seconds"], .34)

    def test_missing_or_low_confidence_face_holds_both_decisions_and_restarts_evidence(self):
        monitor = HabitMonitor(HabitConfig())
        both_hands = lambda ms: (self.moving_tip(ms), hand(371, 155, side=Handedness.RIGHT))
        self.feed(monitor, 0, 2400, both_hands)
        events = {event.habit_type: event for event in monitor.active_events}
        self.assertEqual(len(events), 2)
        for ms, face in ((2412, detected_face(.89)), (2479, None)):
            overlay = monitor.process(TrackingResult(ms, SIZE, hands=both_hands(ms), face=face))
            self.assertFalse(overlay.zones)
            for key in (NAIL_KEY, TOUCH_KEY):
                self.assertEqual(monitor.snapshot()["behaviors"][key]["state"], HabitState.UNKNOWN)
            self.assertEqual({event.habit_type: event for event in monitor.active_events}, events)
        recovered = self.feed(monitor, 2546, 2850, both_hands)
        self.assertLess(recovered[NAIL_KEY]["sides"]["left"]["debug"]["continuous_near_seconds"], .34)

    def test_overlay_draws_face_box_five_points_and_zones_only_in_face_layer(self):
        result = TrackingResult(1, SIZE, face=detected_face())
        monitor = HabitMonitor(replace(HabitConfig(), enabled=()))
        habit_frame = monitor.process(result)
        self.assertEqual(len(habit_frame.zones), 7)
        self.assertEqual(tracking_counts(result)["face_points"], 5)
        overlay = LandmarkOverlay()
        pixels = np.zeros((480, 640, 3), np.uint8)
        for enabled in (True, False):
            layers = OverlayLayers(pose=False, hands=False, face=enabled)
            with patch("cv2.rectangle") as box, patch("cv2.circle") as circle:
                overlay.draw(pixels, result, 15, layers=layers)
                self.assertEqual(box.call_count, int(enabled))
                self.assertEqual(circle.call_count, 5 if enabled else 0)
                draw_habit_overlay(pixels, habit_frame, layers=layers)
                self.assertEqual(circle.call_count, 12 if enabled else 0)

    def test_camera_test_mjpeg_includes_yunet_overlay_without_habit_analysis(self):
        tracker = Mock()
        tracker.process.side_effect = lambda frame: TrackingResult(frame.timestamp_ms, SIZE, face=detected_face())
        service = CameraTestService(camera_factory=DemoCamera, tracker_factory=lambda _config: tracker)
        self.addCleanup(service.close)
        with create_camera_test_app(service).test_client() as client:
            client.post("/api/camera/start", headers={"X-Camera-Test": "1"})
            response = client.get("/video_feed", buffered=False)
            try:
                self.assertEqual(response.status_code, 200)
                jpeg = next(iter(response.response)).split(b"\r\n\r\n", 1)[1][:-2]
                image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            finally:
                response.close()
            status = client.get("/api/camera/status").json
            self.assertEqual(status["face_points"], 5)
            for x, y in ((250, 104), (279, 126), (241, 155)):
                self.assertGreater(image[y - 1:y + 2, x - 1:x + 2, 0].max(), 80)
