"""Minimal Flask status application; no camera or detector imports."""

from flask import Flask, jsonify

from app.status import build_status
from config.settings import Settings, load_settings


def create_app(settings: Settings | None = None, *, stage4=None) -> Flask:
    settings = settings if settings is not None else load_settings()
    app = Flask(__name__)
    if stage4 is not None:
        from web.stage4 import create_stage4_api

        app.register_blueprint(create_stage4_api(stage4))

    @app.get("/")
    def index():
        return jsonify(build_status(settings, stage4=stage4 is not None))

    @app.get("/health")
    def health():
        # Liveness only; does not claim AI/camera/database readiness.
        return jsonify(status="ok", stage=4 if stage4 is not None else 3, camera_enabled=False)

    return app
