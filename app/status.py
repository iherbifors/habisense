"""Configuration status only; this does not probe hardware or run inference."""

from config.settings import Settings


def build_status(settings: Settings, *, stage4: bool = False, dashboard: bool = False) -> dict[str, object]:
    stage = 5 if dashboard else 4 if stage4 else 3
    detection = {3: "habit_test", 4: "monitor", 5: "dashboard"}[stage]
    return {
        "project": "ai-habit-monitor",
        "stage": stage,
        "camera": {"enabled": False, "backend": "disabled"},
        "detection": detection,
        "tracking": {"implemented": True, "initialized": False, "mode": "VIDEO"},
        "statistics": "sqlite" if stage >= 4 else "session_only",
        "alerts": "configurable" if stage >= 4 else "not_implemented",
        "timezone": settings.timezone,
        "database_path": str(settings.database_path),
        "message": f"상태 조회입니다. --{detection.replace('_', '-')}에서 카메라를 시작하면 실시간으로 감지합니다.",
    }
