#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")"
if [[ ${1:-} == --desktop ]]; then
    shift
    umask 077
    mkdir -p -- logs
    launch_log=$PWD/logs/desktop-launch.log
    if bash ./start.sh "$@" > "$launch_log" 2>&1; then
        exit 0
    else
        launch_status=$?
    fi
    if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] && command -v zenity >/dev/null; then
        zenity --error --title=HabiSense --no-markup --text="$(< "$launch_log")" 2>> "$launch_log" || true
    fi
    exit "$launch_status"
fi

if [[ ! -r .venv/bin/activate || ! -x .venv/bin/python ]]; then
    printf '가상환경이 없습니다. 먼저 %s/install.sh를 실행하세요.\n' "$PWD" >&2
    exit 1
fi
source .venv/bin/activate
exec .venv/bin/python -m app.launcher start "$@"
