"""Download-Jobs: Warteschlange, Fortschritt, Abbruch und Ablage der fertigen Datei."""

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import process, ytdlp
from .errors import AppError
from .tools import Tools

log = logging.getLogger(__name__)

MAX_PARALLEL = 2
MAX_PATH = 259  # Windows-Grenze ohne abschließendes Nullzeichen
LEFTOVER_AGE = 24 * 60 * 60
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _clean(text: str) -> str:
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C"))
    return re.sub(r'[<>:"/\\|?*]', "_", text).strip()


def safe_filename(title: str, video_id: str, ext: str, limit: int) -> str:
    """Baut einen unter Windows gültigen Dateinamen mit höchstens `limit` UTF-16-Einheiten."""
    name = _clean(title) or "video"
    if RESERVED.match(name):
        name = "_" + name
    suffix = f" [{_clean(video_id)[:30]}].{ext}"
    while name and _utf16_len(name + suffix) > limit:
        name = name[:-1]
    return name.rstrip() + suffix


class Progress:
    """Fasst den Fortschritt von Bild- und Tonspur zu einer Prozentzahl zusammen."""

    def __init__(self) -> None:
        self._weights = [1.0]
        self._names: list[str] = []
        self._finished: set[str] = set()
        self._percent = 0.0

    def set_sizes(self, streams: list[dict]) -> None:
        sizes = [s.get("filesize") or s.get("filesize_approx") for s in streams]
        if sizes:
            total = sum(sizes) if all(sizes) else 0
            self._weights = [s / total for s in sizes] if total else [1 / len(sizes)] * len(sizes)

    def update(self, event: dict) -> float | None:
        name = event.get("filename") or ""
        if name not in self._names:
            self._names.append(name)
        if event.get("status") == "finished":
            self._finished.add(name)
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        if not total:
            return None
        index = min(self._names.index(name), len(self._weights) - 1)
        share = min((event.get("downloaded_bytes") or 0) / total, 1.0)
        percent = 100 * (sum(self._weights[:index]) + self._weights[index] * share)
        self._percent = max(self._percent, round(percent, 1))
        return self._percent

    @property
    def complete(self) -> bool:
        return len(self._finished) >= len(self._weights)


@dataclass
class Job:
    url: str
    kind: str
    height: int | None
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "queued"  # queued, downloading, processing, done, error, cancelled
    percent: float | None = None
    speed: float | None = None
    eta: float | None = None
    path: Path | None = None
    error: AppError | None = None
    process: subprocess.Popen | None = None

    def as_dict(self) -> dict:
        return {
            "id": self.id, "status": self.status, "kind": self.kind,
            "percent": self.percent, "speed": self.speed, "eta": self.eta,
            "filename": self.path.name if self.path else None,
            "error": self.error.as_dict() if self.error else None,
        }


