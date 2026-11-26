"""Stage 3 regression tests driven by image-space coordinates and frame times."""

from dataclasses import replace
from itertools import cycle
from math import cos, sin, tau
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from app.camera_test import CameraTestService
from app.main import main
from camera.frame import Frame
from config.habits import HabitConfig, load_habit_config
from detection.habit_events import HabitState, ScoreType
from detection.habits import HabitMonitor, LEG_KEYS, NAIL_KEY, TOUCH_KEY
from detection.landmarks import (
    FaceLandmarks, Handedness, HandLandmarks, Landmark, MOUTH_INDICES, TrackingResult,
)
from web import create_app
from web.camera_test import create_camera_test_app


SIZE = (640, 480)
LEFT, RIGHT = LEG_KEYS.values()


def point(x, y, visibility=0.9, presence=0.95):
    return Landmark(x / SIZE[0], y / SIZE[1], 0, visibility, presence)


def body(left=0, right=0, *, dx=0, dy=0, hidden=None, stride=0):
    result = {}
    for side, x, lift, step in (("left", 265, left, stride), ("right", 375, right, -stride)):
        joints = {
            "shoulder": (x, 126), "hip": (x, 260), "knee": (x + step / 2, 333 + lift * .6),
            "ankle": (x + step, 406 + lift), "heel": (x - 5 + step, 414 + lift),
            "foot_index": (x + 10 + step, 418 + lift),
        }
        for name, (px, py) in joints.items():
            result[f"{side}_{name}"] = point(px + dx, py + dy)
        if side == hidden:
            result[f"{side}_knee"] = point(x, 333, visibility=.2)
            result[f"{side}_ankle"] = point(x, 406, presence=.3)
            result[f"{side}_foot_index"] = point(x, 500)
    return result


def wave(t, hz=2, amplitude=13):
    return amplitude * sin(tau * hz * t)


def face(aperture=8, *, transform=lambda x, y: (x, y)):
    points = [point(-1, -1)] * 478
    anchors = {
        33: (267, 126), 133: (291, 126), 362: (349, 126), 263: (373, 126),
        1: (320, 151), 50: (269, 161), 280: (371, 161), 152: (320, 219),
    }
    for i, index in enumerate(MOUTH_INDICES):
        angle = tau * i / len(MOUTH_INDICES)
        anchors[index] = (320 + 18 * cos(angle), 184 + 5 * sin(angle))
    anchors[13] = (320, 184 - aperture / 2)
    anchors[14] = (320, 184 + aperture / 2)
    for index, position in anchors.items():
        points[index] = point(*transform(*position))
    return FaceLandmarks(tuple(points))


def hand(x, y, *, side=Handedness.LEFT, covering=False, transform=lambda x, y: (x, y)):
    points = {"index_tip": (x, y), "middle_tip": (x - 16, y + 46),
              "wrist": (x, y + 75), "index_mcp": (x - 12, y + 52)}
    if covering:
        points.update(wrist=(320, 191), index_mcp=(320, 187))
    return HandLandmarks(side, .99, {name: point(*transform(*xy)) for name, xy in points.items()})


def face_frame(ms, *hands, aperture=8, transform=lambda x, y: (x, y)):
    return TrackingResult(ms, SIZE, hands=hands, face=face(aperture, transform=transform))


