"""Database, API and notification regressions without a camera or external requests."""

from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
import io
import json
from pathlib import Path
import sqlite3
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import DEFAULT, Mock, patch

import numpy as np

from app.camera_test import CameraTestService
from app.main import main
from app.stage4 import Stage4Runtime
from camera.frame import Frame
from config.alerts import ALERT_HABITS, AlertConfig, AlertPolicy, load_alert_config
from config.habits import HabitConfig
from database.statistics import HabitStatistics, HistoryQuery, history
from database.storage import EventStore, connect, initialize_database, utc_text
from detection.base import HabitType
from detection.habit_events import LiveHabitEvent, ScoreType
from notifications.ntfy import Delivery, NtfyTransport
from tests.test_habits import face_frame, hand
from web import create_app
from web.camera_test import create_camera_test_app


NOW = datetime(2026, 11, 24, 16, tzinfo=UTC)
LEG, NAIL, TOUCH = ALERT_HABITS


def event(event_id, habit=LEG, *, start=NOW, duration=0.5, side="left", repetitions=0):
    return LiveHabitEvent(event_id, habit, side, start, start + timedelta(seconds=.5), None,
                          duration, .86, ScoreType.RULE_SCORE, repetition_count=repetitions)


def finish(active, *, after=None, reason="normal", status="ended"):
    elapsed = active.duration_seconds if after is None else after
    return replace(active, ended_at=active.started_at + timedelta(seconds=elapsed), status=status, end_reason=reason)


def observe(runtime, record, matched=True):
    observed = record.ended_at or record.started_at + timedelta(seconds=record.duration_seconds)
    runtime.observe(record, observed, matched)