class JobManager:
    def __init__(self, downloads: Path, find_tools: Callable[[], Tools],
                 copy_cookies: Callable[[str, Path], Path | None] = lambda url, folder: None):
        self.downloads = downloads.resolve()
        self._work = self.downloads / ".tmp"
        self._find_tools = find_tools
        self._copy_cookies = copy_cookies
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(MAX_PARALLEL, thread_name_prefix="download")
        self._work.mkdir(parents=True, exist_ok=True)
        # Reste eines Absturzes entfernen. Jüngere Ordner könnten einem laufenden Server gehören.
        for folder in self._work.iterdir():
            if time.time() - folder.stat().st_mtime > LEFTOVER_AGE:
                self._remove(folder)

    def start(self, url: str, kind: str, height: int | None) -> Job:
        job = Job(url, kind, height)
        self._jobs[job.id] = job
        self._pool.submit(self._run, job)
        return job

    def get(self, job_id: str) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise AppError("job_not_found") from None

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.status in ("done", "error", "cancelled"):
                return job
            job.status = "cancelled"
            running = job.process
        if running:
            process.kill_tree(running)
        return job

    def file(self, job_id: str) -> Path:
        job = self.get(job_id)
        if job.status != "done" or job.path is None:
            raise AppError("not_ready")
        path = job.path.resolve()
        if not path.is_relative_to(self.downloads) or not path.is_file():
            raise AppError("file_missing")
        return path

    def shutdown(self) -> None:
        for job_id in list(self._jobs):
            self.cancel(job_id)
        self._pool.shutdown(wait=True)

    def _set(self, job: Job, **values) -> bool:
        """Ändert den Job, außer er wurde inzwischen abgebrochen."""
        with self._lock:
            if job.status == "cancelled":
                return False
            for key, value in values.items():
                setattr(job, key, value)
            return True

    def _run(self, job: Job) -> None:
        folder = self._work / job.id
        try:
            if not self._set(job, status="downloading"):
                return
            folder.mkdir()
            result = self._download(job, folder)
            # Unter der Sperre verschieben, damit ein Abbruch keine fertige Datei zurücklässt.
            with self._lock:
                if job.status != "cancelled":
                    job.path = self._store(result, folder)
                    job.percent, job.speed, job.eta, job.status = 100, None, None, "done"
        except AppError as error:
            self._set(job, status="error", error=error)
        except Exception:
            log.exception("Download %s fehlgeschlagen", job.id)
            self._set(job, status="error", error=AppError("internal"))
        finally:
            job.process = None
            self._remove(folder)

    def _download(self, job: Job, folder: Path) -> dict:
        tools = self._find_tools()
        args = ytdlp.download_args(tools, job.url, job.kind, job.height, self._copy_cookies(job.url, folder))
        with self._lock:
            if job.status == "cancelled":
                return {}
            job.process = running = process.popen(args, tools, cwd=folder)

        # stderr nebenher lesen, sonst blockiert yt-dlp bei vollem Puffer.
        errors: list[str] = []
        reader = threading.Thread(target=lambda: errors.extend(running.stderr), daemon=True)
        reader.start()
        progress, result = Progress(), {}
        with running:
            for line in running.stdout:
                if line.startswith(ytdlp.SIZES):
                    progress.set_sizes(json.loads(line[len(ytdlp.SIZES):]) or [])
                elif line.startswith(ytdlp.PROGRESS):
                    event = json.loads(line[len(ytdlp.PROGRESS):])
                    self._set(job, percent=progress.update(event), speed=event.get("speed"), eta=event.get("eta"))
                elif line.startswith(ytdlp.CONVERTING) and progress.complete:
                    self._set(job, status="processing", speed=None, eta=None)
                elif line.startswith(ytdlp.DONE):
                    result = json.loads(line[len(ytdlp.DONE):])
            reader.join()
        if job.status != "cancelled" and (running.returncode != 0 or not result.get("filepath")):
            raise ytdlp.classify_error("".join(errors))
        return result

    def _store(self, result: dict, folder: Path) -> Path:
        source = (folder / result["filepath"]).resolve()
        if not source.is_relative_to(folder) or not source.is_file():
            raise AppError("save_failed")
        limit = min(200, MAX_PATH - _utf16_len(str(self.downloads)) - 1)
        for number in range(1, 1000):
            counter = f" ({number})" if number > 1 else ""
            name = safe_filename(result.get("title") or "", str(result.get("id") or ""),
                                 source.suffix[1:], limit - len(counter))
            target = self.downloads / name
            target = target.with_name(f"{target.stem}{counter}{target.suffix}")
            try:
                return source.rename(target)  # überschreibt unter Windows nie
            except FileExistsError:
                continue
            except OSError:
                log.exception("Verschieben fehlgeschlagen")
                break
        raise AppError("save_failed")

    @staticmethod
    def _remove(folder: Path) -> None:
        # Nach einem Abbruch gibt Windows Dateien manchmal erst kurz danach frei.
        for _ in range(20):
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.1)
        log.warning("Arbeitsordner konnte nicht gelöscht werden: %s", folder)
