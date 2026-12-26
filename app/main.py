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
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import process, ytdlp
from .errors import AppError
from .jobs import JobManager
from .login import LoginManager
from .tools import Tools, find_tools as default_find_tools
from .validation import resolve_host, validate_url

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
    resolve: Callable[[str], list[str]] = resolve_host,
    logins: LoginManager | None = None,
) -> Starlette:
    logins = logins or LoginManager(ROOT / "logins")
    jobs = JobManager(downloads, find_tools, logins.copy_for)

    @asynccontextmanager
    async def lifespan(_: Starlette):
        logins.clean_up()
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

    def load_info(raw_url: str) -> dict:
        url = validate_url(raw_url, resolve)
        tools = find_tools()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            args = ytdlp.info_args(tools, url, logins.copy_for(url, Path(folder)))
            exit_code, stdout, stderr = process.run(args, tools, INFO_TIMEOUT)
        if exit_code != 0:
            raise ytdlp.classify_error(stderr)
        try:
            data = json.loads(stdout)
        except ValueError:
            raise AppError("unknown") from None
        return ytdlp.parse_info(data)

    async def info(request: Request):
        body = await read_body(request, {"url"})
        return JSONResponse(await run_in_threadpool(load_info, body["url"]))

    def start_job(raw_url: str, kind: str, height: int | None) -> dict:
        url = validate_url(raw_url, resolve)
        find_tools()  # fehlende Programme sofort melden
        return jobs.start(url, kind, height).as_dict()

    async def start_download(request: Request):
        body = await read_body(request, {"url", "kind", "height"})
        kind, height = body.get("kind"), body.get("height")
        # type() statt isinstance(), weil True sonst als Zahl durchginge.
        if kind not in ("mp4", "mp3") or not (height is None or (type(height) is int and 1 <= height <= 20000)):
            raise AppError("bad_request")
        return JSONResponse(await run_in_threadpool(start_job, body["url"], kind, height), status_code=202)

    def download_status(request: Request):
        return JSONResponse(jobs.get(str(request.path_params["job_id"])).as_dict())

    def cancel_download(request: Request):
        return JSONResponse(jobs.cancel(str(request.path_params["job_id"])).as_dict())

    def download_file(request: Request):
        path = jobs.file(str(request.path_params["job_id"]))
        media_type = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, filename=path.name, media_type=media_type)

    def login_state(_: Request):
        return JSONResponse(logins.state())

    async def start_login(request: Request):
        body = await read_body(request, {"url"})
        url = await run_in_threadpool(validate_url, body["url"], resolve)
        logins.start(url)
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
            Route("/api/downloads/{job_id:uuid}", download_status, methods=["GET"]),
            Route("/api/downloads/{job_id:uuid}", cancel_download, methods=["DELETE"]),
            Route("/api/downloads/{job_id:uuid}/file", download_file, methods=["GET"]),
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
