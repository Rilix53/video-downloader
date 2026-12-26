"""Findet yt-dlp, ffmpeg und Deno: erst im PATH, dann in den WinGet-Ordnern."""

import os
from dataclasses import dataclass
from pathlib import Path

from .errors import AppError


@dataclass(frozen=True)
class Tools:
    ytdlp: list[str]
    ffmpeg_dir: Path
    deno_dir: Path | None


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
    ytdlp = _find("yt-dlp.exe", search_path, winget_dir)
    if ytdlp is None:
        raise AppError("ytdlp_missing")
    ffmpeg = _find("ffmpeg.exe", search_path, winget_dir, sibling="ffprobe.exe")
    if ffmpeg is None:
        raise AppError("ffmpeg_missing")
    deno = _find("deno.exe", search_path, winget_dir)
    return Tools([str(ytdlp)], ffmpeg.parent, deno.parent if deno else None)


def missing_packages(search_path: str | None = None, winget_dir: Path | None = None) -> list[str]:
    """Nennt die WinGet-Pakete, die auf diesem PC noch fehlen."""
    if search_path is None:
        search_path = os.environ.get("PATH", "")
    winget_dir = winget_dir or _winget_packages()
    needed = [
        ("yt-dlp.yt-dlp", "yt-dlp.exe", None),
        ("yt-dlp.FFmpeg", "ffmpeg.exe", "ffprobe.exe"),
        ("DenoLand.Deno", "deno.exe", None),
    ]
    return [package for package, name, sibling in needed if _find(name, search_path, winget_dir, sibling) is None]


if __name__ == "__main__":  # für einrichten.bat
    print(*missing_packages(), sep="\n")
