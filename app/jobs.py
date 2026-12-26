"""Download-Jobs: Warteschlange, Fortschritt, Abbruch und Ablage der fertigen Datei."""

import json
import logging
import os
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
from .log import hide_credentials, log_failure
from .login import to_netscape
from .media import Media, MediaFinder
from .tools import Tools

log = logging.getLogger(__name__)

MAX_PARALLEL = 2
MAX_RECORDINGS = 4  # eigene Plätze, damit lange Aufnahmen keine Downloads aufhalten
MARKER = "aufnahme.json"  # kennzeichnet Aufnahmen, die nach einem Absturz gerettet werden
FINAL = ("done", "error", "cancelled")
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
    title: str = ""  # Anzeigename in der Oberfläche
    number: int | None = None  # Platz in der Playlist, kommt vor den Dateinamen
    item: int | None = None  # Position auf einer Seite mit mehreren Videos
    live: str | None = None  # "now" oder "upcoming": aufnehmen statt herunterladen
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    # queued, searching (im Browser), downloading, processing, done, error, cancelled; bei Aufnahmen auch waiting und recording
    status: str = "queued"
    percent: float | None = None
    speed: float | None = None
    eta: float | None = None
    path: Path | None = None
    error: AppError | None = None
    process: subprocess.Popen | None = None
    folder: Path | None = None
    started: float | None = None
    stopping: bool = False

    def as_dict(self) -> dict:
        recording, source = self.status == "recording", None
        if recording and self.folder:
            source = recorded_file(self.folder)
        return {
            "id": self.id, "status": self.status, "kind": self.kind, "title": self.title,
            "number": self.number, "live": self.live,
            "percent": self.percent, "speed": self.speed, "eta": self.eta,
            "elapsed": int(time.monotonic() - self.started) if recording and self.started else None,
            "size": source[1] if source else None,
            "filename": self.path.name if self.path else None,
            "error": self.error.as_dict() if self.error else None,
        }


def recorded_file(folder: Path) -> tuple[Path, int] | None:
    """Findet die bisher aufgenommene Datei und ihre Größe."""
    found = []
    for path in folder.glob("v*"):
        if path.suffix != ".ytdl" and ".temp." not in path.name:
            try:
                found.append((path, os.stat(path).st_size))
            except OSError:
                pass  # wird gerade umbenannt
    best = max(found, key=lambda entry: entry[1], default=None)
    return best if best and best[1] else None


