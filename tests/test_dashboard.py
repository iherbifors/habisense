"""Stage 5 integration checks with synthetic inputs and no external delivery."""

import csv
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import io
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from app.dashboard import create_dashboard
from app.dashboard_demo import DemoTracker, seed_history
from app.main import main
from app.stage4 import Stage4Runtime
from camera.frame import Frame
from config.alerts import AlertConfig, AlertPolicy
from config.habits import HabitConfig
from database.statistics import SEOUL
from database.storage import EventStore, connect
from detection.habits import HabitMonitor
from detection.landmarks import TrackingResult
from notifications.ntfy import Delivery
from tests.test_habits import body, face_frame, hand, wave
from tests.test_stage4 import LEG, NAIL, TOUCH, event, finish


NOW = datetime(2026, 11, 24, 16, tzinfo=UTC)
CONTROL = {"X-HabiSense": "1"}
CAMERA_CONTROL = {"X-Camera-Test": "1"}


def wait_state(service, predicate):
    with service._condition:
        if not service._condition.wait_for(lambda: predicate(service.status()), timeout=3):
            raise AssertionError(service.status())
    return service.status()


class DashboardTestCase(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "habits.sqlite3"

    def runtime(self, *, demo=False, config=AlertConfig(), transport=None, background=False):
        return Stage4Runtime(self.path, config, clock=lambda: NOW, demo=demo, transport=transport,
                             background=background)

    def app(self, runtime, **options):
        return create_dashboard(runtime, HabitConfig(), **options)


class DashboardPagesTests(DashboardTestCase):
    def test_all_pages_and_static_assets_in_empty_dashboard(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            for path, heading in (("/", '<h1><span id="nickname">지킴이</span>님</h1>'), ("/live", "<h1>모니터링</h1>"),
                                  ("/report", "<h1>리포트</h1>"), ("/settings", "<h1>설정</h1>")):
                with self.subTest(path=path):
                    page = client.get(path)
                    self.assertEqual(page.status_code, 200)
                    self.assertIn(heading, page.text)
                    self.assertEqual(page.text.count('aria-current="page"'), 1)
                    self.assertNotIn('data-demo="true"', page.text)
                    self.assertNotIn('src="https://', page.text)
                    self.assertIn("default-src 'self'", page.headers["Content-Security-Policy"])
            with client.get("/static/dashboard.css") as css, client.get("/static/dashboard.js") as js:
                self.assertEqual((css.status_code, js.status_code), (200, 200))
            for old, target in (("/statistics", "/report"), ("/records", "/report#history")):
                moved = client.get(old)
                self.assertEqual(moved.status_code, 302)
                self.assertTrue(moved.headers["Location"].endswith(target))
            for asset in ("leaf", "tori", "pony"):
                for mood in ("happy", "angry"):
                    with client.get(f"/static/characters/{asset}_{mood}.webp") as image:
                        self.assertEqual(image.status_code, 200)
            health = client.get("/health").json
            self.assertEqual(health, {"stage": 5, "status": "ok", "camera_enabled": False, "demo": False})
            self.assertEqual(client.get("/api/camera/status").json["state"], "stopped")
            self.assertEqual(client.get("/video_feed").status_code, 409)
            self.assertEqual(client.get("/api/stats/today").json["data"]["totals"]["count"], 0)
            self.assertEqual(client.get("/api/events").json["data"]["items"], [])

    def test_same_origin_controls_and_untrusted_hosts(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            self.assertEqual(client.get("/", headers={"Host": "example.invalid"}).status_code, 400)
            self.assertEqual(client.patch("/api/dashboard/settings", json={"camera": {"fps": 20}}).status_code, 403)
            self.assertEqual(client.patch("/api/dashboard/overlay", json={"face": False}).status_code, 403)
            self.assertEqual(client.post("/api/camera/start").status_code, 403)
            self.assertEqual(client.post("/api/dashboard/demo/reset", headers=CONTROL,
                                         json={"confirm": True}).status_code, 403)

    def test_dashboard_cli_and_legacy_flags_keep_camera_opt_in(self):
        config = self.path.with_suffix(".toml")
        config.write_text(f'[database]\npath = "{self.path}"\n', encoding="utf-8")

        def use_flask(app, service):
            self.assertFalse(service._thread)
            self.assertEqual(app.test_client().get("/health").json["stage"], 5)

        with patch("app.dashboard.serve_local", side_effect=use_flask) as serve, \
             patch("camera.usb.USBCamera.open") as usb, patch("detection.tracker.MediaPipeTracker.start") as ai:
            self.assertEqual(main(["--dashboard", "--config", str(config)]), 0)
            serve.assert_called_once()
            usb.assert_not_called()
            ai.assert_not_called()
        with patch("flask.Flask.run", side_effect=KeyboardInterrupt) as serve:
            self.assertEqual(main(["--dashboard", "--config", str(config)]), 0)
            serve.assert_called_once_with(host="127.0.0.1", port=5000, debug=False, use_reloader=False, threaded=True)
        with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as invalid:
            main(["--demo"])
        self.assertEqual(invalid.exception.code, 2)


class DashboardPreferencesTests(DashboardTestCase):
    def test_capture_sensitivity_confirm_time_and_advanced_settings_persist(self):
        changes = {
            "camera": {"device": "/dev/video12", "width": 1280, "height": 720, "fps": 20},
            "habits": {
                "confirm_s": .8, "sensitivities": {"left_leg_shaking": .77, "right_leg_shaking": 1.24},
                "enabled": {"nail_biting": False}, "leg": {"min_amplitude": .059}, "face": {"mouth_distance": .23},
            },
        }
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            applied = client.patch("/api/dashboard/settings", json=changes, headers=CONTROL)
            self.assertEqual(applied.status_code, 200, applied.json)
            self.assertEqual(applied.json["data"]["camera"], changes["camera"])
            response = client.patch("/api/settings", json={"leg_shaking": {"threshold_seconds": 8}}, headers=CONTROL)
            self.assertEqual(response.status_code, 200)
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            saved = client.get("/api/dashboard/settings").json["data"]
            self.assertEqual(saved["camera"], changes["camera"])
            self.assertEqual(saved["habits"]["sensitivities"]["right_leg_shaking"], 1.24)
            self.assertFalse(saved["habits"]["enabled"]["nail_biting"])
            self.assertEqual(saved["habits"]["confirm_s"], .8)
            self.assertEqual(saved["habits"]["leg"]["min_amplitude"], .059)
            self.assertEqual(saved["habits"]["face"]["mouth_distance"], .23)
            self.assertEqual(client.get("/api/settings").json["data"]["policy"][LEG]["threshold_seconds"], 8)
            restored = client.post("/api/dashboard/settings/reset", headers=CONTROL).json["data"]
            self.assertEqual(restored["habits"]["sensitivities"]["right_leg_shaking"], 1.0)
            self.assertTrue(restored["habits"]["enabled"]["nail_biting"])
            self.assertEqual(restored["camera"], changes["camera"])

    def test_invalid_settings_are_rejected_without_partial_changes(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            before = client.get("/api/dashboard/settings").json
            for value in (
                {"camera": {"device": "/etc/passwd"}}, {"camera": {"fps": True}}, {"camera": {"width": 100}},
                {"habits": {"confirm_s": 2}}, {"habits": {"face": {"max_tip_speed": .5, "min_tip_speed": .6}}},
                {"habits": {"sensitivities": {"nail_biting": .2}}},
                {"delivery": {"ntfy_server": "http://unsafe.invalid"}},
                {"camera": {"fps": 18}, "delivery": {"token": "secret"}},
            ):
                with self.subTest(value=value):
                    response = client.patch("/api/dashboard/settings", json=value, headers=CONTROL)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(client.get("/api/dashboard/settings").json, before)

    def test_delivery_settings_are_write_only_for_topic_and_never_store_token(self):
        transport = Mock()
        transport.send.side_effect = [Delivery("sent"), Delivery("failed", "http_401")]
        credentials = {"topic": "seed-topic", "token": "mock-secret-token"}
        with self.runtime(transport=transport) as runtime, self.app(runtime, **credentials).test_client() as client, \
             patch("http.client.HTTPSConnection") as network:
            result = client.patch("/api/dashboard/settings", headers=CONTROL, json={
                "delivery": {"mode": "ntfy", "ntfy_server": "https://ntfy.sh/", "topic": "replacement-topic"},
            })
            self.assertEqual(result.status_code, 200, result.json)
            self.assertTrue(result.json["data"]["delivery"]["topic_configured"])
            for secret in ("replacement-topic", "mock-secret-token", "seed-topic"):
                self.assertNotIn(secret, result.text)
                self.assertNotIn(secret, client.get("/api/settings").text)
            invalid = client.patch("/api/dashboard/settings", headers=CONTROL,
                                   json={"delivery": {"ntfy_server": "https://elsewhere.invalid"}})
            self.assertEqual(invalid.status_code, 400)
            with connect(self.path) as db:
                saved = db.execute("SELECT settings_json FROM dashboard_settings").fetchone()[0]
                self.assertNotIn("mock-secret-token", saved)
            for _ in range(2):
                self.assertEqual(client.post("/api/notifications/test", headers=CONTROL).status_code, 202)
                self.assertTrue(runtime.dispatch_one())
            alerts = client.get("/api/notifications").json["data"]["items"]
            self.assertEqual([row["status"] for row in alerts], ["failed", "sent"])
            self.assertEqual(alerts[0]["reason"], "http_401")
            network.assert_not_called()
        with self.runtime(transport=Mock()) as runtime, self.app(runtime, **credentials).test_client():
            self.assertEqual(runtime.config.mode, "ntfy")
            self.assertEqual(runtime.config.topic, "replacement-topic")

    def test_delivery_target_switch_cancels_old_pending_without_sending(self):
        with self.runtime(transport=Mock()) as runtime, self.app(runtime).test_client() as client:
            self.assertEqual(client.post("/api/notifications/test", headers=CONTROL).status_code, 202)
            applied = client.patch("/api/dashboard/settings", headers=CONTROL,
                                   json={"delivery": {"ntfy_server": "https://changed.invalid"}})
            self.assertEqual(applied.status_code, 200)
            self.assertFalse(runtime.dispatch_one())
            alert, = client.get("/api/notifications").json["data"]["items"]
            self.assertEqual((alert["status"], alert["reason"]), ("cancelled", "delivery_changed"))

    def test_shared_layers_validation(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as first:
            result = first.patch("/api/dashboard/overlay", headers=CONTROL, json={"pose": False, "face": False})
            self.assertEqual(result.json["data"], {"pose": False, "face": False, "hands": True})
            invalid = first.patch("/api/dashboard/overlay", headers=CONTROL, json={"hands": "true"})
            self.assertEqual(invalid.status_code, 400)
            self.assertEqual(first.get("/api/dashboard/overlay").json, result.json)


class DashboardHistoryTests(DashboardTestCase):
    def test_filter_sort_page_and_safe_local_time_csv(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            for key, kind, when in ((" =A1", LEG, NOW), ("earlier", LEG, NOW - timedelta(hours=1)),
                                    ("face", TOUCH, NOW), ("yesterday", NAIL, NOW - timedelta(days=1))):
                record = finish(event(key, kind, start=when, duration=4))
                runtime.events.record(record, record.ended_at, NOW)
            base = "start=2026-11-25&end=2026-11-25&habit_type=leg_shaking"
            history = client.get("/api/events?" + base + "&order=asc&per_page=1&page=2").json["data"]
            self.assertEqual(history["pagination"], {"total": 2, "per_page": 1, "page": 2})
            self.assertEqual(history["items"][0]["event_id"], " =A1")
            newest = client.get("/api/events?" + base + "&order=desc&per_page=1").json["data"]
            self.assertEqual(newest["items"][0]["event_id"], " =A1")
            with client.get("/api/events/export.csv?" + base + "&order=asc&per_page=1") as exported:
                self.assertEqual(exported.status_code, 200)
                self.assertEqual(exported.headers["Cache-Control"], "no-store, no-cache, must-revalidate, max-age=0")
                self.assertIn("attachment", exported.headers["Content-Disposition"])
                self.assertTrue(exported.data.startswith(b"\xef\xbb\xbf"))
                header, old, new = list(csv.reader(io.StringIO(exported.data.decode("utf-8-sig"))))
                self.assertIn("시작 (한국 시간)", header)
                self.assertEqual(old[0], "earlier")
                self.assertEqual(new[0], "' =A1")
                self.assertEqual(new[3], "2026-11-25T01:00:00+09:00")
            for url in ("/api/events?order=some", "/api/events/export.csv?start=bad",
                        "/api/events/export.csv?habit_type=invalid"):
                self.assertEqual(client.get(url).status_code, 400)

    def test_csv_reports_initial_sqlite_failure_as_json(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            with patch("web.event_csv.event_rows", side_effect=sqlite3.OperationalError("unavailable")):
                response = client.get("/api/events/export.csv")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json["error"]["code"], "storage_unavailable")


class DashboardLifecycleTests(DashboardTestCase):
    def test_fake_camera_start_stop_restart_and_failed_alert_keep_recording(self):
        import numpy as np

        sending, release = Event(), Event()
        transport = Mock()

        def blocked_failure(_message):
            sending.set()
            release.wait(timeout=3)
            return Delivery("uncertain", "response_unavailable")

        transport.send.side_effect = blocked_failure
        policy = AlertPolicy().revised({"face_touching": {"threshold_seconds": .5}})
        capture = Mock(negotiated={"fps": 15.0})
        tracker = Mock()
        overlay = Mock()
        pixels = np.zeros((480, 640, 3), np.uint8)
        times = iter(range(0, 1000000, 80))
        capture.read_frame.side_effect = lambda: Frame(pixels.copy(), next(times))
        tracker.process.side_effect = lambda sample: face_frame(sample.timestamp_ms, hand(269, 161))
        overlay.draw.side_effect = lambda pixels, _result, _fps: pixels
        options = {"camera_factory": lambda: capture, "tracker_factory": lambda _: tracker,
                   "overlay_factory": lambda: overlay}
        with Stage4Runtime(self.path, replace(AlertConfig(), policy=policy), transport=transport) as runtime:
            app = self.app(runtime, camera_options=options)
            service = app.extensions["camera_test"]
            client = app.test_client()
            try:
                capture.open.assert_not_called()
                self.assertEqual(client.post("/api/camera/start", headers=CAMERA_CONTROL).status_code, 202)
                self.assertTrue(sending.wait(timeout=3))
                first = service.status()["frames_processed"]
                wait_state(service, lambda s: s["frames_processed"] > first + 1)
                record, = client.get("/api/events?habit_type=face_touching").json["data"]["items"]
                started = datetime.fromisoformat(record["started_at"]).astimezone(SEOUL).date().isoformat()
                self.assertEqual(client.get("/api/stats/today?date=" + started).json["data"]["by_habit"][TOUCH]["count"], 1)
                self.assertEqual(record["status"], "active")
                self.assertEqual(client.post("/api/camera/start", headers=CAMERA_CONTROL).status_code, 200)
                capture.open.assert_called_once()
                response = client.get("/video_feed", buffered=False)
                try:
                    self.assertIn(b"Content-Type: image/jpeg", next(iter(response.response)))
                finally:
                    response.close()
                self.assertEqual(client.post("/api/habits/reset", headers=CAMERA_CONTROL).status_code, 200)
                self.assertEqual(client.post("/api/camera/stop", headers=CAMERA_CONTROL).json["state"], "stopped")
                self.assertEqual(client.get("/api/events").json["data"]["items"][0]["event_id"], record["event_id"])
                self.assertEqual(client.get("/api/events").json["data"]["items"][0]["status"], "ended")
                newer = client.patch("/api/dashboard/settings", headers=CONTROL, json={"camera": {"fps": 22}})
                self.assertEqual(newer.status_code, 200)
                restarted = client.post("/api/camera/start", headers=CAMERA_CONTROL).json
                self.assertEqual(restarted["target_fps"], 22)
                wait_state(service, lambda s: s["state"] == "running")
                release.set()
                client.post("/api/camera/stop", headers=CAMERA_CONTROL)
            finally:
                release.set()
                service.close()
        with connect(self.path) as db:
            self.assertEqual([tuple(row) for row in db.execute("SELECT attempts, status FROM notifications")],
                             [(1, "uncertain")])
        self.assertEqual(transport.send.call_count, 1)
        self.assertEqual(capture.open.call_count, 2)
        self.assertEqual(capture.close.call_count, 2)

    def test_missing_model_camera_connect_failure_and_disconnect_leave_stats_available(self):
        import numpy as np

        with self.runtime() as runtime:
            for path in ("model", "open", "read"):
                with self.subTest(path=path):
                    camera = Mock(negotiated={"fps": 15})
                    tracker = Mock()
                    overlay = Mock()
                    overlay.draw.side_effect = lambda pixels, _result, _fps: pixels
                    if path == "model":
                        tracker.start.side_effect = FileNotFoundError("모델 파일 누락")
                    elif path == "open":
                        camera.open.side_effect = OSError("카메라 연결 실패")
                    else:
                        image = np.zeros((120, 160, 3), np.uint8)
                        camera.read_frame.side_effect = [Frame(image, 100), None]
                        tracker.process.return_value = TrackingResult(100, (160, 120))
                    app = self.app(runtime, camera_options={"camera_factory": lambda: camera,
                                   "tracker_factory": lambda _: tracker, "overlay_factory": lambda: overlay})
                    service = app.extensions["camera_test"]
                    self.addCleanup(service.close)
                    with app.test_client() as client, self.assertLogs("app.camera_test", level="ERROR"):
                        self.assertEqual(client.post("/api/camera/start", headers=CAMERA_CONTROL).status_code, 202)
                        state = wait_state(service, lambda s: s["state"] == "error")
                        self.assertTrue(state["error"])
                        tracker.close.assert_called_once()
                        if path == "model":
                            camera.open.assert_not_called()
                        else:
                            camera.close.assert_called_once()
                        self.assertEqual(client.get("/api/stats/today").status_code, 200)
                        self.assertEqual(client.get("/api/dashboard/settings").status_code, 200)
                        self.assertEqual(client.get("/video_feed").status_code, 409)

    def test_independent_sensitivities_reach_existing_algorithm(self):
        monitor = HabitMonitor(HabitConfig(), sensitivities={"left_leg_shaking": .75, "right_leg_shaking": 1.25})
        for ms in range(0, 6000, 67):
            lift = wave(ms / 1000, amplitude=3.4)
            monitor.process(TrackingResult(ms, (640, 480), body(lift, lift)))
        results = monitor.snapshot()["behaviors"]
        self.assertEqual(results["left_leg_shaking"]["count"], 0)
        self.assertEqual(results["right_leg_shaking"]["count"], 1)

    def test_demo_tracker_exercises_all_four_action_cards(self):
        import numpy as np

        tracker = DemoTracker(None)
        tracker.start()
        monitor = HabitMonitor(HabitConfig())
        pixels = np.zeros((480, 640, 3), np.uint8)
        for ms in range(0, 33000, 67):
            monitor.process(tracker.process(Frame(pixels, ms)))
        results = monitor.snapshot()["behaviors"]
        for key in ("left_leg_shaking", "right_leg_shaking", "nail_biting", "face_touching"):
            self.assertGreaterEqual(results[key]["count"], 1, results[key])


class DashboardDemoTests(DashboardTestCase):
    def test_demo_cli_has_independent_temp_db_and_cannot_send_real_notifications(self):
        existing = EventStore(self.path)
        original = finish(event("real-only", duration=5))
        existing.record(original, original.ended_at, NOW)
        before = self.path.read_bytes()
        config = self.path.with_suffix(".toml")
        config.write_text(f'[database]\npath = "{self.path}"\n[notifications]\nmode = "ntfy"\n', encoding="utf-8")
        live_path = []

        def validate(app, service):
            dashboard = app.extensions["dashboard"]
            runtime = dashboard.runtime
            live_path.append(runtime.path)
            self.assertNotEqual(runtime.path, self.path)
            self.assertEqual(runtime.config.mode, "dry_run")
            self.assertFalse(service._thread)
            with app.test_client() as client:
                self.assertIn('data-demo="true"', client.get("/").text)
                self.assertFalse(client.get("/health").json["camera_enabled"])
                for endpoint, count in (("today", 1), ("weekly", 7), ("monthly", 30)):
                    summary = client.get("/api/stats/" + endpoint).json["data"]
                    self.assertGreater(summary["totals"]["count"], 0)
                    self.assertEqual(len(summary["daily"]), count)
                blocked = client.patch("/api/dashboard/settings", headers=CONTROL,
                                       json={"delivery": {"mode": "ntfy", "topic": "example-topic"}})
                self.assertEqual(blocked.status_code, 400)
                self.assertEqual(client.patch("/api/dashboard/settings", headers=CONTROL,
                                              json={"habits": {"sensitivities": {"face_touching": 1.2}}}).status_code, 200)
                self.assertEqual(client.post("/api/notifications/test", headers=CONTROL).status_code, 202)
                with client.get("/api/events/export.csv") as response:
                    self.assertIn("habisense-demo-events.csv", response.headers["Content-Disposition"])
                    self.assertNotIn(b"real-only", response.data)
            service.close()

        with patch("app.dashboard.serve_local", side_effect=validate), \
             patch("camera.usb.USBCamera.open") as usb, patch("detection.tracker.MediaPipeTracker.start") as ai, \
             patch("http.client.HTTPSConnection") as network:
            self.assertEqual(main(["--dashboard", "--demo", "--config", str(config)]), 0)
            usb.assert_not_called()
            ai.assert_not_called()
            network.assert_not_called()
        self.assertFalse(live_path[0].exists())
        self.assertEqual(self.path.read_bytes(), before)

    def test_demo_reset_requires_confirmation_and_clears_demo_history_only(self):
        with self.runtime(demo=True) as runtime:
            seed_history(runtime)
            while runtime.dispatch_one():
                pass
            with self.app(runtime).test_client() as client:
                self.assertGreater(client.get("/api/events").json["data"]["pagination"]["total"], 0)
                statuses = client.get("/api/notifications").json["data"]["items"]
                self.assertEqual(len(statuses), 3)
                self.assertTrue(all(row["status"] == "mocked" for row in statuses))
                reset = "/api/dashboard/demo/reset"
                self.assertEqual(client.post(reset, headers=CONTROL, json={"confirm": 1}).status_code, 400)
                self.assertEqual(client.post(reset, headers=CONTROL, json={"confirm": True}).status_code, 200)
                self.assertEqual(client.get("/api/events").json["data"]["items"], [])
                self.assertEqual(client.get("/api/notifications").json["data"]["items"], [])
                self.assertEqual(client.get("/api/stats/monthly").json["data"]["totals"]["count"], 0)


class DashboardProfileTests(DashboardTestCase):
    def test_profile_and_goals_are_validated_and_persisted(self):
        with self.runtime() as runtime:
            with self.app(runtime).test_client() as client:
                profile = client.get("/api/dashboard/settings").json["data"]["profile"]
                self.assertEqual(profile, {"nickname": "지킴이", "avatar": "female", "main_goal": "leg_shaking",
                                           "goals": {"leg_shaking": 5, "nail_biting": 3, "face_touching": 5}})
                changed = client.patch("/api/dashboard/settings", headers=CONTROL, json={"profile": {
                    "nickname": "  하영 ", "avatar": "male", "goals": {"nail_biting": 0}, "main_goal": "nail_biting"}})
                self.assertEqual(changed.status_code, 200)
                saved = changed.json["data"]["profile"]
                self.assertEqual((saved["nickname"], saved["avatar"], saved["main_goal"]), ("하영", "male", "nail_biting"))
                self.assertEqual(saved["goals"], {"leg_shaking": 5, "nail_biting": 0, "face_touching": 5})
                for invalid in ({"nickname": ""}, {"nickname": "가" * 13}, {"nickname": "a\nb"}, {"avatar": "robot"},
                                {"goals": {"leg_shaking": -1}}, {"goals": {"leg_shaking": 1.5}},
                                {"goals": {"leg_shaking": True}}, {"goals": {"sleep": 1}}, {"main_goal": "hand_to_face"}):
                    with self.subTest(invalid=invalid):
                        response = client.patch("/api/dashboard/settings", headers=CONTROL, json={"profile": invalid})
                        self.assertEqual(response.status_code, 400)
                self.assertEqual(client.get("/api/dashboard/settings").json["data"]["profile"], saved)
                page = client.get("/").text
                self.assertIn("하영", page)
                self.assertIn("avatar-male.svg", page)
                self.assertIn("tori_happy.webp", page)
            with self.app(runtime).test_client() as reopened:
                self.assertEqual(reopened.get("/api/dashboard/settings").json["data"]["profile"]["nickname"], "하영")

    def test_profile_markup_is_escaped(self):
        with self.runtime() as runtime, self.app(runtime).test_client() as client:
            self.assertEqual(client.patch("/api/dashboard/settings", headers=CONTROL,
                                          json={"profile": {"nickname": "<b>x</b>"}}).status_code, 200)
            page = client.get("/").text
            self.assertNotIn("<b>x</b>", page)
            self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
