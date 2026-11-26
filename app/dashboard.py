"""Compose the existing camera, event, alert and web services for the dashboard."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from app.camera_test import ACTIVE_STATES, CameraTestService, serve_local
from app.dashboard_settings import DashboardSettings
from app.stage4 import Stage4Runtime
from config.alerts import AlertConfig, load_alert_config
from config.habits import HabitConfig, load_habit_config
from config.settings import load_settings
from config.tracking import TrackingConfig


class Dashboard:
    def __init__(self, runtime, habits: HabitConfig, *, camera_options=None, topic="", token="",
                 tracking_config: TrackingConfig | None = None) -> None:
        self.runtime = runtime
        self._lifecycle = Lock()
        if runtime.demo and camera_options is None:
            from app.dashboard_demo import DemoCamera, DemoOverlay, DemoTracker

            camera_options = {"camera_factory": DemoCamera, "tracker_factory": DemoTracker, "overlay_factory": DemoOverlay}
        camera_options = {"tracking_config": tracking_config, **(camera_options or {})}
        self.camera = CameraTestService(habit_config=habits, event_observer=runtime.observe, **camera_options)
        self.settings = DashboardSettings(runtime, self.camera, habits, topic=topic, token=token)

    def start(self) -> dict:
        with self._lifecycle:
            return self.camera.start()

    def stop(self) -> dict:
        with self._lifecycle:
            return self.camera.stop()

    def status(self) -> dict:
        result = self.camera.status()
        result["demo"] = self.runtime.demo
        result["device_present"] = not self.runtime.demo and Path(result["device"]).exists()
        return result

    def reset_demo(self) -> bool:
        if not self.runtime.demo:
            raise ValueError("데모 전용 기능입니다.")
        with self._lifecycle:
            state = self.camera.stop()["state"]
            if state in ACTIVE_STATES or state == "stopping" or not self.runtime.clear_demo_history():
                return False
            self.camera.reset_habits()
        return True


def create_dashboard(runtime, habits: HabitConfig, **options):
    from web.camera_test import create_camera_test_app

    dashboard = Dashboard(runtime, habits, **options)
    return create_camera_test_app(dashboard.camera, stage4=runtime, dashboard=dashboard)


def run_dashboard(path: str, *, demo: bool = False, tracking_config: TrackingConfig | None = None,
                  serve=None) -> None:
    serve = serve or serve_local
    if demo:
        from app.dashboard_demo import seed_history

        with TemporaryDirectory(prefix="habisense-dashboard-demo-") as temporary:
            with Stage4Runtime(Path(temporary) / "demo.sqlite3", AlertConfig(), demo=True) as runtime:
                seed_history(runtime)
                app = create_dashboard(runtime, HabitConfig(), tracking_config=tracking_config)
                serve(app, app.extensions["camera_test"])
        return
    habits = load_habit_config(path)
    settings = load_settings(path)
    alerts = load_alert_config(path)
    # Apply SQLite delivery preferences before the worker can claim any queued messages.
    with Stage4Runtime(settings.database_path, alerts, background=False) as runtime:
        app = create_dashboard(runtime, habits, tracking_config=tracking_config,
                               token=os.environ.get("HABISENSE_NTFY_TOKEN", ""))
        runtime.start_dispatcher()
        serve(app, app.extensions["camera_test"])