class JobManager:
    def __init__(self, downloads: Path, find_tools: Callable[[], Tools],
                 copy_cookies: Callable[[str, Path], Path | None] = lambda url, folder: None,
                 finder: MediaFinder | None = None):
        self.downloads = downloads.resolve()
        self._work = self.downloads / ".tmp"
        self._find_tools = find_tools
        self._copy_cookies = copy_cookies
        self._finder = finder
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(MAX_PARALLEL, thread_name_prefix="download")
        self._recorders = ThreadPoolExecutor(MAX_RECORDINGS, thread_name_prefix="aufnahme")
        self._work.mkdir(parents=True, exist_ok=True)
        # Reste eines Absturzes entfernen. Jüngere Ordner könnten einem laufenden Server gehören.
        for folder in self._work.iterdir():
            if not (folder / MARKER).exists() and time.time() - folder.stat().st_mtime > LEFTOVER_AGE:
                self._remove(folder)

    def start(self, url: str, kind: str, height: int | None, **details) -> Job:
        job = Job(url, kind, height, **details)
        self._jobs[job.id] = job
        (self._recorders if job.live else self._pool).submit(self._run, job, self._download)
        return job

    def rescue(self) -> None:
        """Rettet Aufnahmen, die beim Schließen des Fensters oder nach einem Absturz liegen geblieben sind."""
        for folder in self._work.iterdir():
            if folder.name in self._jobs or not (folder / MARKER).exists():
                continue
            source = recorded_file(folder)
            if source is None:
                self._remove(folder)
                continue
            try:
                # Umbenennen gelingt nur, wenn kein anderes Programm mehr hineinschreibt.
                source[0].rename(folder / "v.rest")
                meta = json.loads((folder / MARKER).read_text("utf-8"))
            except (OSError, ValueError):
                continue
            job = Job("", meta["kind"], None, title=f"Gerettete Aufnahme: {meta['title']}", live="now",
                      id=folder.name, number=meta.get("number"), status="processing")
            self._jobs[job.id] = job
            self._recorders.submit(self._run, job, lambda job, folder, meta=meta: self._convert(job, folder, meta))

    def all(self) -> list[Job]:
        return list(self._jobs.values())

    def get(self, job_id: str) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise AppError("job_not_found") from None

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        with self._lock:
            if job.status in FINAL:
                return job
            job.status = "cancelled"
            running = job.process
        if running:
            process.kill_tree(running)
        return job

    def stop(self, job_id: str) -> Job:
        """Beendet eine Aufnahme und behält, was schon aufgenommen ist."""
        job = self.get(job_id)
        with self._lock:
            recording = job.status == "recording"
            if recording:
                job.stopping, job.status = True, "processing"
                running = job.process
        if recording:
            if running:
                process.kill_tree(running)
        elif job.status in ("queued", "waiting", "searching"):  # noch nichts aufgenommen
            self.cancel(job_id)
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
        for job in self.all():
            if job.live and job.status in ("recording", "processing"):
                self.stop(job.id)
            else:
                self.cancel(job.id)
        self._pool.shutdown(wait=True)
        self._recorders.shutdown(wait=True)

    def _set(self, job: Job, **values) -> bool:
        """Ändert den Job, außer er wurde inzwischen abgebrochen."""
        with self._lock:
            if job.status == "cancelled":
                return False
            for key, value in values.items():
                setattr(job, key, value)
            return True

    def _run(self, job: Job, work: Callable[[Job, Path], dict]) -> None:
        job.folder = folder = self._work / job.id
        try:
            # Gerettete Aufnahmen stehen schon auf "processing" und laufen beim Beenden der App zu Ende.
            starting = "waiting" if job.live else "downloading"
            if not self._set(job, status=starting if job.status == "queued" else job.status):
                return
            folder.mkdir(exist_ok=True)
            result = work(job, folder)
            # Unter der Sperre verschieben, damit ein Abbruch keine fertige Datei zurücklässt.
            with self._lock:
                if job.status != "cancelled":
                    job.path = self._store(result, folder, job.number)
                    job.percent, job.speed, job.eta, job.status = 100, None, None, "done"
                    log.info("Download fertig: %s aus %s", job.path.name, hide_credentials(job.url) or "Rettung")
        except AppError as error:
            if self._set(job, status="error", error=error):
                log_failure("Download", job.url, error)
        except Exception:
            log.exception("Download %s fehlgeschlagen", job.id)
            self._set(job, status="error", error=AppError("internal"))
        finally:
            job.process = None
            # Eine Aufnahme lässt sich nicht wiederholen: bei Fehlern für den nächsten Start aufheben.
            if not (job.status == "error" and (folder / MARKER).exists() and recorded_file(folder)):
                self._remove(folder)

    def _start_process(self, job: Job, args: list[str], tools: Tools, folder: Path) -> subprocess.Popen | None:
        with self._lock:
            if job.status == "cancelled":
                return None
            job.process = process.popen(args, tools, cwd=folder)
            return job.process

    def _convert(self, job: Job, folder: Path, meta: dict) -> dict:
        """Macht aus dem aufgenommenen Rest eine fertige Datei."""
        self._set(job, status="processing")
        source = recorded_file(folder)
        if source is None:
            raise AppError("recording_empty")
        target = folder / f"fertig.{job.kind}"
        tools = self._find_tools()
        running = self._start_process(job, ytdlp.convert_args(tools, source[0], target), tools, folder)
        if running is None:
            return {}
        _, errors = running.communicate()
        if job.status == "cancelled":
            return {}
        if running.returncode != 0 or not target.is_file():
            # Lieber das Original behalten als die Aufnahme verlieren, VLC spielt es ab.
            log.warning("Umwandeln der Aufnahme fehlgeschlagen: %s", errors[-500:])
            target = source[0].rename(folder / "original.ts")
        return {"id": meta["id"], "title": meta["title"], "filepath": str(target)}

    def _download(self, job: Job, folder: Path) -> dict:
        """Lädt mit yt-dlp. Kennt es die Seite nicht, sucht der Browser die Videoadresse."""
        media = self._finder.known(job.url) if self._finder and not job.item else None
        try:
            return self._fetch(job, folder, media)
        except AppError as error:
            # Gefundene Adressen laufen oft nach einiger Zeit ab: dann einmal neu suchen.
            search = "HTTP Error 4" in error.output if media else error.code == "unsupported"
            if not search or not self._finder or job.item or not self._set(job, status="searching", percent=None,
                                                                           speed=None, eta=None):
                raise
            media = self._finder.find_instead(error, job.url, self._copy_cookies(job.url, folder),
                                              lambda: job.status == "cancelled")
        for rest in folder.glob("v*"):
            rest.unlink()  # sonst setzt yt-dlp den ersten Versuch mit einer anderen Adresse fort
        self._set(job, status="waiting" if job.live else "downloading")
        return self._fetch(job, folder, media)

    def _fetch(self, job: Job, folder: Path, media: Media | None) -> dict:
        tools = self._find_tools()
        if media:
            cookies = folder / "cookies.txt"
            cookies.write_text(to_netscape(media.cookies), "utf-8", newline="\n")
        else:
            cookies = self._copy_cookies(job.url, folder)
        title = {"title": media.title} if media and media.title else {}
        args = ytdlp.download_args(tools, media.url if media else job.url, job.kind, job.height, cookies,
                                   item=job.item, live=job.live, headers=media.headers if media else None)
        running = self._start_process(job, args, tools, folder)
        if running is None:
            return {}

        # stderr nebenher lesen, sonst blockiert yt-dlp bei vollem Puffer.
        errors: list[str] = []
        reader = threading.Thread(target=lambda: errors.extend(running.stderr), daemon=True)
        reader.start()
        progress, result, meta = Progress(), {}, None
        with running:
            for line in running.stdout:
                if line.startswith(ytdlp.SIZES):
                    progress.set_sizes(json.loads(line[len(ytdlp.SIZES):]) or [])
                elif line.startswith(ytdlp.META):
                    meta = json.loads(line[len(ytdlp.META):]) | title
                    marker = {**meta, "kind": job.kind, "number": job.number}
                    (folder / MARKER).write_text(json.dumps(marker), "utf-8")
                    self._set(job, status="recording", started=time.monotonic())
                elif line.startswith(ytdlp.PROGRESS) and not job.live:
                    event = json.loads(line[len(ytdlp.PROGRESS):])
                    self._set(job, percent=progress.update(event), speed=event.get("speed"), eta=event.get("eta"))
                elif line.startswith(ytdlp.CONVERTING) and progress.complete and not job.live:
                    self._set(job, status="processing", speed=None, eta=None)
                elif line.startswith(ytdlp.DONE):
                    result = json.loads(line[len(ytdlp.DONE):]) | title
            reader.join()
        if job.status != "cancelled" and (running.returncode != 0 or not result.get("filepath")):
            error = ytdlp.classify_error("".join(errors), running.returncode)
            if meta and recorded_file(folder):  # beendet oder abgerissen
                if not job.stopping:
                    log_failure("Aufnahme bis zum Ende", job.url, error)
                return self._convert(job, folder, meta)
            if job.stopping:
                raise AppError("recording_empty")
            raise error
        return result

    def _store(self, result: dict, folder: Path, position: int | None) -> Path:
        source = (folder / result["filepath"]).resolve()
        if not source.is_relative_to(folder) or not source.is_file():
            raise AppError("save_failed")
        title = f"{position:02d} - {result.get('title') or 'video'}" if position else result.get("title") or ""
        limit = min(200, MAX_PATH - _utf16_len(str(self.downloads)) - 1)
        for number in range(1, 1000):
            counter = f" ({number})" if number > 1 else ""
            name = safe_filename(title, str(result.get("id") or ""),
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
