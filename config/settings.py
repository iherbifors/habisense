"""Load settings without opening devices, connecting to SQLite or importing AI."""

from dataclasses import dataclass
from pathlib import Path
import tomllib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "default.toml"


@dataclass(frozen=True)
class Settings:
    timezone: str
    log_level: str
    database_path: Path
    web_host: str
    web_port: int


def load_settings(path: str | Path = DEFAULT_CONFIG) -> Settings:
    with Path(path).expanduser().open("rb") as stream:
        values = tomllib.load(stream)

    def section(name: str) -> dict:
        value = values.get(name, {})
        if not isinstance(value, dict):
            raise ValueError(f"[{name}]은 TOML 테이블이어야 합니다.")
        return value

    def string(table: dict, key: str, default: str) -> str:
        value = table.get(key, default)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key}는 비어 있지 않은 문자열이어야 합니다.")
        return value

    app = section("app")
    camera = section("camera")
    database = section("database")
    web = section("web")
    if camera.get("enabled", False) is not False:
        raise ValueError("현재 단계에서는 camera.enabled = false만 허용합니다.")
    if camera.get("backend", "disabled") != "disabled":
        raise ValueError("현재 단계에서는 camera.backend = 'disabled'만 허용합니다.")

    timezone = string(app, "timezone", "Asia/Seoul")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"지원하지 않는 시간대: {timezone}") from exc

    log_level = string(app, "log_level", "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ValueError("지원하지 않는 log_level입니다.")

    database_path = Path(string(database, "path", "data/habits.sqlite3")).expanduser()
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    port = web.get("port", 5000)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("web.port는 1~65535 사이 정수여야 합니다.")

    return Settings(
        timezone=timezone,
        log_level=log_level,
        database_path=database_path,
        web_host=string(web, "host", "127.0.0.1"),
        web_port=port,
    )
