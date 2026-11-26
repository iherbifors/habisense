"""Opt-in camera test routes, separate from the existing status application."""

from flask import Flask, Response, jsonify, render_template, request

from app.camera_test import ACTIVE_STATES, CameraTestService
from config.habits import HABIT_KEYS
from detection.landmarks import LEG_JOINTS, MIN_LANDMARK_SCORE


LEG_JOINT_LABELS = {
    "hip": "엉덩이", "knee": "무릎", "ankle": "발목", "heel": "뒤꿈치", "foot_index": "발끝",
}
HABIT_LABELS = dict(zip(HABIT_KEYS, (
    "왼쪽 다리 떨기", "오른쪽 다리 떨기", "손톱 물어뜯기 의심 행동", "얼굴 만지기",
)))


def create_camera_test_app(service: CameraTestService | None = None, *, stage4=None, dashboard=None) -> Flask:
    app = Flask(__name__)
    service = service if service is not None else CameraTestService()
    app.extensions["camera_test"] = service
    habit_mode = service.habit_enabled is True
    if stage4 is not None:
        from web.stage4 import create_stage4_api

        app.register_blueprint(create_stage4_api(stage4))
    if dashboard is not None:
        from web.dashboard import add_dashboard

        add_dashboard(app, dashboard)

    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.before_request
    def check_control_request():
        if (request.method == "POST" and request.url_rule is not None
                and request.blueprint not in {"stage4", "dashboard"}):
            # A custom header blocks ordinary cross-origin form submissions.
            if request.headers.get("X-Camera-Test") != "1":
                return jsonify(error="카메라 테스트 화면에서 조작하세요."), 403

    if dashboard is None:
        @app.get("/")
        def index():
            return render_template(
                "habit_test.html" if habit_mode else "camera_test.html",
                leg_joints={name: LEG_JOINT_LABELS[name] for name in LEG_JOINTS},
                min_landmark_score=MIN_LANDMARK_SCORE, habit_labels=HABIT_LABELS,
                show_notifications=stage4 is not None,
            )

    @app.get("/health")
    def health():
        if dashboard is not None:
            return jsonify(status="ok", stage=5, demo=stage4.demo,
                           camera_enabled=not stage4.demo and service.status()["state"] in ACTIVE_STATES)
        return jsonify(status="ok", stage=4 if stage4 is not None else 3 if habit_mode else 2,
                       camera_enabled=service.status()["state"] in ACTIVE_STATES)

    @app.get("/api/camera/status")
    def status():
        return jsonify(dashboard.status() if dashboard is not None else service.status())

    @app.post("/api/camera/start")
    def start():
        try:
            status = dashboard.start() if dashboard is not None else service.start()
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 503
        return jsonify(status), 202 if status["state"] == "starting" else 200

    @app.post("/api/camera/stop")
    def stop():
        status = dashboard.stop() if dashboard is not None else service.stop()
        return jsonify(status), 202 if status["state"] == "stopping" else 200

    @app.get("/video_feed")
    def video_feed():
        if service.status()["state"] not in ACTIVE_STATES:
            return jsonify(error="먼저 카메라를 시작하세요."), 409
        return Response(service.stream(), mimetype="multipart/x-mixed-replace; boundary=frame",
                        headers={"X-Accel-Buffering": "no"})

    if habit_mode:
        @app.post("/api/habits/settings")
        def habit_settings():
            try:
                return jsonify(service.configure_habits(request.get_json(silent=True)))
            except ValueError as exc:
                return jsonify(error=str(exc)), 400

        @app.post("/api/habits/reset")
        def habit_reset():
            return jsonify(service.reset_habits())

    return app
