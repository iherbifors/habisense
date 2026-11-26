"""Create launchers that point to this installation of HabiSense."""

from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile

from config.settings import PROJECT_ROOT


def create_shortcuts(desktop: Path | None = None) -> None:
    launcher = str(PROJECT_ROOT / "start.sh")
    # Desktop Entry escaping runs before Exec quoting and field code expansion.
    quoted = "".join("\\" + char if char in ('"', "$", chr(96), "\\") else char for char in launcher)
    quoted = quoted.replace("\\", "\\\\").replace("%", "%%")
    template = (PROJECT_ROOT / "config" / "HabiSense.desktop.in").read_text(encoding="utf-8")
    contents = "".join(
        f'Exec=bash "{quoted}" --desktop\n' if line.startswith("Exec=") else line
        for line in template.splitlines(keepends=True)
    )
    targets = [PROJECT_ROOT]
    if desktop is not None and desktop.resolve() != PROJECT_ROOT:
        targets.append(desktop)

    for directory in targets:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "HabiSense.desktop"
        mode = stat.S_IMODE(target.stat().st_mode) | 0o111 if target.exists() else 0o755
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as shortcut:
            temporary = Path(shortcut.name)
            try:
                shortcut.write(contents)
                shortcut.close()
                temporary.chmod(mode)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        print(f"HabiSense 실행 아이콘 · {target}", flush=True)


if __name__ == "__main__":
    desktop = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else None
    try:
        create_shortcuts(desktop)
    except OSError as exc:
        sys.exit(f"HabiSense 실행 아이콘 생성 실패: {exc}")
