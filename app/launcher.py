"""Manage one background dashboard per installation on Linux."""

import argparse
from contextlib import contextmanager
import fcntl
from functools import partial
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

from config.settings import DEFAULT_CONFIG, PROJECT_ROOT


LOCAL_HOST = "127.0.0.1"
PORT = 5000
RUN_DIR = PROJECT_ROOT / ".run"
STATE = RUN_DIR / "server.json"
LOG = PROJECT_ROOT / "logs" / "habisense.log"


@contextmanager
def launcher_lock():
    RUN_DIR.mkdir(exist_ok=True)
    with (RUN_DIR / "launcher.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def process_identity(pid: int) -> list[str]:
    # The process name in stat is parenthesized and can include spaces or ')'.
    stat = Path(f"/proc/{pid}/stat").read_text()
    started = stat.rsplit(")", 1)[1].split()[19]
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return [boot, started]


@contextmanager
def running_server():
    pidfd = None
    try:
        state = json.loads(STATE.read_text())
        pidfd = os.pidfd_open(state["pid"])
        if (select.select([pidfd], [], [], 0)[0]
                or process_identity(state["pid"]) != state["identity"]):
            raise ProcessLookupError
    except (FileNotFoundError, ProcessLookupError):
        STATE.unlink(missing_ok=True)
        state = None
    try:
        yield (state, pidfd) if state is not None else (None, None)
    finally:
        if pidfd is not None:
            os.close(pidfd)


def start(args) -> None:
    from detection.model_assets import model_paths
    from config.tracking import TrackingConfig

    host = args.lan or LOCAL_HOST
    url = f"http://{host}:{PORT}"
    with launcher_lock():
        with running_server() as (current, _):
            if current is not None:
                raise RuntimeError(f"이미 실행 중입니다 ({current['url']}). 모드를 바꾸려면 stop.sh를 실행하세요.")
        model_paths(PROJECT_ROOT / "models", TrackingConfig().model_tasks)
        LOG.parent.mkdir(exist_ok=True)
        command = [sys.executable, "-m", "app.launcher", "_serve", host, str(args.config)]
        if args.demo:
            command.append("--demo")
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "rb") as ready:
            try:
                with LOG.open("w") as output:
                    child = subprocess.Popen(
                        [*command, str(write_fd)], stdin=subprocess.DEVNULL,
                        stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                        pass_fds=(write_fd,),
                    )
            finally:
                os.close(write_fd)
            try:
                state = {"pid": child.pid, "identity": process_identity(child.pid), "url": url}
                pending = STATE.with_suffix(".tmp")
                pending.write_text(json.dumps(state))
                pending.replace(STATE)
                if not select.select([ready], [], [], 20)[0] or ready.read(1) != b"1":
                    raise RuntimeError(f"서버 시작에 실패했습니다. 로그를 확인하세요 ({LOG}).")
            except BaseException:
                child.terminate()
                try:
                    child.wait(timeout=20)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError(f"서버 종료 대기 시간이 초과되었습니다 ({LOG}).") from exc
                STATE.unlink(missing_ok=True)
                raise
    print(f"HabiSense 실행 중 · {url}\n서버 로그 · {LOG}")
    if not args.no_browser and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        try:
            subprocess.Popen(["xdg-open", url], stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            print(f"브라우저를 자동으로 열 수 없습니다. {url}에 접속하세요.", file=sys.stderr)


def stop() -> None:
    with launcher_lock(), running_server() as (state, pidfd):
        if state is None:
            print("실행 중인 HabiSense 서버가 없습니다.")
            return
        try:
            signal.pidfd_send_signal(pidfd, signal.SIGTERM)
        except ProcessLookupError:
            pass
        if not select.select([pidfd], [], [], 20)[0]:
            raise RuntimeError(f"서버가 아직 종료 중입니다. 로그를 확인하세요 ({LOG}).")
        STATE.unlink(missing_ok=True)
        print("HabiSense 서버를 종료했습니다.")


def lan_address(value: str) -> str:
    address = IPv4Address(value)
    if not address.is_private or address.is_loopback or address.is_unspecified or address.is_reserved:
        raise argparse.ArgumentTypeError("Pi의 사설 LAN IPv4 주소를 입력하세요.")
    return str(address)


def serve(args) -> None:
    from app.camera_test import serve_local
    from app.dashboard import run_dashboard

    with os.fdopen(args.ready_fd, "wb", buffering=0) as ready:
        run_dashboard(
            args.config, demo=args.demo,
            serve=partial(serve_local, host=args.host, port=PORT, ready=lambda: ready.write(b"1")),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="HabiSense 서버 실행 및 종료")
    commands = parser.add_subparsers(dest="command", required=True, metavar="{start,stop}")
    begin = commands.add_parser("start", help="대시보드 실행")
    begin.add_argument("--demo", action="store_true", help="합성 입력, 임시 DB, 모의 알림 사용")
    begin.add_argument("--lan", type=lan_address, metavar="PI_IPV4", help="지정한 Pi의 사설 IPv4에서 접속 허용")
    begin.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 생략")
    begin.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="TOML 설정 파일")
    commands.add_parser("stop", help="대시보드 정상 종료")
    child = commands.add_parser("_serve")
    child.add_argument("host")
    child.add_argument("config")
    child.add_argument("ready_fd", type=int)
    child.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "start":
            start(args)
        elif args.command == "stop":
            stop()
        else:
            serve(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"HabiSense 실행 오류: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
