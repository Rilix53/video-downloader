"""Startet und beendet Subprozesse, immer mit Argumentliste und ohne Shell."""

import os
import subprocess
from pathlib import Path

from .errors import AppError
from .tools import Tools


def popen(args: list[str], tools: Tools, cwd: Path | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    if tools.deno_dir:
        env["PATH"] = f"{tools.deno_dir}{os.pathsep}{env.get('PATH', '')}"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        return subprocess.Popen(
            args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError as error:
        raise AppError("blocked", f"{Path(args[0]).name}: {error}") from None


def kill_tree(process: subprocess.Popen) -> None:
    """Beendet auch Kindprozesse: yt-dlp.exe startet sich selbst neu und ruft ffmpeg auf."""
    if process.poll() is None:
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def run(args: list[str], tools: Tools, timeout: float) -> tuple[int, str, str]:
    process = popen(args, tools)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process)
        process.communicate()
        raise AppError("timeout") from None
    return process.returncode, stdout, stderr
