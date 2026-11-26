"""Status, camera modes and the stage 4 operating entry points."""

import argparse
import json
import logging
import sqlite3

from app.status import build_status
from config.settings import DEFAULT_CONFIG, load_settings
from config.tracking import FACE_BACKENDS, TrackingConfig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HabiSense — AI 습관 탐지 및 모니터링")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="TOML 설정 파일")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--init-db", action="store_true", help="SQLite 초기화 또는 기존 기록 마이그레이션")
    commands.add_argument("--web", action="store_true", help="카메라 없이 상태 및 기록 API 실행")
    commands.add_argument("--camera-test", action="store_true",
                          help="USB 카메라·관절 추적 웹 테스트 (127.0.0.1:5000)")
    commands.add_argument("--habit-test", action="store_true",
                          help="실시간 습관 감지 웹 테스트 (127.0.0.1:5000)")
    commands.add_argument("--monitor", action="store_true",
                          help="습관 감지, 영구 기록 및 경고 (127.0.0.1:5000)")
    commands.add_argument("--stage4-demo", action="store_true",
                          help="임시 DB와 Dry Run 알림으로 카메라 없이 4단계 검증")
    commands.add_argument("--dashboard", action="store_true",
                          help="통합 대시보드 실행 (127.0.0.1:5000)")
    parser.add_argument("--demo", action="store_true", help="--dashboard에서 합성 데이터 및 격리된 DB 사용")
    parser.add_argument("--face-backend", choices=FACE_BACKENDS,
                        help="카메라 모드의 얼굴 모델 선택 (기본 yunet)")
    args = parser.parse_args(argv)
    if args.demo and not args.dashboard:
        parser.error("--demo는 --dashboard와 함께 지정하세요.")
    if args.face_backend and not (args.dashboard or args.camera_test or args.habit_test or args.monitor):
        parser.error("--face-backend는 카메라 기능이 있는 모드에서 지정하세요.")
    tracking_options = ({"tracking_config": TrackingConfig(face_backend=args.face_backend)}
                        if args.face_backend else {})

    try:
        if args.dashboard:
            from app.dashboard import run_dashboard

            run_dashboard(args.config, demo=args.demo, **tracking_options)
            return 0
        if args.stage4_demo:
            from app.stage4_demo import stage4_demo

            print(json.dumps(stage4_demo(), ensure_ascii=False, indent=2))
            return 0
        settings = load_settings(args.config)
        logging.basicConfig(
            level=settings.log_level,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        if args.init_db:
            from database.storage import initialize_database

            initialize_database(settings.database_path)
            logging.info("SQLite 초기화 완료: %s", settings.database_path)
        elif args.camera_test:
            from app.camera_test import run_camera_test

            run_camera_test(**tracking_options)
        elif args.habit_test:
            from app.camera_test import run_camera_test
            from config.habits import load_habit_config

            run_camera_test(habit_config=load_habit_config(args.config), **tracking_options)
        elif args.web or args.monitor:
            from app.stage4 import Stage4Runtime
            from config.alerts import load_alert_config

            habit_config = None
            if args.monitor:
                from config.habits import load_habit_config

                habit_config = load_habit_config(args.config)
            with Stage4Runtime(settings.database_path, load_alert_config(args.config)) as runtime:
                if args.monitor:
                    from app.camera_test import run_camera_test

                    run_camera_test(habit_config=habit_config, stage4=runtime, **tracking_options)
                else:
                    from web import create_app

                    create_app(settings, stage4=runtime).run(
                        host="127.0.0.1", port=5000, debug=False, use_reloader=False,
                    )
        else:
            print(json.dumps(build_status(settings, dashboard=True), ensure_ascii=False, indent=2))
    except ModuleNotFoundError as exc:
        logging.error(
            "의존성 %s 로드 실패. .venv/bin/python -m pip install -r requirements.txt",
            exc.name,
        )
        return 1
    except (OSError, ValueError, sqlite3.Error) as exc:
        logging.error("실행 실패: %s", exc)
        return 1
    return 0
