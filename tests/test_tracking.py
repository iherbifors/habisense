"""Fast synthetic checks only: no camera, downloads, or model inference."""

from contextlib import ExitStack
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from camera.frame import ColorSpace, Frame
from config.tracking import TrackingConfig
from detection.conversion import convert_results
from detection.geometry import distance_2d, hand_to_mouth_distance
from detection.landmarks import HAND_NAMES, POSE_NAMES, Landmark, Handedness
from detection.model_assets import download_model, verify_model
from detection.tracker import MediaPipeTracker, _create_landmarkers, prepare_rgb


def point(x=0.5, y=0.5, z=0.0, visibility=None, presence=None):
    return NS(x=x, y=y, z=z, visibility=visibility, presence=presence)


class ConversionTests(unittest.TestCase):
    def test_all_landmarks_and_missing_visibility(self):
        pose_points = [point(x=i / 32, y=1 - i / 32, z=-i / 32,
                             visibility=0.9, presence=0.8) for i in range(33)]
        pose = NS(pose_landmarks=[pose_points])
        hand = NS(hand_landmarks=[[point() for _ in HAND_NAMES] for _ in range(2)],
                  handedness=[[NS(category_name=side, score=0.95)] for side in ("Left", "Right")])
        face = NS(face_landmarks=[[point() for _ in range(478)]])
        result = convert_results(123, (640, 480), pose, hand, face)
        self.assertEqual(result.timestamp_ms, 123)
        self.assertEqual(len(result.pose), 33)
        leg_names = (
            "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle",
            "left_heel", "right_heel", "left_foot_index", "right_foot_index",
        )
        for name, raw in zip(leg_names, pose_points[23:], strict=True):
            self.assertEqual(result.pose[name], Landmark(raw.x, raw.y, raw.z, 0.9, 0.8))
        self.assertEqual([h.handedness for h in result.hands], [Handedness.LEFT, Handedness.RIGHT])
        self.assertEqual(len(result.hands[0].points), 21)
        self.assertIsNone(result.hands[0].points["index_tip"].visibility)
        self.assertEqual(result.hands[0].handedness_score, 0.95)
        self.assertEqual(len(result.face.points), 478)
        self.assertEqual(len(result.face.mouth), 40)
        self.assertEqual(result.face.bounds, (0.5, 0.5, 0.5, 0.5))
        self.assertEqual(hand_to_mouth_distance(result, result.hands[0]), 0.0)
        with self.assertRaises(TypeError):
            result.pose["left_knee"] = Landmark(0, 0, 0)

    def test_no_detection_and_unknown_handedness(self):
        result = convert_results(1, (640, 480), NS(pose_landmarks=[]),
                                 NS(hand_landmarks=[], handedness=[]), NS(face_landmarks=[]))
        self.assertFalse(result.pose)
        self.assertFalse(result.hands)
        self.assertIsNone(result.face)
        hand = NS(hand_landmarks=[[point()]], handedness=[])
        unknown = convert_results(2, (640, 480), hand_result=hand).hands[0]
        self.assertEqual(unknown.handedness, Handedness.UNKNOWN)
        self.assertIsNone(unknown.handedness_score)
        self.assertIsNone(hand_to_mouth_distance(result, unknown))

    def test_distance_aspect_ratio_and_unusable_points(self):
        self.assertAlmostEqual(distance_2d(Landmark(0, 0, 9), Landmark(0.3, 0.4, -9), (100, 200)),
                               (30**2 + 80**2)**0.5)
        for bad in (None, Landmark(0.5, 0.5, 0, visibility=0.1),
                    Landmark(0.5, 0.5, 0, presence=0.1), Landmark(1.2, 0.5, 0)):
            self.assertIsNone(distance_2d(bad, Landmark(0, 0, 0), (640, 480)))
        with self.assertRaises(ValueError):
            Landmark(float("nan"), 0, 0)


class FrameTests(unittest.TestCase):
    def test_color_conversion_and_downscale(self):
        bgr = np.zeros((960, 1280, 3), dtype=np.uint8)
        bgr[:] = [10, 20, 30]
        rgb = prepare_rgb(Frame(bgr, 0), TrackingConfig())
        self.assertEqual(rgb.shape, (480, 640, 3))
        np.testing.assert_array_equal(rgb[0, 0], [30, 20, 10])
        np.testing.assert_array_equal(bgr[0, 0], [10, 20, 30])
        narrow = prepare_rgb(Frame(bgr[:, :480], 1), TrackingConfig())
        self.assertEqual(narrow.shape, (480, 240, 3))

    def test_rgb_noncontiguous_and_no_upscale(self):
        source = np.zeros((10, 20, 3), dtype=np.uint8)
        source[:] = [30, 20, 10]
        rgb = prepare_rgb(Frame(source[:, ::2], 0, ColorSpace.RGB), TrackingConfig())
        self.assertEqual(rgb.shape, (10, 10, 3))
        self.assertTrue(rgb.flags.c_contiguous)
        np.testing.assert_array_equal(rgb[0, 0], [30, 20, 10])

    def test_invalid_frame_and_settings(self):
        for pixels in (None, np.zeros((0, 5, 3), np.uint8), np.zeros((5, 5), np.uint8),
                       np.zeros((5, 5, 3), np.float32)):
            with self.subTest(pixels=type(pixels)), self.assertRaises(ValueError):
                prepare_rgb(Frame(pixels, 0), TrackingConfig())
        for timestamp in (-1, True, 1.2):
            with self.assertRaises(ValueError):
                Frame(None, timestamp)
        with self.assertRaises(ValueError):
            TrackingConfig(max_width=0)
        with self.assertRaises(ValueError):
            TrackingConfig(min_tracking_confidence=float("nan"))


