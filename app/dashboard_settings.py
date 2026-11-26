"""Local dashboard preferences; credentials are never serialized to clients."""

from copy import deepcopy
from dataclasses import asdict, replace
import json
import re
from threading import Lock
from urllib.parse import urlsplit

from config.capture import CAPTURE_SIZES, CaptureConfig
from config.habits import FaceConfig, HABIT_KEYS, HabitConfig, LegConfig, sensitivity_value
from database.storage import connect, utc_text
from detection.overlay import OverlayLayers


GOAL_HABITS = ("leg_shaking", "nail_biting", "face_touching")
AVATARS = ("female", "male")
DEFAULT_PROFILE = {
    "nickname": "지킴이", "avatar": "female",
    "goals": {"leg_shaking": 5, "nail_biting": 3, "face_touching": 5}, "main_goal": "leg_shaking",
}


def _profile(values: dict) -> dict:
    nickname = values["nickname"]
    if not isinstance(nickname, str) or not 1 <= len(nickname.strip()) <= 12 or not nickname.isprintable():
        raise ValueError("닉네임은 1~12자로 입력하세요.")
    if values["avatar"] not in AVATARS:
        raise ValueError("프로필 캐릭터를 다시 선택하세요.")
    for habit, limit in values["goals"].items():
        if type(limit) is not int or not 0 <= limit <= 99:
            raise ValueError("하루 목표는 0~99회 사이 정수로 입력하세요.")
    if values["main_goal"] not in GOAL_HABITS:
        raise ValueError("홈 화면 대표 목표를 다시 선택하세요.")
    return {**values, "nickname": nickname.strip()}


def _merge(current: dict, patch: object, label: str) -> dict:
    if not isinstance(patch, dict) or not patch or patch.keys() - current.keys():
        raise ValueError(f"{label}의 설정 항목을 확인하세요.")
    updated = current.copy()
    for key, value in patch.items():
        updated[key] = _merge(current[key], value, key) if isinstance(current[key], dict) else value
    return updated


def _origin(url: str) -> tuple:
    parsed = urlsplit(url)
    return parsed.hostname, parsed.port or 443


def _habit_values(config: HabitConfig) -> dict:
    return {**{name: getattr(config, name) for name in HabitConfig.RANGES},
            "enabled": {key: key in config.enabled for key in HABIT_KEYS},
            "sensitivities": dict.fromkeys(HABIT_KEYS, config.sensitivity),
            "leg": asdict(config.leg), "face": asdict(config.face)}


def _detection(data: dict) -> tuple[HabitConfig, dict]:
    if any(type(value) is not bool for value in data["enabled"].values()):
        raise ValueError("습관별 활성화는 true 또는 false로 지정하세요.")
    config = HabitConfig(
        **{name: data[name] for name in HabitConfig.RANGES},
        enabled=tuple(key for key in HABIT_KEYS if data["enabled"][key]),
        leg=LegConfig(**data["leg"]), face=FaceConfig(**data["face"]),
    )
    return config, {key: sensitivity_value(value) for key, value in data["sensitivities"].items()}


class DashboardSettings:
    def __init__(self, runtime, camera, habits: HabitConfig, *, topic: str = "", token: str = "") -> None:
        self.runtime = runtime
        self.camera = camera
        self._base_delivery = runtime.config
        self._topic = topic or runtime.config.topic
        self._token = token or runtime.config.token
        self._guard = Lock()
        self._layers = OverlayLayers()
        self.defaults = {
            "camera": asdict(CaptureConfig()), "habits": _habit_values(habits),
            "delivery": {"mode": runtime.config.mode, "ntfy_server": runtime.config.ntfy_server, "topic": ""},
            "profile": deepcopy(DEFAULT_PROFILE),
        }
        with connect(runtime.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS dashboard_settings (
                       id INTEGER PRIMARY KEY CHECK (id = 1), settings_json TEXT NOT NULL)""")
            row = db.execute("SELECT settings_json FROM dashboard_settings WHERE id = 1").fetchone()
        self.values = _merge(self.defaults, json.loads(row[0]), "대시보드") if row else deepcopy(self.defaults)
        capture, config, sensitivities, delivery = self._validate(self.values)
        runtime.change_delivery(delivery, lambda _changed: None)
        camera.stage_settings(capture, config, sensitivities)

    def _validate(self, values: dict):
        values["profile"] = _profile(values["profile"])
        capture = CaptureConfig(**values["camera"])
        habits, sensitivities = _detection(values["habits"])
        delivery = values["delivery"]
        mode, server, topic = (delivery[name] for name in ("mode", "ntfy_server", "topic"))
        if not isinstance(topic, str) or (topic and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic)):
            raise ValueError("ntfy 토픽은 영문, 숫자, 밑줄, 하이픈 1~64자로 입력하세요.")
        if self.runtime.demo and mode != "dry_run":
            raise ValueError("데모 알림은 Dry Run만 사용할 수 있습니다.")
        config = replace(self._base_delivery, mode=mode, ntfy_server=server,
                         topic=topic or self._topic, token=self._token if mode == "ntfy" else "")
        if config.mode == "ntfy" and config.token and _origin(config.ntfy_server) != _origin(self._base_delivery.ntfy_server):
            raise ValueError("토큰을 사용하는 서버는 config/local.toml에서 지정하고 프로그램을 다시 실행하세요.")
        return capture, habits, sensitivities, config

    def _public(self) -> dict:
        result = deepcopy(self.values)
        delivery = result["delivery"]
        delivery["topic_configured"] = bool(delivery.pop("topic") or self._topic)
        result["capture_sizes"] = CAPTURE_SIZES
        result["ranges"] = {"habits": HabitConfig.RANGES, "leg": LegConfig.RANGES, "face": FaceConfig.RANGES}
        return result

    def current(self) -> dict:
        with self._guard:
            return self._public()

    def update(self, changes: object) -> dict:
        with self._guard:
            updated = _merge(self.values, changes, "대시보드")
            capture, habits, sensitivities, delivery = self._validate(updated)

            def save(delivery_changed: bool) -> None:
                with connect(self.runtime.path) as db:
                    db.execute("""INSERT INTO dashboard_settings VALUES (1, ?)
                                  ON CONFLICT(id) DO UPDATE SET settings_json = excluded.settings_json""",
                               (json.dumps(updated),))
                    if delivery_changed:
                        db.execute("""UPDATE notifications SET status = 'cancelled', reason = 'delivery_changed',
                                      updated_at = ? WHERE status = 'pending'""", (utc_text(self.runtime.clock()),))

            self.runtime.change_delivery(delivery, save)
            self.values = updated
            if set(changes) & {"camera", "habits"}:
                self.camera.stage_settings(capture, habits, sensitivities)
            return self._public()

    def restore_detection(self) -> dict:
        return self.update({"habits": self.defaults["habits"]})

    def overlay(self, changes: dict | None = None) -> dict:
        with self._guard:
            if changes is not None:
                values = _merge(asdict(self._layers), changes, "영상 오버레이")
                if any(type(value) is not bool for value in values.values()):
                    raise ValueError("영상 레이어는 true 또는 false로 지정하세요.")
                self._layers = OverlayLayers(**values)
                self.camera.configure_overlay(self._layers)
            return asdict(self._layers)

    def profile(self) -> dict:
        with self._guard:
            return deepcopy(self.values["profile"])
