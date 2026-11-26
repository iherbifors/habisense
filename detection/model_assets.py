"""Explicit model provisioning/checks using only the Python standard library."""

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import tempfile
import urllib.request

from config.settings import PROJECT_ROOT
from config.tracking import TrackingConfig


MANIFEST_PATH = PROJECT_ROOT / "models" / "manifest.json"


def read_manifest() -> dict[str, dict]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def verify_model(path: Path, asset: dict) -> None:
    if not path.is_file():
        raise FileNotFoundError(
            f"모델이 없습니다: {path}. 네트워크 가능한 터미널에서 "
            ".venv/bin/python -m detection.model_assets --download 실행이 필요합니다."
        )
    if path.stat().st_size != asset["size_bytes"]:
        raise ValueError(f"모델 크기 불일치: {path}")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != asset["sha256"]:
        raise ValueError(f"모델 SHA-256 불일치: {path}")


def model_paths(model_dir: Path, tasks: tuple[str, ...]) -> dict[str, Path]:
    manifest = read_manifest()
    paths = {}
    for name in tasks:
        asset = manifest[name]
        path = model_dir / asset["filename"]
        try:
            verify_model(path, asset)
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"모델이 없습니다: {path}. "
                                    "공식 모델 준비 명령: .venv/bin/python -m detection.model_assets "
                                    f"--download --tasks {name} --model-dir {shlex.quote(str(model_dir))}") from exc
        paths[name] = path
    return paths


def download_model(model_dir: Path, asset: dict) -> Path:
    """Skip verified files, refuse to overwrite mismatches, publish atomically."""
    path = model_dir / asset["filename"]
    if path.exists():
        verify_model(path, asset)
        return path
    model_dir.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=model_dir, suffix=".part", delete=False) as stream:
            temporary = Path(stream.name)
            with urllib.request.urlopen(asset["url"], timeout=20) as response:
                total = 0
                while chunk := response.read(64 * 1024):
                    total += len(chunk)
                    if total > asset["size_bytes"]:
                        raise ValueError(f"공식 모델의 예상 크기를 초과했습니다: {path.name}")
                    stream.write(chunk)
        verify_model(temporary, asset)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="공식 모델 파일 검사 / 명시적 다운로드 (카메라 사용 없음)")
    parser.add_argument("--download", action="store_true", help="없는 모델만 다운로드")
    parser.add_argument("--model-dir", type=Path, default=PROJECT_ROOT / "models")
    parser.add_argument("--tasks", nargs="+", choices=("pose", "hand", "face", "yunet"),
                        default=TrackingConfig().model_tasks)
    args = parser.parse_args(argv)
    directory = args.model_dir.expanduser()
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    manifest = read_manifest()
    try:
        for name in args.tasks:
            asset = manifest[name]
            path = directory / asset["filename"]
            if args.download:
                download_model(directory, asset)
            else:
                verify_model(path, asset)
            print(f"OK {name}: {path} (SHA-256 확인)")
    except (OSError, ValueError) as exc:
        print(f"모델 준비 실패: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
