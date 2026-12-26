"""Webserver: Routen, Zugriffsschutz und einheitliche Fehlerantworten."""

import json
import mimetypes
import tempfile
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import process, ytdlp
from .errors import AppError
from .jobs import JobManager
from .log import log_failure, logging_to
from .login import LoginManager, to_netscape
from .media import Media, MediaFinder
from .tools import Tools, find_tools as default_find_tools
from .validation import validate_url

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
INFO_TIMEOUT = 60
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MEDIA_TYPES = {".mp4": "video/mp4", ".mp3": "audio/mpeg"}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https:; object-src 'none'; "
                               "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}

# Windows liest Dateitypen aus der Registry, dort ist .js manchmal falsch eingetragen.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


async def read_body(request: Request, allowed: set[str]) -> dict:
    """Liest den JSON-Körper und lehnt unbekannte Felder ab."""
    try:
        body = await request.json()
    except ValueError:
        raise AppError("bad_request") from None
    if not isinstance(body, dict) or not set(body) <= allowed or not isinstance(body.get("url"), str):
        raise AppError("bad_request")
    return body


def error_response(error: AppError) -> JSONResponse:
    return JSONResponse({"error": error.as_dict()}, status_code=error.status)


def is_local(request: Request) -> bool:
    """Schützt vor fremden Webseiten, die den lokalen Server über den Browser ansprechen."""
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    return host.rsplit(":", 1)[0] in ALLOWED_HOSTS and origin in (None, f"http://{host}")


