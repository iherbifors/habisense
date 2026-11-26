"""Dashboard pages and validated settings controls."""

from pathlib import Path
import re
import sqlite3

from flask import Blueprint, jsonify, redirect, render_template, request, url_for

from detection.base import HABIT_LABELS
from web.camera_test import HABIT_LABELS as BEHAVIOR_LABELS, LEG_JOINT_LABELS
from web.stage4 import _error


MENUS = (
    ("home", "홈", "home"), ("live", "모니터링", "live"),
    ("report", "리포트", "chart"), ("settings", "설정", "set"),
)

# One friend per habit: (asset prefix, name, short habit label, colour key)
FRIENDS = {
    "leg_shaking": ("leaf", "리프", "다리 떨기", "leg"),
    "nail_biting": ("tori", "토리", "손톱 물어뜯기", "nail"),
    "face_touching": ("pony", "포니", "얼굴 만지기", "face"),
}


def _payload() -> dict:
    value = request.get_json(silent=True)
    if not isinstance(value, dict) or not value:
        raise ValueError("JSON 객체로 설정을 입력하세요.")
    return value


def add_dashboard(app, dashboard) -> None:
    runtime = dashboard.runtime
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"], MAX_CONTENT_LENGTH=16 * 1024)
    app.extensions["dashboard"] = dashboard
    pages = Blueprint("dashboard", __name__)

    @pages.before_request
    def protect_control():
        if request.method in {"POST", "PATCH"} and request.headers.get("X-HabiSense") != "1":
            return _error("control_header_required", "X-HabiSense 제어 헤더가 필요합니다.", 403)

    @pages.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        return response

    @pages.errorhandler(ValueError)
    def invalid(error):
        return _error("invalid_request", str(error), 400)

    @pages.errorhandler(sqlite3.Error)
    def unavailable(_error_value):
        return _error("storage_unavailable", "습관 기록 DB에 접근할 수 없습니다.", 503)

    def render(view):
        return render_template(
            f"dashboard/{view}.html", view=view, menus=MENUS, demo=runtime.demo,
            behavior_labels=BEHAVIOR_LABELS, habit_labels=HABIT_LABELS, leg_joints=LEG_JOINT_LABELS,
            friends=FRIENDS, profile=dashboard.settings.profile(),
        )

    @pages.get("/")
    def home():
        return render("home")

    @pages.get("/live")
    def live():
        return render("live")

    @pages.get("/report")
    def report():
        return render("report")

    # Earlier menu addresses now live inside the report page.
    @pages.get("/statistics")
    def statistics():
        return redirect(url_for("dashboard.report"))

    @pages.get("/records")
    def records():
        return redirect(url_for("dashboard.report", _anchor="history"))

    @pages.get("/settings")
    def settings():
        return render("settings")

    @pages.route("/api/dashboard/settings", methods=["GET", "PATCH"])
    def preferences():
        values = dashboard.settings.update(_payload()) if request.method == "PATCH" else dashboard.settings.current()
        values["available_devices"] = [] if runtime.demo else sorted(
            str(path) for path in Path("/dev").glob("video*") if re.fullmatch(r"video[0-9]{1,3}", path.name)
        )
        return jsonify(data=values)

    @pages.post("/api/dashboard/settings/reset")
    def restore():
        return jsonify(data=dashboard.settings.restore_detection())

    @pages.route("/api/dashboard/overlay", methods=["GET", "PATCH"])
    def overlay():
        return jsonify(data=dashboard.settings.overlay(_payload() if request.method == "PATCH" else None))

    @pages.post("/api/dashboard/demo/reset")
    def reset_demo():
        if not runtime.demo:
            return _error("demo_only", "데모에서만 사용할 수 있습니다.", 403)
        confirmation = _payload()
        if set(confirmation) != {"confirm"} or confirmation["confirm"] is not True:
            raise ValueError("데모 초기화를 확인하세요.")
        if not dashboard.reset_demo():
            return _error("busy", "카메라 또는 알림 작업 종료 후 다시 시도하세요.", 409)
        return jsonify(data={"reset": True})

    app.register_blueprint(pages)
