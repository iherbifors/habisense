"""Alert policy and startup-only ntfy connection settings."""

from dataclasses import asdict, dataclass, field, fields
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

from config.settings import DEFAULT_CONFIG
from detection.base import HabitType


ALERT_HABITS = (HabitType.LEG_SHAKING, HabitType.NAIL_BITING, HabitType.FACE_TOUCHING)


def _number(value: object, low: float, high: float, name: str) -> None:
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{name} 값은 {low}~{high} 사이 숫자여야 합니다.")


def _boolean(value: object, name: str) -> None:
    if type(value) is not bool:
        raise ValueError(f"{name} 값은 true 또는 false여야 합니다.")


@dataclass(frozen=True)
class HabitAlert:
    enabled: bool
    threshold_seconds: float

    def __post_init__(self) -> None:
        _boolean(self.enabled, "행동별 enabled")
        _number(self.threshold_seconds, 0.5, 600, "threshold_seconds")


@dataclass(frozen=True)
class AlertPolicy:
    enabled: bool = True
    cooldown_seconds: float = 30.0
    leg_shaking: HabitAlert = HabitAlert(True, 5.0)
    nail_biting: HabitAlert = HabitAlert(True, 2.0)
    face_touching: HabitAlert = HabitAlert(True, 3.0)

    def __post_init__(self) -> None:
        _boolean(self.enabled, "enabled")
        _number(self.cooldown_seconds, 0, 3600, "cooldown_seconds")

    def rule(self, habit: str) -> HabitAlert:
        return getattr(self, habit)

    def revised(self, changes: object) -> "AlertPolicy":
        if not isinstance(changes, dict) or not changes or changes.keys() - {f.name for f in fields(self)}:
            raise ValueError("지원하는 경고 정책 값을 지정하세요.")
        values = asdict(self)
        for name, value in changes.items():
            if name in ALERT_HABITS:
                if not isinstance(value, dict) or not value or value.keys() - {"enabled", "threshold_seconds"}:
                    raise ValueError("행동별 enabled 또는 threshold_seconds를 지정하세요.")
                values[name].update(value)
            else:
                values[name] = value
        for name in ALERT_HABITS:
            values[name] = HabitAlert(**values[name])
        return AlertPolicy(**values)


@dataclass(frozen=True)
class AlertConfig:
    policy: AlertPolicy = AlertPolicy()
    mode: str = "dry_run"
    ntfy_server: str = "https://ntfy.sh"
    timeout_seconds: float = 3.0
    max_attempts: int = 3
    topic: str = field(default="", repr=False)
    token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if self.mode not in ("dry_run", "ntfy"):
            raise ValueError("알림 mode 값은 dry_run 또는 ntfy여야 합니다.")
        if not isinstance(self.ntfy_server, str) or re.search(r"\s", self.ntfy_server):
            raise ValueError("ntfy_server에 HTTPS 서버 주소를 입력하세요.")
        target = urlsplit(self.ntfy_server)
        if (target.scheme != "https" or not target.hostname or target.username is not None
                or target.path not in ("", "/") or target.query or target.fragment
                or target.port == 0):
            raise ValueError("ntfy_server에 HTTPS 서버 주소를 입력하세요.")
        _number(self.timeout_seconds, 0.5, 10, "timeout_seconds")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 3:
            raise ValueError("max_attempts 값은 1~3 사이 정수여야 합니다.")
        if self.mode == "ntfy":
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.topic):
                raise ValueError("ntfy_topic 또는 HABISENSE_NTFY_TOPIC에 유효한 토픽을 설정하세요.")
            if self.token and not re.fullmatch(r"[!-~]+", self.token):
                raise ValueError("HABISENSE_NTFY_TOKEN 값에 공백이나 제어 문자를 사용할 수 없습니다.")


def load_alert_config(path: str | Path = DEFAULT_CONFIG) -> AlertConfig:
    with Path(path).expanduser().open("rb") as stream:
        values = tomllib.load(stream).get("notifications", {})
    options = {"mode", "ntfy_server", "timeout_seconds", "max_attempts"}
    policy_keys = {f.name for f in fields(AlertPolicy)}
    if not isinstance(values, dict) or values.keys() - options - policy_keys - {"ntfy_topic"}:
        raise ValueError("[notifications]에 지원하는 알림 설정을 입력하세요.")
    changes = {name: values[name] for name in policy_keys if name in values}
    policy = AlertPolicy().revised(changes) if changes else AlertPolicy()
    settings = {name: values[name] for name in options if name in values}
    topic = os.environ.get("HABISENSE_NTFY_TOPIC", values.get("ntfy_topic", ""))
    if not isinstance(topic, str):
        raise ValueError("ntfy_topic에는 문자열을 입력하세요.")
    settings["topic"] = topic
    if settings.get("mode") == "ntfy":
        settings["token"] = os.environ.get("HABISENSE_NTFY_TOKEN", "")
    return AlertConfig(policy=policy, **settings)