class TrackerTests(unittest.TestCase):
    def test_import_without_ai_packages(self):
        code = (
            "import sys; from detection.tracker import MediaPipeTracker; "
            "from detection.geometry import hand_to_mouth_distance; "
            "MediaPipeTracker(); "
            "assert not {'cv2', 'numpy', 'mediapipe'}.intersection(sys.modules)"
        )
        subprocess.run([sys.executable, "-S", "-c", code], check=True,
                       cwd=Path(__file__).resolve().parents[1])

    def test_sequence_missing_results_and_resource_lifecycle(self):
        tasks = {name: Mock() for name in ("pose", "hand", "face")}
        tasks["pose"].detect_for_video.side_effect = [
            NS(pose_landmarks=[[point() for _ in POSE_NAMES]]), NS(pose_landmarks=[])]
        tasks["hand"].detect_for_video.return_value = NS(hand_landmarks=[], handedness=[])
        tasks["face"].detect_for_video.return_value = NS(face_landmarks=[])

        def create(config, paths, stack):
            for task in tasks.values():
                stack.callback(task.close)
            return tasks

        tracker = MediaPipeTracker(TrackingConfig(face_backend="mediapipe"))
        pixels = np.zeros((4, 6, 3), np.uint8)
        sentinel = object()
        with self.assertRaises(RuntimeError):
            tracker.process(Frame(pixels, 1))
        with patch("detection.tracker.model_paths", return_value={}), \
             patch("detection.tracker._create_landmarkers", side_effect=create), \
             patch("detection.tracker._as_mp_image", return_value=sentinel):
            with tracker:
                self.assertTrue(tracker.process(Frame(pixels, 1)).pose)
                with self.assertRaises(ValueError):
                    tracker.process(Frame(pixels, 1))
                with self.assertRaises(ValueError):
                    tracker.process(Frame(pixels, 0))
                result = tracker.process(Frame(pixels, 2))
                self.assertFalse(result.pose)  # No stale coordinates.
                for task in tasks.values():
                    self.assertEqual(task.detect_for_video.call_count, 2)
                    task.detect_for_video.assert_called_with(sentinel, 2)
            tracker.close()
            for task in tasks.values():
                task.close.assert_called_once()

    def test_failure_requires_new_session(self):
        task = Mock()
        task.detect_for_video.side_effect = RuntimeError("synthetic task failure")

        def create(config, paths, stack):
            stack.callback(task.close)
            return {"pose": task}

        tracker = MediaPipeTracker(TrackingConfig(enable_hands=False, enable_face=False))
        with patch("detection.tracker.model_paths", return_value={}), \
             patch("detection.tracker._create_landmarkers", side_effect=create), \
             patch("detection.tracker._as_mp_image", return_value=object()):
            tracker.start()
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                tracker.process(Frame(np.zeros((2, 2, 3), np.uint8), 1))
            task.close.assert_called_once()
            with self.assertRaises(RuntimeError):
                tracker.process(Frame(None, 2))

    def test_installed_api_options_without_loading_models(self):
        # Import API classes and construct options, but replace native factories.
        from mediapipe.tasks.python import vision

        config = TrackingConfig(face_backend="mediapipe")
        paths = {name: Path(f"{name}.task") for name in config.enabled_tasks}
        with patch.object(vision.PoseLandmarker, "create_from_options") as pose, \
             patch.object(vision.HandLandmarker, "create_from_options") as hand, \
             patch.object(vision.FaceLandmarker, "create_from_options") as face:
            with ExitStack() as stack:
                _create_landmarkers(config, paths, stack)
                for factory in (pose, hand, face):
                    self.assertEqual(factory.call_args.args[0].running_mode, vision.RunningMode.VIDEO)
                self.assertEqual(hand.call_args.args[0].num_hands, 2)
                self.assertFalse(pose.call_args.args[0].output_segmentation_masks)
                self.assertFalse(face.call_args.args[0].output_face_blendshapes)
            for factory in (pose, hand, face):
                factory.return_value.close.assert_called_once()
            hand.side_effect = RuntimeError("synthetic initialization failure")
            pose.reset_mock()
            with self.assertRaises(RuntimeError), ExitStack() as stack:
                _create_landmarkers(config, paths, stack)
            pose.return_value.close.assert_called_once()


class ModelAssetTests(unittest.TestCase):
    def test_check_and_skip_without_network(self):
        data = b"synthetic model content"
        asset = {"filename": "fake.task", "url": "https://example.invalid/fake.task",
                 "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / asset["filename"]
            with self.assertRaises(FileNotFoundError):
                verify_model(path, asset)
            path.write_bytes(data)
            with patch("detection.model_assets.urllib.request.urlopen") as request:
                self.assertEqual(download_model(Path(directory), asset), path)
                request.assert_not_called()
            path.write_bytes(b"x" * len(data))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_model(path, asset)

    def test_failed_download_cleans_partial_file(self):
        asset = {"filename": "fake.task", "url": "https://example.invalid/fake.task",
                 "size_bytes": 1, "sha256": "unused"}
        with tempfile.TemporaryDirectory() as directory, \
             patch("detection.model_assets.urllib.request.urlopen", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                download_model(Path(directory), asset)
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
