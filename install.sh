#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")"
skip_apt=false
desktop=true
desktop_only=false
for option in "$@"; do
    case "$option" in
        --skip-apt) skip_apt=true ;;
        --no-desktop) desktop=false ;;
        --desktop-only) desktop_only=true ;;
        -h|--help)
            printf '사용법: %s [--skip-apt | --desktop-only] [--no-desktop]\n' "$0"
            exit 0 ;;
        *) printf '알 수 없는 옵션: %s\n' "$option" >&2; exit 2 ;;
    esac
done

if [[ $(uname -m) != aarch64 || $(getconf LONG_BIT) != 64 ]]; then
    printf 'Raspberry Pi OS 64비트(ARM64)가 필요합니다.\n' >&2
    exit 1
fi
if (( EUID == 0 )); then
    printf './install.sh는 일반 사용자로 실행하세요. apt가 필요한 경우에만 sudo를 사용합니다.\n' >&2
    exit 1
fi
trap 'printf "설치에 실패했습니다. 위의 오류 메시지를 확인하세요.\n" >&2' ERR

create_shortcuts() {
    local desktop_dir=
    if "$desktop"; then
        if command -v xdg-user-dir >/dev/null; then
            desktop_dir=$(xdg-user-dir DESKTOP)
        fi
        if [[ "$desktop_dir" != /* || "$desktop_dir" == "$HOME" ]]; then
            desktop_dir=$HOME/Desktop
        fi
    fi
    python3 -m app.desktop_shortcuts "$desktop_dir"
}

if "$desktop_only"; then
    create_shortcuts
    exit 0
fi

if ! "$skip_apt"; then
    packages=(python3 python3-venv libgl1 libglib2.0-0t64 libportaudio2 xdg-utils)
    missing=()
    for package in "${packages[@]}"; do
        if [[ $(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) != installed ]]; then
            missing+=("$package")
        fi
    done
    if (( ${#missing[@]} )); then
        sudo apt-get update
        sudo apt-get install -y "${missing[@]}"
    fi
fi

python3 - <<'PY'
import sys

if sys.version_info[:2] != (3, 13):
    sys.exit("Raspberry Pi OS 64비트(Trixie)의 Python 3.13이 필요합니다.")
PY
python3 -m detection.model_assets --tasks pose hand yunet face

if [[ ! -r .venv/bin/activate || ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
python -m pip --disable-pip-version-check install -r requirements.txt -r requirements.lock.txt
python -m pip --disable-pip-version-check check
python - <<'PY'
import cv2
import flask
import mediapipe
import numpy
PY

create_shortcuts
printf '설치 완료. 카메라와 실제 알림 없이 확인하려면 %s/start.sh --demo를 실행하세요.\n' "$PWD"