class HabitTests(TestCase):
    def setUp(self):
        self.clock = 0

    def feed(self, monitor, seconds, frame, gaps=(67,)):
        end = self.clock + round(seconds * 1000)
        for gap in cycle(gaps):
            if self.clock >= end:
                break
            monitor.process(frame(self.clock, self.clock / 1000))
            self.clock += gap
        return monitor.snapshot()["behaviors"]

    def leg_frames(self, monitor, seconds, poses, gaps=(67,)):
        return self.feed(monitor, seconds, lambda ms, t: TrackingResult(ms, SIZE, poses(t)), gaps)

    def test_stationary_and_independent_left_right_and_simultaneous_shakes(self):
        for left, right in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(left=left, right=right):
                self.clock = 0
                monitor = HabitMonitor(HabitConfig())
                result = self.leg_frames(monitor, 5, lambda t: body(wave(t) if left else 0,
                                                                    wave(t + .1) if right else 0))
                for key, moving in ((LEFT, left), (RIGHT, right)):
                    self.assertEqual(result[key]["count"], int(moving))
                    self.assertEqual(result[key]["state"], HabitState.DETECTED if moving else HabitState.NORMAL)
                    if moving:
                        debug = next(iter(result[key]["sides"].values()))["debug"]
                        self.assertAlmostEqual(debug["frequency_hz"], 2, delta=.25)
                        self.assertGreater(debug["ankle_amplitude"], .04)
                        self.assertGreater(result[key]["repetitions"], 0)

    def test_single_motion_walking_posture_change_and_common_camera_shake(self):
        changes = {
            "single movement": lambda t: body(16 if 2.5 <= t < 2.8 else 0),
            "stand then sit": lambda t: body(left=12 if 2 < t < 4 else 0, dy=-70 if 2 < t < 4 else 0),
            "cross legs": lambda t: body(stride=50 if t > 2.5 else 0),
            "walking": lambda t: body(wave(t, 1.7, 16), wave(t + .3, 1.7, 16),
                                      dx=13 * t, dy=wave(t, 3.4, 11), stride=wave(t, 1.7, 22)),
            "camera shaking": lambda t: body(dx=wave(t), dy=wave(t + .12)),
        }
        for name, poses in changes.items():
            with self.subTest(name=name):
                self.clock = 0
                monitor = HabitMonitor(HabitConfig())
                result = self.leg_frames(monitor, 6, poses)
                self.assertEqual((result[LEFT]["count"], result[RIGHT]["count"]), (0, 0))

    def test_short_leg_loss_keeps_event_and_excludes_missing_duration(self):
        monitor = HabitMonitor(HabitConfig())
        self.leg_frames(monitor, 5, lambda t: body(wave(t), wave(t)))
        left, right = monitor.active_events
        lost = self.leg_frames(monitor, .27, lambda t: body(wave(t), wave(t), hidden="left"))
        self.assertEqual(lost[LEFT]["state"], HabitState.UNKNOWN)
        self.assertEqual(lost[LEFT]["reason"], "leg_landmarks")
        self.assertEqual(lost[LEFT]["duration_seconds"], round(left.duration_seconds, 3))
        self.assertEqual(lost[RIGHT]["state"], HabitState.DETECTED)
        recovered = self.leg_frames(monitor, 3, lambda t: body(wave(t), wave(t)))
        current_left, current_right = monitor.active_events
        self.assertEqual((current_left.event_id, current_right.event_id), (left.event_id, right.event_id))
        self.assertEqual(recovered[LEFT]["count"], 1)
        self.assertLess(current_left.duration_seconds - left.duration_seconds,
                        current_right.duration_seconds - right.duration_seconds - .2)
        self.assertEqual(monitor.completed_events, ())

    def test_long_leg_loss_finishes_at_last_observation_then_reacquires(self):
        monitor = HabitMonitor(HabitConfig())
        self.leg_frames(monitor, 5, lambda t: body(wave(t)))
        event, = monitor.active_events
        lost = self.leg_frames(monitor, 2, lambda t: body(hidden="left"))
        completed, = monitor.completed_events
        self.assertEqual(completed.event_id, event.event_id)
        self.assertEqual((completed.status, completed.end_reason), ("unobservable", "tracking_lost"))
        self.assertEqual(completed.duration_seconds, event.duration_seconds)
        self.assertAlmostEqual((completed.ended_at - event.started_at).total_seconds(), event.duration_seconds)
        self.assertEqual(lost[LEFT]["state"], HabitState.UNKNOWN)
        new = self.leg_frames(monitor, 4, lambda t: body(wave(t)))
        self.assertEqual(new[LEFT]["count"], 2)
        self.assertNotEqual(monitor.active_events[0].event_id, event.event_id)

    def test_long_shake_counts_each_cycle_once_and_rearms_after_normal(self):
        monitor = HabitMonitor(HabitConfig())
        output = self.leg_frames(monitor, 16, lambda t: body(wave(t)))
        item = output[LEFT]
        event, = monitor.active_events
        self.assertEqual(item["count"], 1)
        self.assertGreater(event.duration_seconds, 10)
        self.assertAlmostEqual(item["repetitions"], event.duration_seconds * 2, delta=2)
        self.assertEqual(item["repetitions"], event.repetition_count)
        second = self.leg_frames(monitor, 3, lambda t: body())
        completed, = monitor.completed_events
        self.assertEqual(second[LEFT]["state"], HabitState.NORMAL)
        self.assertEqual((completed.event_id, completed.end_reason), (event.event_id, "normal"))
        output = self.leg_frames(monitor, 4, lambda t: body(wave(t)))
        self.assertEqual(output[LEFT]["count"], 2)
        self.assertNotEqual(monitor.active_events[0].event_id, event.event_id)

    def test_fps_and_irregular_gaps(self):
        for gaps, hz, expected in (
            ((83,), 2, "leg_rhythm"), ((50, 102, 64, 76, 83), 2, "leg_rhythm"),
            ((250,), 1.4, "low_fps"), ((125,), 3, "low_fps"),
        ):
            with self.subTest(gaps=gaps, hz=hz):
                self.clock = 0
                monitor = HabitMonitor(HabitConfig())
                status = self.leg_frames(monitor, 6, lambda t: body(wave(t, hz)), gaps)[LEFT]
                self.assertEqual(status["reason"], expected)
                state = HabitState.DETECTED if expected == "leg_rhythm" else HabitState.UNKNOWN
                self.assertEqual(status["state"], state)
                self.assertEqual(status["count"], int(state == HabitState.DETECTED))

    def test_frame_gap_restarts_candidate_and_ends_long_unobserved_event(self):
        monitor = HabitMonitor(HabitConfig())
        self.leg_frames(monitor, 2, lambda t: body(wave(t)))
        self.assertEqual(monitor.snapshot()["behaviors"][LEFT]["state"], HabitState.CANDIDATE)
        self.clock += 350
        self.leg_frames(monitor, .07, lambda t: body(wave(t)))
        self.assertEqual(monitor.snapshot()["behaviors"][LEFT]["count"], 0)
        self.leg_frames(monitor, 4, lambda t: body(wave(t)))
        event, = monitor.active_events
        self.clock += 1600
        self.leg_frames(monitor, .067, lambda t: body(wave(t)))
        completed, = monitor.completed_events
        self.assertEqual(completed.event_id, event.event_id)
        self.assertEqual(completed.end_reason, "tracking_lost")
        self.assertEqual(completed.duration_seconds, event.duration_seconds)

    def test_brief_mouth_approach_static_dwell_and_covering(self):
        monitor = HabitMonitor(HabitConfig())
        self.feed(monitor, 1.5, lambda ms, t: face_frame(ms, hand(450, 250)))
        self.feed(monitor, .27, lambda ms, t: face_frame(ms, hand(320, 179)))
        result = self.feed(monitor, .8, lambda ms, t: face_frame(ms, hand(450, 250)))
        self.assertEqual((result[NAIL_KEY]["count"], result[TOUCH_KEY]["count"]), (0, 0))
        result = self.feed(monitor, 2, lambda ms, t: face_frame(ms, hand(320, 179)))
        self.assertEqual(result[NAIL_KEY]["reason"], "mouth_motion")
        self.assertEqual(result[NAIL_KEY]["count"], 0)
        self.assertEqual(result[TOUCH_KEY]["count"], 1)
        result = self.feed(monitor, 3, lambda ms, t: face_frame(
            ms, hand(320 + wave(t, 3, 5), 179, covering=True), aperture=8 + wave(t, 3, 2)))
        self.assertEqual(result[NAIL_KEY]["reason"], "mouth_covered")
        self.assertEqual(result[NAIL_KEY]["count"], 0)

    def test_nail_priority_applies_only_to_same_hand_and_oral_region(self):
        monitor = HabitMonitor(HabitConfig())
        result = self.feed(monitor, 12, lambda ms, t: face_frame(
            ms, hand(320 + wave(t, 3, 5), 179), hand(371, 161, side=Handedness.RIGHT),
            aperture=8 + wave(t, 3, 2)), gaps=(52, 70, 79, 66))
        self.assertEqual(result[NAIL_KEY]["count"], 1)
        self.assertEqual(result[TOUCH_KEY]["count"], 1)
        self.assertEqual(result[TOUCH_KEY]["sides"]["left"]["reason"], "nail_priority")
        nail = next(event for event in monitor.active_events if event.side == "left")
        self.assertEqual(nail.score_type, ScoreType.RULE_SCORE)
        self.assertGreater(nail.duration_seconds, 10)
        self.assertEqual(result[TOUCH_KEY]["sides"]["right"]["debug"]["region"], "cheek")

    def test_existing_mouth_touch_is_not_counted_again_as_nail(self):
        monitor = HabitMonitor(HabitConfig())
        first = self.feed(monitor, 3, lambda ms, t: face_frame(ms, hand(320, 179)))
        self.assertEqual(first[TOUCH_KEY]["count"], 1)
        result = self.feed(monitor, 3, lambda ms, t: face_frame(
            ms, hand(320 + wave(t, 3, 5), 179), aperture=8 + wave(t, 3, 2)))
        self.assertEqual(result[NAIL_KEY]["count"], 1)
        self.assertEqual(result[TOUCH_KEY]["count"], 0)
        self.assertEqual(len(monitor.snapshot()["recent_events"]), 1)

    def test_unsustained_nail_candidate_restarts_after_tracking_loss(self):
        monitor = HabitMonitor(replace(HabitConfig(), enabled=(NAIL_KEY,)))

        def motion(ms, t):
            return face_frame(ms, hand(320 + wave(t, 3, 5), 179), aperture=8 + wave(t, 3, 2))

        before = self.feed(monitor, .94, motion)
        self.assertEqual(before[NAIL_KEY]["state"], HabitState.CANDIDATE)
        self.feed(monitor, .14, lambda ms, t: face_frame(ms))
        after = self.feed(monitor, .36, motion)
        self.assertEqual(after[NAIL_KEY]["count"], 0)
        recovered = self.feed(monitor, 1, motion)
        self.assertEqual(recovered[NAIL_KEY]["count"], 1)

    def test_face_zones_move_scale_and_rotate_with_face(self):
        def transform(x, y):
            return 360 + (x - 320) * .56 - (y - 126) * .42, 116 + (x - 320) * .42 + (y - 126) * .56

        for name, position in (("eye", (279, 126)), ("nose", (320, 151)), ("cheek", (269, 161)),
                               ("chin", (320, 219)), ("mouth", (320, 184))):
            with self.subTest(region=name):
                self.clock = 0
                monitor = HabitMonitor(replace(HabitConfig(), enabled=(TOUCH_KEY,)))
                result = self.feed(monitor, 1.0, lambda ms, t: face_frame(
                    ms, hand(*position, transform=transform), transform=transform))
                self.assertEqual(result[TOUCH_KEY]["count"], 1)
                self.assertEqual(result[TOUCH_KEY]["sides"]["left"]["debug"]["region"], name)
                debug = monitor.snapshot()["face_debug"]
                self.assertAlmostEqual(debug["eye_distance_px"], 57.4)
                self.assertAlmostEqual(debug["roll_degrees"], 36.87, places=2)

    def test_face_or_hand_loss_and_reset_do_not_repeat_a_continuous_event(self):
        monitor = HabitMonitor(HabitConfig())
        contact = lambda ms, t: face_frame(ms, hand(269, 161))
        self.feed(monitor, 1.7, contact)
        original, = monitor.active_events
        for missing, reason in ((lambda ms, t: face_frame(ms), "hand_landmarks"),
                                (lambda ms, t: TrackingResult(ms, SIZE), "face_landmarks")):
            result = self.feed(monitor, .27, missing)
            self.assertEqual(result[TOUCH_KEY]["state"], HabitState.UNKNOWN)
            self.assertEqual(result[TOUCH_KEY]["reason"], reason)
            self.assertEqual(monitor.active_events[0].event_id, original.event_id)
            self.feed(monitor, .8, contact)
        monitor.reset_statistics()
        self.assertEqual(monitor.snapshot()["recent_events"], [])
        self.assertEqual(self.feed(monitor, 1, contact)[TOUCH_KEY]["count"], 0)
        self.feed(monitor, .8, lambda ms, t: face_frame(ms, hand(450, 250)))
        self.assertEqual(monitor.completed_events, ())
        self.assertEqual(self.feed(monitor, 1, contact)[TOUCH_KEY]["count"], 1)
        current, = monitor.active_events
        self.assertNotEqual(current.event_id, original.event_id)
        self.feed(monitor, 2, lambda ms, t: face_frame(ms))
        ended, = monitor.completed_events
        self.assertEqual(ended.status, "unobservable")
        self.assertEqual(ended.duration_seconds, current.duration_seconds)


