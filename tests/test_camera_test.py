"""Synthetic USB, lifecycle and Flask checks; never open hardware or AI models."""

from pathlib import Path
import signal
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from app.camera_test import CameraTestService, run_camera_test
from camera.frame import Frame
from camera.usb import USBCamera
from config.settings import load_settings
from detection.landmarks import (
    FaceLandmarks, HAND_NAMES, POSE_NAMES, Handedness, HandLandmarks, Landmark, TrackingResult,
)
from detection.overlay import LandmarkOverlay, leg_tracking, tracking_counts
from web import create_app
from web.camera_test import create_camera_test_app


def wait_for(service, predicate):
    with service._condition:
        if not service._condition.wait_for(lambda: predicate(service.status()), timeout=3):
            raise AssertionError(f"worker did not reach expected state: {service.status()}")
    return service.status()


def synthetic_result(frame):
    return TrackingResult(frame.timestamp_ms, (frame.pixels.shape[1], frame.pixels.shape[0]),
                          {"nose": Landmark(0.5, 0.5, 0)})


class USBTests(unittest.TestCase):
    def test_configuration_timestamps_and_release(self):
        capture = Mock()
        capture.open.return_value = capture.isOpened.return_value = True
        capture.get.return_value = 15.0
        capture.read.side_effect = [(True, np.zeros((480, 640, 3), np.uint8))] * 2 + [(False, None)]
        camera = USBCamera()
        with patch.object(cv2, "VideoCapture", return_value=capture), \
             patch("camera.usb.time.monotonic_ns", return_value=10_000_000):
            camera.open()
            camera.open()
            first, second = camera.read_frame(), camera.read_frame()
            self.assertEqual((first.timestamp_ms, second.timestamp_ms), (10, 11))
            self.assertIsNone(camera.read_frame())
            camera.close()
            camera.close()
        capture.open.assert_called_once_with("/dev/video0", cv2.CAP_V4L2)
        capture.set.assert_any_call(cv2.CAP_PROP_FRAME_WIDTH, 640)
        capture.set.assert_any_call(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        capture.set.assert_any_call(cv2.CAP_PROP_FPS, 15)
        capture.release.assert_called_once()

    def test_failed_open_or_configuration_releases_capture(self):
        for opened, set_error in ((False, None), (True, OSError("configuration failed"))):
            with self.subTest(opened=opened):
                capture = Mock()
                capture.open.return_value = capture.isOpened.return_value = opened
                capture.set.side_effect = set_error
                with patch.object(cv2, "VideoCapture", return_value=capture):
                    camera = USBCamera()
                    with self.assertRaises(OSError):
                        camera.open()
                    camera.close()
                capture.release.assert_called_once()


class OverlayTests(unittest.TestCase):
    def test_skeletons_points_and_unusable_filter(self):
        points = [Landmark(0.2 + (i % 10) * .05, 0.2 + (i // 10) * .01, 0)
                  for i in range(478)]
        pose = dict(zip(POSE_NAMES, points))
        pose["nose"] = Landmark(.5, .5, 0, visibility=.1)
        hand = HandLandmarks(Handedness.LEFT, .9, dict(zip(HAND_NAMES, points)))
        result = TrackingResult(1, (640, 480), pose, (hand,), FaceLandmarks(tuple(points)))
        overlay = LandmarkOverlay()
        with patch.object(cv2, "line", wraps=cv2.line) as line, \
             patch.object(cv2, "circle", wraps=cv2.circle) as circle:
            rendered = overlay.draw(np.zeros((480, 640, 3), np.uint8), result, 10)
            self.assertGreater(line.call_count, 100)
            self.assertEqual(circle.call_count, 32 + 21 + 478)
            self.assertTrue(np.any(rendered))
        self.assertEqual(tracking_counts(result), {
            "pose_points": 32, "hands": 1, "hand_points": 21, "face_points": 478,
        })
        self.assertEqual(tracking_counts(TrackingResult(2, (640, 480)))["pose_points"], 0)

    def test_leg_lines_and_joint_states_match_overlay(self):
        pose = {
            "left_hip": Landmark(.3, .4, 0, .5, .9),
            "left_knee": Landmark(.3, .6, 0, .49, .9),
            "left_ankle": Landmark(.3, .8, 0, .9, .49),
            "left_heel": Landmark(.3, 1.1, 0, .9, .9),
            "right_hip": Landmark(.7, .4, 0, .9, .9),
            "right_knee": Landmark(.7, .6, 0, .9, .9),
            "right_ankle": Landmark(.7, .8, 0, .9, .5),
            "right_heel": Landmark(.7, .9, 0, .9, .9),
            "right_foot_index": Landmark(.8, .9, 0, .9, .9),
        }
        result = TrackingResult(1, (101, 101), pose)
        legs = leg_tracking(result)
        self.assertEqual(legs["left"]["usable_points"], 1)
        self.assertEqual(legs["right"]["usable_points"], 5)
        self.assertEqual(legs["left"]["joints"], {
            "hip": {"state": "visible", "visibility": .5, "presence": .9},
            "knee": {"state": "low_confidence", "visibility": .49, "presence": .9},
            "ankle": {"state": "low_confidence", "visibility": .9, "presence": .49},
            "heel": {"state": "out_of_frame", "visibility": .9, "presence": .9},
            "foot_index": {"state": "missing", "visibility": None, "presence": None},
        })
        overlay = LandmarkOverlay()
        with patch.object(cv2, "line") as line, patch.object(cv2, "circle") as circle:
            overlay.draw(np.zeros((101, 101, 3), np.uint8), result, 10)
        self.assertEqual({call.args[1:3] for call in line.call_args_list}, {
            ((30, 40), (70, 40)), ((70, 40), (70, 60)), ((70, 60), (70, 80)),
            ((70, 80), (70, 90)), ((70, 90), (80, 90)), ((70, 80), (80, 90)),
        })
        self.assertEqual(circle.call_count, 6)


class ServiceTests(unittest.TestCase):
    def dependencies(self):
        camera = Mock(negotiated={"fps": 30.0})
        timestamp = 0

        def read():
            nonlocal timestamp
            timestamp += 1
            return Frame(np.zeros((720, 1280, 3), np.uint8), timestamp)

        camera.read_frame.side_effect = read
        tracker = Mock()
        tracker.process.side_effect = synthetic_result
        overlay = Mock()
        overlay.draw.side_effect = lambda pixels, result, fps: pixels
        service = CameraTestService(camera_factory=Mock(return_value=camera),
                                    tracker_factory=Mock(return_value=tracker),
                                    overlay_factory=Mock(return_value=overlay))
        self.addCleanup(service.close)
        return service, camera, tracker

    def test_shared_worker_mjpeg_stop_and_restart(self):
        service, camera, tracker = self.dependencies()
        # This test fails if the pipeline ever calls an image/video save API.
        with patch.object(cv2, "imwrite", side_effect=AssertionError("must not save")), \
             patch.object(cv2, "VideoWriter", side_effect=AssertionError("must not record")):
            service.start()
            status = wait_for(service, lambda s: s["state"] == "running")
            service.start()
            self.assertEqual(status["capture_size"], [1280, 720])
            self.assertEqual(status["output_size"], [640, 360])
            self.assertGreater(status["fps"], 0)
            self.assertLessEqual(status["fps"], 15.1)
            self.assertEqual(status["pose_points"], 1)
            with create_camera_test_app(service).test_client() as client:
                current = client.get("/api/camera/status").json
                self.assertEqual(current["pose_detected_points"], 1)
                self.assertEqual(current["legs"]["left"]["usable_points"], 0)
                self.assertEqual(current["legs"]["right"]["joints"]["knee"]["state"], "missing")
            viewer1, viewer2 = service.stream(), service.stream()
            chunk1, chunk2 = next(viewer1), next(viewer2)
            self.assertTrue(chunk1.startswith(b"--frame\r\nContent-Type: image/jpeg"))
            jpeg = chunk1.split(b"\r\n\r\n", 1)[1][:-2]
            decoded = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(decoded.shape, (360, 640, 3))
            self.assertTrue(chunk2.endswith(b"\r\n"))
            camera.open.assert_called_once()
            tracker.start.assert_called_once()
            self.assertEqual(service.stop()["state"], "stopped")
            camera.close.assert_called_once()
            tracker.close.assert_called_once()
            self.assertIsNone(service._jpeg)
            self.assertEqual(service.status()["pose_points"], 0)
            self.assertEqual(service.status()["pose_detected_points"], 0)
            self.assertIsNone(service.status()["legs"])
            service.start()
            wait_for(service, lambda s: s["state"] == "running")
            with self.assertRaises(StopIteration):
                next(viewer1)  # An old connection must not enter the new session.
            viewer2.close()
            self.assertEqual(service.stop()["state"], "stopped")
            self.assertEqual(camera.close.call_count, 2)
            self.assertEqual(tracker.close.call_count, 2)

    def test_error_paths_release_resources_and_clear_results(self):
        for failure in ("model", "camera", "read", "inference", "encode"):
            with self.subTest(failure=failure):
                service, camera, tracker = self.dependencies()
                if failure == "model":
                    tracker.start.side_effect = FileNotFoundError("missing model")
                elif failure == "camera":
                    camera.open.side_effect = OSError("camera unavailable")
                elif failure == "read":
                    # A read error after a good frame must clear the old recognition state.
                    camera.read_frame.side_effect = [
                        Frame(np.zeros((480, 640, 3), np.uint8), 1), None,
                    ]
                elif failure == "inference":
                    tracker.process.side_effect = RuntimeError("inference failed")
                with patch.object(cv2, "imencode", return_value=(False, None)) if failure == "encode" \
                        else patch.object(cv2, "imwrite"):
                    with self.assertLogs("app.camera_test", level="ERROR"):
                        service.start()
                        status = wait_for(service, lambda s: s["state"] == "error")
                        service.stop()  # Join before inspecting close calls.
                self.assertTrue(status["error"])
                self.assertEqual(status["fps"], 0)
                self.assertEqual(status["pose_points"], 0)
                self.assertEqual(status["pose_detected_points"], 0)
                self.assertIsNone(status["legs"])
                self.assertIsNone(service._jpeg)
                tracker.close.assert_called_once()
                if failure == "model":
                    service._camera_factory.assert_not_called()
                else:
                    camera.close.assert_called_once()

    def test_blocked_read_cannot_be_restarted_before_release(self):
        service, camera, tracker = self.dependencies()
        entered, release = Event(), Event()

        def read():
            entered.set()
            release.wait(timeout=3)
            return None

        camera.read_frame.side_effect = read
        try:
            service.start()
            self.assertTrue(entered.wait(timeout=3))
            self.assertEqual(service.stop(timeout=.01)["state"], "stopping")
            self.assertEqual(service.start()["state"], "stopping")
            camera.close.assert_not_called()
            camera.open.assert_called_once()
        finally:
            release.set()
            service.stop()
        camera.close.assert_called_once()
        tracker.close.assert_called_once()
        service.close()
        with self.assertRaises(RuntimeError):
            service.start()

    def test_import_and_construction_have_no_hardware_or_ai_side_effects(self):
        code = (
            "import sys; from app.camera_test import CameraTestService; "
            "CameraTestService(); "
            "assert not {'cv2', 'numpy', 'mediapipe'}.intersection(sys.modules)"
        )
        subprocess.run([sys.executable, "-S", "-c", code], check=True,
                       cwd=Path(__file__).resolve().parents[1])


class WebAndCLITests(unittest.TestCase):
    def test_page_status_control_and_existing_web(self):
        service = Mock()
        service.status.return_value = CameraTestService._initial_status()
        service.start.return_value = {**service.status.return_value, "state": "starting"}
        service.stop.return_value = service.status.return_value
        app = create_camera_test_app(service)
        with app.test_client() as client:
            page = client.get("/")
            html = page.get_data(as_text=True)
            self.assertIn("카메라 시작", html)
            self.assertIn("왼쪽 다리 인식", html)
            self.assertIn("오른쪽 다리 인식", html)
            self.assertEqual(html.count('data-joint="foot_index"'), 2)
            self.assertIn("no-store", page.headers["Cache-Control"])
            service.start.assert_not_called()
            self.assertEqual(client.get("/api/camera/status").json["state"], "stopped")
            self.assertEqual(client.get("/video_feed").status_code, 409)
            self.assertEqual(client.get("/api/camera/start").status_code, 405)
            self.assertEqual(client.post("/api/camera/start").status_code, 403)
            headers = {"X-Camera-Test": "1"}
            self.assertEqual(client.post("/api/camera/start", headers=headers).status_code, 202)
            self.assertEqual(client.post("/api/camera/stop", headers=headers).json["state"], "stopped")
            service.status.return_value = {**service.status.return_value, "state": "running"}
            service.stream.return_value = iter([b"--frame\r\n\r\nsynthetic\r\n"])
            response = client.get("/video_feed")
            self.assertIn("multipart/x-mixed-replace", response.content_type)
            self.assertIn(b"synthetic", response.data)
        with create_app(load_settings()).test_client() as client:
            self.assertEqual(client.get("/").json["camera"]["enabled"], False)
            self.assertEqual(client.get("/health").json["status"], "ok")

    def test_cli_is_opt_in_and_server_binds_loopback(self):
        from app.main import main

        with patch("app.camera_test.run_camera_test") as run:
            self.assertEqual(main(["--camera-test"]), 0)
            run.assert_called_once()
        with patch("app.camera_test.CameraTestService") as factory, \
             patch("web.camera_test.create_camera_test_app") as create, \
             patch("app.camera_test.signal.signal") as install_signal:
            create.return_value.run.side_effect = KeyboardInterrupt
            run_camera_test()
            create.return_value.run.assert_called_once_with(
                host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True,
            )
            factory.return_value.close.assert_called_once()
            handler = install_signal.call_args_list[0].args[1]
            with self.assertRaises(KeyboardInterrupt):
                handler(signal.SIGTERM, None)


if __name__ == "__main__":
    unittest.main()