class TemporaryDatabase(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "records.sqlite3"
        self.now = NOW

    def runtime(self, config=AlertConfig(), **kwargs):
        return Stage4Runtime(self.path, config, clock=lambda: self.now, background=False, **kwargs)

    def entries(self, *, notifications=False):
        return history(self.path, HistoryQuery(), notifications=notifications)["items"]


class StorageTests(TemporaryDatabase):
    def test_insert_end_update_and_duplicate_or_stale_update(self):
        store = EventStore(self.path)
        detected = event("first")
        observed = NOW + timedelta(seconds=.5)
        store.record(detected, observed, NOW)
        self.assertEqual(self.entries()[0]["status"], "active")
        update = replace(detected, duration_seconds=3, repetition_count=6)
        store.record(update, NOW + timedelta(seconds=3), NOW)
        store.record(detected, observed, NOW)  # Out-of-order replay.
        completed = finish(update, after=8)  # Wall time includes five unobserved seconds.
        store.record(completed, completed.ended_at, NOW)
        store.record(completed, completed.ended_at, NOW)
        store.record(update, NOW + timedelta(seconds=9), NOW)  # A sealed event cannot reopen.
        EventStore(self.path)
        item, = self.entries()
        self.assertEqual((item["event_id"], item["status"], item["duration_seconds"]), ("first", "ended", 3))
        self.assertEqual(item["repetition_count"], 6)
        self.assertEqual(item["ended_at"], utc_text(NOW + timedelta(seconds=8)))
        self.assertEqual(item["notification_status"], "none")
        self.assertEqual(item["score_type"], "rule_score")

    def legacy_db(self, started_at="2026-11-25T00:00:00+09:00"):
        with connect(self.path) as db:
            db.executescript("""
                CREATE TABLE habit_events (
                    id INTEGER PRIMARY KEY,
                    habit_type TEXT NOT NULL CHECK (habit_type IN ('leg_shaking', 'hand_to_face')),
                    started_at TEXT NOT NULL, ended_at TEXT NOT NULL,
                    duration_seconds REAL NOT NULL CHECK (duration_seconds >= 0),
                    repetition_count INTEGER NOT NULL CHECK (repetition_count >= 1),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE INDEX idx_habit_events_type_started ON habit_events (habit_type, started_at);
                CREATE TABLE unrelated (keep TEXT);
                INSERT INTO unrelated VALUES ('unchanged');
            """)
            db.execute("""INSERT INTO habit_events
                          (id, habit_type, started_at, ended_at, duration_seconds, repetition_count, created_at)
                          VALUES (42, 'hand_to_face', ?, '2026-11-24T15:00:04Z', 4, 2, '2026-11-24T15:01:00')""",
                       (started_at,))

    def test_migration_keeps_legacy_id_type_fields_and_unrelated_tables(self):
        self.legacy_db()
        initialize_database(self.path)
        initialize_database(self.path)
        record, = self.entries()
        self.assertEqual((record["id"], record["event_id"], record["habit_type"], record["side"]),
                         (42, "legacy-42", "hand_to_face", "unknown"))
        self.assertEqual(record["started_at"], "2026-11-24T15:00:00.000000Z")
        self.assertEqual(record["created_at"], "2026-11-24T15:01:00.000000Z")
        self.assertEqual((record["duration_seconds"], record["repetition_count"]), (4, 2))
        self.assertIsNone(record["detected_at"])
        self.assertIsNone(record["detection_score"])
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT keep FROM unrelated").fetchone()[0], "unchanged")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        stats = HabitStatistics(self.path).today(date(2026, 11, 25))
        self.assertEqual(stats["by_habit"]["hand_to_face"]["count"], 1)
        self.assertEqual(stats["by_habit"][TOUCH]["count"], 0)

    def test_invalid_legacy_date_rolls_back_migration(self):
        self.legacy_db(started_at="unknown")
        with self.assertRaises(ValueError):
            initialize_database(self.path)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT started_at FROM habit_events WHERE id = 42").fetchone()[0], "unknown")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'habit_events_legacy'")
                             .fetchone()[0], 0)

    def test_recovery_preserves_observed_duration_and_never_resends(self):
        with self.runtime() as runtime:
            observe(runtime, event("sent", duration=5))
            self.assertTrue(runtime.dispatch_one())
            observe(runtime, event("sending", NAIL, duration=2))
            self.assertEqual(runtime.notifications.claim("dry_run", runtime.policy, NOW)["habit_type"], NAIL)
            observe(runtime, event("pending", TOUCH, duration=3))
        self.now += timedelta(hours=2)
        with self.runtime() as runtime:
            self.assertFalse(runtime.dispatch_one())
            observe(runtime, event("sent", duration=6))
            self.assertFalse(runtime.dispatch_one())
        event_rows = {row["event_id"]: row for row in self.entries()}
        self.assertEqual(event_rows["sent"]["duration_seconds"], 5)
        self.assertEqual(event_rows["sent"]["ended_at"], utc_text(NOW + timedelta(seconds=5)))
        self.assertTrue(all(row["end_reason"] == "program_interrupted" for row in event_rows.values()))
        alert_rows = {row["event_id"]: row for row in self.entries(notifications=True)}
        self.assertEqual({key: row["status"] for key, row in alert_rows.items()},
                         {"sent": "mocked", "sending": "uncertain", "pending": "cancelled"})
        self.assertEqual(alert_rows["sending"]["attempts"], 1)

    def test_second_runtime_cannot_recover_an_active_owners_database(self):
        with self.runtime() as first:
            observe(first, event("still-running"))
            with self.assertRaisesRegex(ValueError, "다른 HabiSense"):
                with self.runtime():
                    self.fail("database owner lock must be exclusive")
            self.assertEqual(self.entries()[0]["status"], "active")


class StatisticsTests(TemporaryDatabase):
    def test_korean_midnight_daily_hours_averages_and_leg_sides(self):
        midnight = datetime(2026, 11, 24, 15, tzinfo=UTC)
        store = EventStore(self.path)
        yesterday = finish(event("before", start=midnight - timedelta(microseconds=1), duration=7))
        store.record(yesterday, yesterday.ended_at, self.now)
        for record in (event("left", start=midnight, duration=6, repetitions=10),
                       event("right", start=midnight + timedelta(hours=1), duration=10, side="right", repetitions=20),
                       event("nail", NAIL, start=midnight + timedelta(hours=2), duration=2)):
            store.record(record, record.started_at + timedelta(seconds=record.duration_seconds), self.now)
        result = HabitStatistics(self.path).today(date(2026, 11, 25))
        self.assertEqual(result["totals"], {"count": 3, "total_duration_seconds": 18,
                                           "average_duration_seconds": 6, "longest_duration_seconds": 10,
                                           "repetition_count": 30})
        self.assertEqual(result["yesterday"]["count"], 1)
        self.assertEqual(result["change_from_yesterday"], {"count": 2, "percent": 200})
        self.assertEqual([r["count"] for r in result["hourly"]], [1, 1, 1] + [0] * 21)
        self.assertEqual(result["most_frequent_habit"]["habit_type"], LEG)
        self.assertEqual((result["leg_sides"]["left"]["count"], result["leg_sides"]["right"]["count"]), (1, 1))
        self.assertEqual(result["by_habit"][NAIL]["label"], "손톱 물어뜯기 의심 행동")

    def test_empty_calendar_and_missing_yesterday_baseline(self):
        EventStore(self.path)
        stats = HabitStatistics(self.path).today(date(2026, 11, 25))
        self.assertEqual(stats["totals"]["count"], 0)
        self.assertEqual(stats["totals"]["average_duration_seconds"], 0)
        self.assertEqual(len(stats["hourly"]), 24)
        self.assertIsNone(stats["most_frequent_habit"])
        self.assertIsNone(stats["change_from_yesterday"]["percent"])