def create_app(
    downloads: Path = ROOT / "downloads",
    find_tools: Callable[[], Tools] = default_find_tools,
    logins: LoginManager | None = None,
    log_file: Path = ROOT / "logs" / "app.log",
    finder: MediaFinder | None = None,
) -> Starlette:
    logins = logins or LoginManager(ROOT / "logins")
    finder = finder or MediaFinder(ROOT / "logins")
    jobs = JobManager(downloads, find_tools, logins.copy_for, finder)

    @asynccontextmanager
    async def lifespan(_: Starlette):
        with logging_to(log_file):
            logins.clean_up()
            jobs.rescue()
            yield
            logins.shutdown()
            jobs.shutdown()

    async def guard(request: Request, call_next):
        response = await call_next(request) if is_local(request) else error_response(AppError("forbidden"))
        response.headers.update(SECURITY_HEADERS)
        return response

    async def on_app_error(_: Request, error: AppError):
        return error_response(error)

    async def on_http_error(_: Request, error: HTTPException):
        response = error_response(AppError("not_found" if error.status_code == 404 else "bad_request"))
        response.status_code = error.status_code
        return response

    async def on_crash(_: Request, __: Exception):
        return error_response(AppError("internal"))

    def index(_: Request):
        return FileResponse(STATIC / "index.html")

    def load_info(raw_url: str, playlist: bool) -> dict:
        try:
            return fetch_info(raw_url, playlist)
        except AppError as error:
            log_failure("Prüfen", raw_url, error)
            raise

    def fetch_info(raw_url: str, playlist: bool) -> dict:
        url = validate_url(raw_url)
        tools = find_tools()
        try:
            return ytdlp.parse_info(read_info(tools, url, playlist))
        except AppError as error:
            if error.code != "unsupported":
                raise
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                media = finder.find_instead(error, url, logins.copy_for(url, Path(folder)))
        found = ytdlp.parse_info(read_info(tools, url, False, media))
        return found | {"title": media.title or found["title"]}

    def read_info(tools: Tools, url: str, playlist: bool, media: Media | None = None) -> dict:
        for upcoming in (False, True):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                if media:
                    cookies = Path(folder) / "cookies.txt"
                    cookies.write_text(to_netscape(media.cookies), "utf-8", newline="\n")
                    args = ytdlp.info_args(tools, media.url, cookies, upcoming=upcoming, headers=media.headers)
                else:
                    cookies = logins.copy_for(url, Path(folder))
                    args = ytdlp.info_args(tools, url, cookies, playlist=playlist, upcoming=upcoming)
                exit_code, stdout, stderr = process.run(args, tools, INFO_TIMEOUT)
            if exit_code == 0:
                break
            error = ytdlp.classify_error(stderr, exit_code)
            if upcoming or error.code != "upcoming":
                raise error
        try:
            return json.loads(stdout)
        except ValueError:
            raise AppError("unknown") from None

    async def info(request: Request):
        body = await read_body(request, {"url", "playlist"})
        return JSONResponse(await run_in_threadpool(load_info, body["url"], body.get("playlist") is True))

    def start_job(raw_url: str, kind: str, height: int | None, details: dict) -> dict:
        try:
            url = validate_url(raw_url)
            find_tools()  # fehlende Programme sofort melden
        except AppError as error:
            log_failure("Download", raw_url, error)
            raise
        return jobs.start(url, kind, height, **details).as_dict()

    async def start_download(request: Request):
        body = await read_body(request, {"url", "kind", "height", "title", "number", "item", "live"})
        kind, title, live = body.get("kind"), body.get("title", ""), body.get("live")
        height, number, item = body.get("height"), body.get("number"), body.get("item")
        # type() statt isinstance(), weil True sonst als Zahl durchginge.
        numbers_ok = all(n is None or (type(n) is int and 1 <= n <= 20000) for n in (height, number, item))
        if kind not in ("mp4", "mp3") or live not in (None, "now", "upcoming") or type(title) is not str or not numbers_ok:
            raise AppError("bad_request")
        details = {"title": title[:300], "number": number, "item": item, "live": live}
        return JSONResponse(await run_in_threadpool(start_job, body["url"], kind, height, details), status_code=202)

    def list_downloads(_: Request):
        return JSONResponse({"jobs": [job.as_dict() for job in jobs.all()]})

    def stop_recording(request: Request):
        return JSONResponse(jobs.stop(str(request.path_params["job_id"])).as_dict())

    def download_status(request: Request):
        return JSONResponse(jobs.get(str(request.path_params["job_id"])).as_dict())

    def cancel_download(request: Request):
        return JSONResponse(jobs.cancel(str(request.path_params["job_id"])).as_dict())

    def download_file(request: Request):
        path = jobs.file(str(request.path_params["job_id"]))
        media_type = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, filename=path.name, media_type=media_type)

    def show_log(_: Request):
        text = log_file.read_text("utf-8", errors="replace") if log_file.exists() else ""
        return PlainTextResponse(text or "Noch keine Einträge.")

    def login_state(_: Request):
        return JSONResponse(logins.state())

    async def start_login(request: Request):
        body = await read_body(request, {"url"})
        logins.start(validate_url(body["url"]))
        return JSONResponse(logins.state(), status_code=202)

    def finish_login(_: Request):
        logins.finish()
        return JSONResponse(logins.state())

    def remove_login(request: Request):
        logins.remove(request.path_params["site"])
        return JSONResponse(logins.state())

    app = Starlette(
        routes=[
            Route("/", index),
            Route("/api/info", info, methods=["POST"]),
            Route("/api/downloads", start_download, methods=["POST"]),
            Route("/api/downloads", list_downloads, methods=["GET"]),
            Route("/api/downloads/{job_id:uuid}/stop", stop_recording, methods=["POST"]),
            Route("/api/downloads/{job_id:uuid}", download_status, methods=["GET"]),
            Route("/api/downloads/{job_id:uuid}", cancel_download, methods=["DELETE"]),
            Route("/api/downloads/{job_id:uuid}/file", download_file, methods=["GET"]),
            Route("/api/log", show_log, methods=["GET"]),
            Route("/api/logins", login_state, methods=["GET"]),
            Route("/api/logins", start_login, methods=["POST"]),
            Route("/api/logins/finish", finish_login, methods=["POST"]),
            Route("/api/logins/{site}", remove_login, methods=["DELETE"]),
            Mount("/static", StaticFiles(directory=STATIC), name="static"),
        ],
        middleware=[Middleware(BaseHTTPMiddleware, dispatch=guard)],
        exception_handlers={AppError: on_app_error, HTTPException: on_http_error, Exception: on_crash},
        lifespan=lifespan,
    )
    app.state.jobs = jobs
    return app


app = create_app()
