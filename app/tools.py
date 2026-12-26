"""Findet ffmpeg und Deno (erst im PATH, dann in den WinGet-Ordnern) und startet yt-dlp als Python-Paket.

Die yt-dlp.exe wird nicht benutzt: Sie enthält unsignierte DLLs, die die App-Steuerung von Windows 11 blockiert.
"""

import os
import subprocess
import sys
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path

from .errors import AppError

# -I: Module nur aus der .venv laden, nie aus dem Arbeitsordner.
YTDLP = [sys.executable, "-I", "-m", "yt_dlp"]


@dataclass(frozen=True)
class Tools:
    ytdlp: list[str]
    ffmpeg_dir: Path
    deno_dir: Path | None
    ffmpeg_command: list[str] = field(default_factory=list)  # nur für Tests

    @property
    def ffmpeg(self) -> list[str]:
        return self.ffmpeg_command or [str(self.ffmpeg_dir / "ffmpeg.exe")]


def _winget_packages() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"


def _find(name: str, search_path: str, winget_dir: Path, sibling: str | None = None) -> Path | None:
    def usable(path: Path) -> bool:
        return path.is_file() and (sibling is None or path.with_name(sibling).is_file())

    # Relative Einträge überspringen: sonst könnte eine Datei im aktuellen Ordner untergeschoben werden.
    for entry in search_path.split(os.pathsep):
        folder = Path(entry.strip('"'))
        if folder.is_absolute() and usable(folder / name):
            return folder / name

    hits = [p for pattern in (f"*/{name}", f"*/*/{name}", f"*/*/bin/{name}")
            for p in winget_dir.glob(pattern) if usable(p)]
    return max(hits, key=lambda p: p.stat().st_mtime, default=None)


def find_tools(search_path: str | None = None, winget_dir: Path | None = None) -> Tools:
    if search_path is None:
        search_path = os.environ.get("PATH", "")
    winget_dir = winget_dir or _winget_packages()
    if find_spec("yt_dlp") is None:
        raise AppError("ytdlp_missing")
    ffmpeg = _find("ffmpeg.exe", search_path, winget_dir, sibling="ffprobe.exe")
    if ffmpeg is None:
        raise AppError("ffmpeg_missing")
    deno = _find("deno.exe", search_path, winget_dir)
    return Tools(list(YTDLP), ffmpeg.parent, deno.parent if deno else None)


def missing_packages(search_path: str | None = None, winget_dir: Path | None = None) -> list[str]:
    """Nennt die WinGet-Pakete, die auf diesem PC noch fehlen."""
    if search_path is None:
        search_path = os.environ.get("PATH", "")
    winget_dir = winget_dir or _winget_packages()
    needed = [
        ("yt-dlp.FFmpeg", "ffmpeg.exe", "ffprobe.exe"),
        ("DenoLand.Deno", "deno.exe", None),
    ]
    return [package for package, name, sibling in needed if _find(name, search_path, winget_dir, sibling) is None]


def start_problem(command: list[str], name: str | None = None) -> str | None:
    """Startet ein Programm probeweise und nennt den Grund, falls das nicht geht."""
    name = name or Path(command[0]).name
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                                encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"{name}: {error}"
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        return f"{name}: {lines[-1] if lines else f'Fehlercode {result.returncode}'}"
    return None


def check_start() -> list[str]:
    """Prüft, ob Windows alle benötigten Programme starten lässt."""
    found = find_tools()
    ytdlp_problem = start_problem([*found.ytdlp, "--version"], "yt-dlp")
    commands = [
        [str(found.ffmpeg_dir / "ffmpeg.exe"), "-version"],
        [str(found.ffmpeg_dir / "ffprobe.exe"), "-version"],
    ]
    if found.deno_dir:
        commands.append([str(found.deno_dir / "deno.exe"), "--version"])
    problems = [ytdlp_problem, *map(start_problem, commands)]
    return [problem for problem in problems if problem]


if __name__ == "__main__":  # für einrichten.bat
    if "--check" in sys.argv:
        problems = check_start()
        for problem in problems:
            print(problem)
        sys.exit(1 if problems else 0)
    print(*missing_packages(), sep="\n")