class AlertTests(TemporaryDatabase):
    def test_all_thresholds_require_confirmed_observation_and_each_job_is_unique(self):
        with self.runtime() as runtime:
            for habit, threshold in ((LEG, 5), (NAIL, 2), (TOUCH, 3)):
                active = event(f"{habit}-1", habit, duration=threshold - .001)
                observe(runtime, active)
                self.assertFalse(runtime.dispatch_one())
                reached = replace(active, duration_seconds=threshold)
                observe(runtime, reached, matched=False)
                self.assertFalse(runtime.dispatch_one())
                observe(runtime, reached)
                current = replace(reached, duration_seconds=threshold + 1)
                observe(runtime, current)
                self.assertTrue(runtime.dispatch_one())
                self.assertFalse(runtime.dispatch_one())
                observe(runtime, finish(current), matched=False)
        self.assertEqual({item["status"] for item in self.entries(notifications=True)}, {"mocked"})
        self.assertEqual(len(self.entries(notifications=True)), 3)

    def test_cooldown_applies_across_leg_sides_and_resets_at_boundary(self):
        with self.runtime() as runtime:
            observe(runtime, event("left", duration=5))
            runtime.dispatch_one()
            self.now += timedelta(seconds=29)
            observe(runtime, event("right", side="right", duration=5))
            observe(runtime, event("nail", NAIL, duration=2))
            self.assertTrue(runtime.dispatch_one())
            self.assertFalse(runtime.dispatch_one())
            self.now += timedelta(seconds=1)
            observe(runtime, event("after", side="right", duration=5))
            self.assertTrue(runtime.dispatch_one())
        alerts = {row["event_id"]: (row["status"], row["reason"]) for row in self.entries(notifications=True)}
        self.assertEqual(alerts, {"left": ("mocked", None), "right": ("suppressed", "cooldown"),
                                  "nail": ("mocked", None), "after": ("mocked", None)})

    def test_per_habit_disable_and_global_disable_cancel_pending_jobs(self):
        with self.runtime() as runtime:
            runtime.public_settings({"face_touching": {"enabled": False}})
            observe(runtime, event("touch", TOUCH, duration=25))
            observe(runtime, event("nail", NAIL, duration=2))
            runtime.public_settings({"enabled": False})
            self.assertIsNone(runtime.queue_test())
            self.assertFalse(runtime.dispatch_one())
            nail, = self.entries(notifications=True)
            self.assertEqual((nail["event_id"], nail["status"], nail["reason"]), ("nail", "cancelled", "disabled"))
            self.assertEqual(len(self.entries()), 2)
        with self.runtime() as runtime:
            self.assertFalse(runtime.public_settings()["policy"]["enabled"])
            self.assertFalse(runtime.public_settings()["policy"][TOUCH]["enabled"])

    def test_retry_is_bounded_and_uncertain_outcomes_are_never_retried(self):
        transport = Mock()
        transport.send.side_effect = [Delivery("failed", "connect_error", retry_delay=1)] * 3 + [
            Delivery("uncertain", "response_unavailable")]
        with self.runtime(transport=transport) as runtime:
            first = runtime.queue_test()
            self.assertTrue(runtime.dispatch_one())
            self.assertFalse(runtime.dispatch_one())
            self.now += timedelta(seconds=1)
            self.assertTrue(runtime.dispatch_one())
            self.now += timedelta(seconds=1)
            self.assertFalse(runtime.dispatch_one())
            self.now += timedelta(seconds=1)
            self.assertTrue(runtime.dispatch_one())
            second = runtime.queue_test()
            self.assertTrue(runtime.dispatch_one())
            self.now += timedelta(days=1)
            self.assertFalse(runtime.dispatch_one())
        self.assertEqual(transport.send.call_count, 4)
        results = {row["id"]: (row["status"], row["attempts"]) for row in self.entries(notifications=True)}
        self.assertEqual(results, {first: ("failed", 3), second: ("uncertain", 1)})

    def test_retrying_sqlite_outcome_never_sends_a_second_request(self):
        transport = Mock()
        transport.send.return_value = Delivery("sent")
        with self.runtime(transport=transport) as runtime:
            runtime.queue_test()
            with patch.object(runtime.notifications, "finish", wraps=runtime.notifications.finish,
                              side_effect=[sqlite3.OperationalError("database is locked"), DEFAULT]) as finish_job:
                self.assertTrue(runtime.dispatch_one())
                self.assertEqual(finish_job.call_count, 2)
            self.assertFalse(runtime.dispatch_one())
        transport.send.assert_called_once()
        self.assertEqual(self.entries(notifications=True)[0]["status"], "sent")

    def test_reclassification_keeps_one_visible_record_and_cancels_unsent_warning(self):
        with self.runtime() as runtime:
            mouth = event("mouth-touch", TOUCH, duration=3)
            observe(runtime, mouth)
            observe(runtime, finish(mouth, status="reclassified", reason="nail_priority"), matched=False)
            observe(runtime, event("nail", NAIL, duration=2))
            self.assertTrue(runtime.dispatch_one())
            self.assertFalse(runtime.dispatch_one())
        self.assertEqual([record["event_id"] for record in self.entries()], ["nail"])
        self.assertEqual(HabitStatistics(self.path).today(date(2026, 11, 25))["totals"]["count"], 1)
        states = {row["event_id"]: row["status"] for row in self.entries(notifications=True)}
        self.assertEqual(states, {"mouth-touch": "cancelled", "nail": "mocked"})