class HabitWebTests(TestCase):
    headers = {"X-Camera-Test": "1"}

    def test_habit_lifecycle_with_fake_devices_and_live_mjpeg(self):
        timestamps = iter(range(0, 1_000_000, 125))
        pixels = np.zeros((480, 640, 3), np.uint8)
        camera = Mock(negotiated={"fps": 15.0})
        camera.read_frame.side_effect = lambda: Frame(pixels.copy(), next(timestamps))
        tracker = Mock()
        tracker.process.side_effect = lambda frame: replace(
            face_frame(frame.timestamp_ms, hand(269, 161)), pose=body(hidden="right")
        )
        # The real habit JPEG annotations should still run with the base drawing stubbed.
        overlay = Mock()
        overlay.draw.side_effect = lambda pixels, result, fps: pixels
        service = CameraTestService(camera_factory=Mock(return_value=camera),
                                    tracker_factory=Mock(return_value=tracker),
                                    overlay_factory=Mock(return_value=overlay), habit_config=HabitConfig())
        self.addCleanup(service.close)
        with create_camera_test_app(service).test_client() as client:
            page = client.get("/").get_data(as_text=True)
            self.assertIn("손톱 물어뜯기 의심 행동", page)
            self.assertEqual(page.count('data-joint="foot_index"'), 2)
            with client.get("/static/habit_test.js") as script:
                self.assertEqual(script.status_code, 200)
            camera.open.assert_not_called()
            tracker.start.assert_not_called()
            self.assertEqual(client.get("/health").json["stage"], 3)
            self.assertEqual(client.get("/video_feed").status_code, 409)

            started = client.post("/api/camera/start", headers=self.headers)
            self.assertEqual(started.status_code, 202)
            with service._condition:
                self.assertTrue(service._condition.wait_for(
                    lambda: service.status()["habits"]["behaviors"][TOUCH_KEY]["count"] == 1,
                    timeout=3,
                ))
            current = client.get("/api/camera/status").json
            self.assertEqual(current["state"], "running")
            self.assertGreater(current["fps"], 0)
            left, right = (current["legs"][side] for side in ("left", "right"))
            self.assertEqual(left["usable_points"], 5)
            self.assertEqual(right["usable_points"], 2)
            self.assertEqual(right["joints"]["knee"]["visibility"], .2)
            self.assertEqual(right["joints"]["ankle"]["presence"], .3)
            self.assertEqual(right["joints"]["foot_index"]["state"], "out_of_frame")
            event, = current["habits"]["recent_events"]
            self.assertIsNone(event["ended_at"])

            stream = client.get("/video_feed", buffered=False)
            self.addCleanup(stream.close)
            self.assertIn("multipart/x-mixed-replace", stream.content_type)
            chunks = iter(stream.response)
            jpeg = next(chunks).split(b"\r\n\r\n", 1)[1][:-2]
            image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(image.shape, (480, 640, 3))
            self.assertTrue(np.any(image))  # Face zones / fingertip distance on a black frame.
            stream.close()
            self.assertEqual(client.post("/api/camera/start", headers=self.headers).status_code, 200)
            camera.open.assert_called_once()
            tracker.start.assert_called_once()

            stopped = client.post("/api/camera/stop", headers=self.headers).json
            self.assertEqual(stopped["state"], "stopped")
            self.assertIsNone(stopped["legs"])
            completed, = stopped["habits"]["recent_events"]
            self.assertEqual(completed["event_id"], event["event_id"])
            self.assertEqual(completed["end_reason"], "camera_stopped")
            self.assertIsNotNone(completed["ended_at"])
            camera.close.assert_called_once()
            tracker.close.assert_called_once()

            self.assertEqual(client.post("/api/camera/start", headers=self.headers).status_code, 202)
            with service._condition:
                self.assertTrue(service._condition.wait_for(
                    lambda: service.status()["habits"]["behaviors"][TOUCH_KEY]["count"] == 1,
                    timeout=3,
                ))
            second, = client.get("/api/camera/status").json["habits"]["recent_events"]
            self.assertNotEqual(second["event_id"], event["event_id"])
            reset = client.post("/api/habits/reset", headers=self.headers).json["habits"]
            self.assertEqual(reset["recent_events"], [])
            self.assertEqual(reset["behaviors"][TOUCH_KEY]["count"], 0)
            stopped = client.post("/api/camera/stop", headers=self.headers).json
            self.assertEqual(stopped["habits"]["recent_events"], [])
            self.assertEqual(camera.close.call_count, 2)
            self.assertEqual(tracker.close.call_count, 2)

    def test_settings_are_atomic_and_camera_test_remains_separate(self):
        service = CameraTestService(habit_config=HabitConfig())
        self.addCleanup(service.close)
        with create_camera_test_app(service).test_client() as client:
            self.assertEqual(client.post("/api/habits/reset").status_code, 403)
            self.assertEqual(client.post("/api/habits/settings", headers=self.headers).status_code, 400)
            status_path = "/api/camera/status"
            before = client.get(status_path).json["habits"]["settings"]
            for data in ({"sensitivity": 1.26}, {"sensitivity": True}, {"sensitivity": "1.1"},
                         {"sensitivity": 1.1, "enabled": {NAIL_KEY: 1}},
                         {"enabled": {"unknown": True}}, {"extra": True}, {}, []):
                with self.subTest(data=data):
                    response = client.post("/api/habits/settings", headers=self.headers, json=data)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(client.get(status_path).json["habits"]["settings"], before)
            response = client.post("/api/habits/settings", headers=self.headers,
                                   json={"sensitivity": 1.2, "enabled": {RIGHT: False, NAIL_KEY: False}})
            self.assertEqual(response.status_code, 200)
            result = response.json["habits"]
            self.assertEqual(result["settings"]["sensitivity"], 1.2)
            self.assertEqual(result["behaviors"][NAIL_KEY]["reason"], "disabled")
            self.assertTrue(result["settings"]["enabled"][LEFT])
            self.assertFalse(result["settings"]["enabled"][RIGHT])
        with create_camera_test_app().test_client() as client:
            self.assertNotIn("habits", client.get("/api/camera/status").json)
            self.assertNotIn("habit-settings", client.get("/").get_data(as_text=True))
            self.assertEqual(client.post("/api/habits/settings", headers=self.headers).status_code, 404)
            self.assertEqual(client.post("/api/habits/reset", headers=self.headers).status_code, 404)
            self.assertEqual(client.get("/health").json["stage"], 2)
        with create_app().test_client() as client:
            self.assertEqual(client.get("/health").json,
                             {"status": "ok", "stage": 3, "camera_enabled": False})
            self.assertEqual(client.get("/").json["statistics"], "session_only")

    def test_cli_uses_validated_toml_only_for_habit_mode(self):
        self.assertEqual(load_habit_config(), HabitConfig())
        with TemporaryDirectory() as directory, patch("app.camera_test.run_camera_test") as run:
            path = Path(directory) / "local.toml"
            path.write_text('[habits]\nsensitivity = 0.8\nenabled = ["face_touching"]\n', encoding="utf-8")
            self.assertEqual(main(["--config", str(path), "--habit-test"]), 0)
            run.assert_called_once_with(habit_config=replace(HabitConfig(), enabled=(TOUCH_KEY,),
                                                            sensitivity=.8))
            run.reset_mock()
            path.write_text("[habits.leg]\nmin_hz = 2.8\nmax_hz = 2.0\n", encoding="utf-8")
            with self.assertLogs(level="ERROR"):
                self.assertEqual(main(["--habit-test", "--config", str(path)]), 1)
            run.assert_not_called()
            self.assertEqual(main(["--camera-test", "--config", str(path)]), 0)
            run.assert_called_once_with()
