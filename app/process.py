"""Startet und beendet Subprozesse, immer mit Argumentliste und ohne Shell."""

import ctypes
import logging
import os
import subprocess
from ctypes import wintypes
from pathlib import Path

from .errors import AppError
from .tools import Tools


log = logging.getLogger(__name__)


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER), ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _create_group() -> int | None:
    """Legt ein Windows-Job-Objekt an, das alle Programme darin beendet, sobald die App endet.

    Ohne das nähme ffmpeg unsichtbar weiter auf, nachdem jemand das schwarze Fenster geschlossen hat.
    """
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    group = kernel32.CreateJobObjectW(None, None)
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not group or not kernel32.SetInformationJobObject(group, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        log.warning("Job-Objekt nicht verfügbar: %s", ctypes.WinError(ctypes.get_last_error()))
        return None
    return group


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_group = _create_group()


def popen(args: list[str], tools: Tools, cwd: Path | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    if tools.deno_dir:
        env["PATH"] = f"{tools.deno_dir}{os.pathsep}{env.get('PATH', '')}"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        process = subprocess.Popen(
            args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError as error:
        raise AppError("blocked", f"{Path(args[0]).name}: {error}") from None
    if _group and not kernel32.AssignProcessToJobObject(_group, int(process._handle)) and process.poll() is None:
        log.warning("Prozess nicht im Job-Objekt: %s", ctypes.WinError(ctypes.get_last_error()))
    return process


def kill_tree(process: subprocess.Popen) -> None:
    """Beendet auch Kindprozesse: yt-dlp ruft ffmpeg und Deno auf."""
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
        _, stderr = process.communicate()
        error = AppError("timeout")
        error.output = f"Nach {timeout:g} Sekunden abgebrochen.\n{stderr}"
        raise error from None
    return process.returncode, stdout, stderr