class NtfyTests(TestCase):
    config = AlertConfig(mode="ntfy", ntfy_server="https://ntfy.example.invalid:8443",
                         topic="mock-topic", token="mock-token")

    def test_dry_run_never_constructs_a_connection(self):
        with patch("notifications.ntfy.http.client.HTTPSConnection") as connection:
            self.assertEqual(NtfyTransport(AlertConfig()).send("demo").status, "mocked")
            connection.assert_not_called()

    def test_https_json_post_and_token_use_only_minimal_payload(self):
        with patch("notifications.ntfy.http.client.HTTPSConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 200
            self.assertEqual(NtfyTransport(self.config).send("얼굴 만지기").status, "sent")
            factory.assert_called_once_with("ntfy.example.invalid", 8443, timeout=3)
            connection.connect.assert_called_once_with()
            connection.close.assert_called_once_with()
            args, kwargs = connection.request.call_args
            self.assertEqual(args, ("POST", "/"))
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer mock-token")
            self.assertEqual(json.loads(kwargs["body"]), {"topic": "mock-topic", "title": "HabiSense 습관 경고",
                                                        "message": "얼굴 만지기"})

    def test_connect_failure_tls_and_lost_response_have_distinct_outcomes(self):
        for phase, error, expected in (
            ("connect", ConnectionRefusedError(), Delivery("failed", "connect_error", 1)),
            ("connect", ssl.SSLCertVerificationError(), Delivery("failed", "tls_error")),
            ("request", ConnectionResetError(), Delivery("uncertain", "response_unavailable")),
            ("getresponse", TimeoutError(), Delivery("uncertain", "response_unavailable")),
        ):
            with self.subTest(phase=phase, outcome=expected), \
                 patch("notifications.ntfy.http.client.HTTPSConnection") as factory:
                connection = factory.return_value
                getattr(connection, phase).side_effect = error
                self.assertEqual(NtfyTransport(self.config).send("mocked"), expected)
                connection.close.assert_called_once_with()
                if phase == "connect":
                    connection.request.assert_not_called()

    def test_http_status_retry_after_and_redirect_handling(self):
        for code, header, expected in (
            (401, None, Delivery("failed", "http_401")),
            (307, None, Delivery("failed", "http_307")),
            (429, "3", Delivery("failed", "http_429", 3)),
            (429, "60", Delivery("failed", "http_429")),
            (502, None, Delivery("uncertain", "http_502")),
        ):
            with self.subTest(code=code, header=header), \
                 patch("notifications.ntfy.http.client.HTTPSConnection") as factory:
                connection = factory.return_value
                connection.getresponse.return_value.status = code
                connection.getresponse.return_value.getheader.return_value = header
                self.assertEqual(NtfyTransport(self.config).send("mocked"), expected)
                connection.request.assert_called_once()


class ApiAndIntegrationTests(TemporaryDatabase):
    headers = {"X-HabiSense": "1"}

    def test_stats_windows_date_and_paginated_type_filters(self):
        with self.runtime() as runtime:
            for name, habit, days in (("now-leg", LEG, 0), ("now-touch", TOUCH, 0), ("week", LEG, 6),
                                      ("outside-week", TOUCH, 7), ("month", NAIL, 29),
                                      ("outside-month", NAIL, 30)):
                observe(runtime, event(name, habit, start=NOW - timedelta(days=days)))
            with create_app(stage4=runtime).test_client() as client:
                self.assertEqual(client.get("/health").json, {"camera_enabled": False, "stage": 4, "status": "ok"})
                self.assertEqual(client.get("/").json["statistics"], "sqlite")
                today = client.get("/api/stats/today").json["data"]
                self.assertEqual(today["totals"]["count"], 2)
                self.assertEqual(today["start"], "2026-11-25")
                self.assertEqual(client.get("/api/stats/today?date=2026-11-19").json["data"]["totals"]["count"], 1)
                week = client.get("/api/stats/weekly").json["data"]
                self.assertEqual((len(week["daily"]), week["totals"]["count"]), (7, 3))
                self.assertEqual([day["count"] for day in week["daily"]], [1, 0, 0, 0, 0, 0, 2])
                month = client.get("/api/stats/monthly").json["data"]
                self.assertEqual((len(month["daily"]), month["totals"]["count"]), (30, 5))
                hours = client.get("/api/stats/hourly?habit_type=leg_shaking").json["data"]
                self.assertEqual(hours["hourly"][1]["count"], 1)
                result = client.get("/api/events?habit_type=leg_shaking&per_page=1&page=2").json["data"]
                self.assertEqual(result["pagination"], {"page": 2, "per_page": 1, "total": 2})
                self.assertEqual(result["items"][0]["event_id"], "week")
                result = client.get("/api/events?start=2026-11-25&end=2026-11-25").json["data"]
                self.assertEqual([row["event_id"] for row in result["items"]], ["now-touch", "now-leg"])
                result = client.get("/api/stats/weekly?start=2026-11-18&end=2026-11-19&habit_type=face_touching")
                self.assertEqual(result.json["data"]["totals"]["count"], 1)

    def test_settings_validation_and_notification_status_from_mock(self):
        config = NtfyTests.config
        mock_transport = Mock()
        mock_transport.send.return_value = Delivery("sent")
        with self.runtime(config, transport=mock_transport) as runtime, create_app(stage4=runtime).test_client() as client:
            settings = client.get("/api/settings")
            self.assertEqual(settings.status_code, 200)
            self.assertNotIn(config.topic, settings.text)
            self.assertNotIn(config.token, settings.text)
            self.assertEqual(settings.headers["Cache-Control"], "no-store")
            self.assertEqual(client.patch("/api/settings", json={"enabled": False}).status_code, 403)
            self.assertEqual(client.post("/api/notifications/test").status_code, 403)
            for patch_data in ({}, [], {"enabled": "yes"}, {"cooldown_seconds": -1}, {"token": "secret"},
                               {"leg_shaking": {"threshold_seconds": True}},
                               {"face_touching": {"threshold_seconds": 1000}}, {"mode": "ntfy"}):
                with self.subTest(patch_data=patch_data):
                    result = client.patch("/api/settings", json=patch_data, headers=self.headers)
                    self.assertEqual(result.status_code, 400)
                    self.assertEqual(result.json["error"]["code"], "invalid_request")
            self.assertEqual(client.get("/api/settings").json, settings.json)
            done = client.patch("/api/settings", headers=self.headers,
                                json={"cooldown_seconds": 10, "nail_biting": {"threshold_seconds": 4}})
            self.assertEqual(done.status_code, 200)
            self.assertEqual(done.json["data"]["policy"][NAIL]["threshold_seconds"], 4)
            job = client.post("/api/notifications/test", headers=self.headers)
            self.assertEqual(job.status_code, 202)
            alert_id = job.json["data"]["id"]
            self.assertTrue(runtime.dispatch_one())
            alerts = client.get("/api/notifications?start=2026-11-25&per_page=1").json["data"]
            self.assertEqual((alerts["items"][0]["id"], alerts["items"][0]["status"]), (alert_id, "sent"))
            self.assertEqual(client.get("/api/notifications?habit_type=leg_shaking").json["data"]["items"], [])
            mock_transport.send.assert_called_once_with("HabiSense 테스트 알림입니다.")
            client.patch("/api/settings", headers=self.headers, json={"enabled": False})
            self.assertEqual(client.post("/api/notifications/test", headers=self.headers).status_code, 409)

    def test_invalid_dates_pagination_and_type_filters_return_json(self):
        with self.runtime() as runtime, create_app(stage4=runtime).test_client() as client:
            for path in ("/api/stats/today?date=2026-14-01", "/api/stats/weekly?start=2020-11-11",
                         "/api/events?start=2026-11-26&end=2026-11-24", "/api/events?start=9999-12-31",
                         "/api/notifications?page=0", "/api/events?per_page=101", "/api/events?page=1.2",
                         "/api/stats/monthly?habit_type='OR 1=1"):
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json["error"]["code"], "invalid_request")
            method = client.get("/api/notifications/test")
            self.assertEqual(method.status_code, 405)
            self.assertEqual(method.json["error"]["code"], "method_not_allowed")
            self.assertIn("POST", method.headers["Allow"])

    def test_camera_pipeline_records_even_when_notification_blocks_and_fails(self):
        sending, release = Event(), Event()
        transport = Mock()

        def fail_after_wait(_message):
            sending.set()
            release.wait(timeout=3)
            raise TimeoutError("simulated lost response")

        transport.send.side_effect = fail_after_wait
        policy = AlertPolicy().revised({"face_touching": {"threshold_seconds": .5}})
        config = replace(AlertConfig(), policy=policy)
        with Stage4Runtime(self.path, config, transport=transport) as runtime:
            times = iter(range(0, 1_000_000, 125))
            pixels = np.zeros((480, 640, 3), np.uint8)
            camera = Mock(negotiated={"fps": 15.0})
            camera.read_frame.side_effect = lambda: Frame(pixels.copy(), next(times))
            tracker = Mock()
            tracker.process.side_effect = lambda frame: face_frame(frame.timestamp_ms, hand(269, 161))
            overlay = Mock()
            overlay.draw.side_effect = lambda image, *_args: image
            service = CameraTestService(camera_factory=lambda: camera, tracker_factory=lambda _: tracker,
                                        overlay_factory=lambda: overlay,
                                        habit_config=replace(HabitConfig(), enabled=(TOUCH,)),
                                        event_observer=runtime.observe)
            client = create_camera_test_app(service, stage4=runtime).test_client()
            try:
                self.assertEqual(client.get("/health").json["stage"], 4)
                self.assertIn('id="notification-test"', client.get("/").text)
                self.assertNotIn('id="notification-test"', create_camera_test_app(service).test_client().get("/").text)
                camera.open.assert_not_called()
                self.assertEqual(client.get("/api/events").json["data"]["items"], [])
                control = {"X-Camera-Test": "1"}
                self.assertEqual(client.post("/api/camera/start", headers=control).status_code, 202)
                self.assertTrue(sending.wait(timeout=3))
                before = service.status()["frames_processed"]
                with service._condition:
                    self.assertTrue(service._condition.wait_for(
                        lambda: service.status()["frames_processed"] > before + 1, timeout=3))
                self.assertEqual(self.entries()[0]["status"], "active")
                reset = client.post("/api/habits/reset", headers=control).json["habits"]
                self.assertEqual(reset["behaviors"][TOUCH]["count"], 0)
                self.assertEqual(client.post("/api/camera/stop", headers=control).json["state"], "stopped")
            finally:
                service.close()
                release.set()
        record, = self.entries()
        self.assertEqual(record["end_reason"], "camera_stopped")
        self.assertGreater(record["duration_seconds"], .5)
        self.assertEqual(record["notification_status"], "uncertain")
        transport.send.assert_called_once()
        camera.close.assert_called_once()
        tracker.close.assert_called_once()

    def test_demo_forces_isolated_db_and_never_uses_device_or_network(self):
        EventStore(self.path).record(finish(event("user-only")), NOW + timedelta(seconds=.5), NOW)
        before = self.path.read_bytes()
        config = self.path.with_suffix(".toml")
        config.write_text(f'[database]\npath = "{self.path}"\n[notifications]\nmode = "ntfy"\n', encoding="utf-8")
        result = io.StringIO()
        with patch("camera.usb.USBCamera.open") as camera, \
             patch("detection.tracker.MediaPipeTracker.start") as ai, \
             patch("notifications.ntfy.http.client.HTTPSConnection") as connection, redirect_stdout(result):
            self.assertEqual(main(["--stage4-demo", "--config", str(config)]), 0)
            camera.assert_not_called()
            ai.assert_not_called()
            connection.assert_not_called()
        summary = json.loads(result.getvalue())
        self.assertTrue(summary["demo"])
        self.assertEqual(summary["mode"], "dry_run")
        self.assertEqual(summary["statistics"]["totals"]["count"], 3)
        self.assertEqual({row["status"] for row in summary["notifications"]["items"]}, {"mocked"})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([row["event_id"] for row in self.entries()], ["user-only"])

    def test_alert_config_defaults_explicit_overrides_and_https_validation(self):
        with patch.dict("os.environ", clear=True):
            self.assertEqual(load_alert_config(), AlertConfig(mode="ntfy", topic="habisense"))
        config = self.path.with_suffix(".toml")
        config.write_text('[notifications]\nmode = "dry_run"\n', encoding="utf-8")
        with patch.dict("os.environ", clear=True):
            self.assertEqual(load_alert_config(config), AlertConfig())
        config.write_text('[notifications]\nmode = "ntfy"\nntfy_server = "https://ntfy.example.invalid"\n',
                          encoding="utf-8")
        with patch.dict("os.environ", {"HABISENSE_NTFY_TOPIC": "", "HABISENSE_NTFY_TOKEN": ""}):
            with self.assertRaises(ValueError):
                load_alert_config(config)
        with patch.dict("os.environ", {"HABISENSE_NTFY_TOPIC": "private-topic", "HABISENSE_NTFY_TOKEN": "secret-token"}):
            loaded = load_alert_config(config)
            self.assertEqual((loaded.topic, loaded.token), ("private-topic", "secret-token"))
            self.assertNotIn("secret-token", repr(loaded))
        with patch.dict("os.environ", {"HABISENSE_NTFY_TOPIC": "override-topic", "HABISENSE_NTFY_TOKEN": ""}):
            self.assertEqual(load_alert_config().topic, "override-topic")
        for server in ("http://ntfy.example.invalid", "https://user:pw@example.invalid", "https://example.invalid/topic"):
            with self.subTest(server=server), self.assertRaises(ValueError):
                AlertConfig(ntfy_server=server)
        with self.assertRaises(ValueError):
            AlertConfig(max_attempts=True)

    def test_cli_monitor_connects_persistence_and_web_binds_only_loopback(self):
        config = self.path.with_suffix(".toml")
        config.write_text(f'[database]\npath = "{self.path}"\n[web]\nhost = "0.0.0.0"\nport = 9000\n', encoding="utf-8")
        with patch("app.camera_test.run_camera_test") as camera:
            self.assertEqual(main(["--monitor", "--config", str(config)]), 0)
            parameters = camera.call_args.kwargs
            self.assertEqual(parameters["habit_config"], HabitConfig())
            self.assertEqual(parameters["stage4"].path, self.path)
            camera.assert_called_once()
        with patch("flask.Flask.run") as flask:
            self.assertEqual(main(["--web", "--config", str(config)]), 0)
            flask.assert_called_once_with(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
