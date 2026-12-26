"""Webserver: Routen, Zugriffsschutz und einheitliche Fehlerantworten."""

import json
import mimetypes
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException

from . import process, ytdlp
from .errors import AppError
from .jobs import JobManager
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


class InfoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str


class DownloadRequest(InfoRequest):
    kind: Literal["mp4", "mp3"]
    height: int | None = Field(default=None, ge=1, le=20000)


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
) -> FastAPI:
    jobs = JobManager(downloads, find_tools)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        jobs.shutdown()

    app = FastAPI(title="Video-Downloader", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.jobs = jobs

    @app.middleware("http")
    async def guard(request: Request, call_next):
        response = await call_next(request) if is_local(request) else error_response(AppError("forbidden"))
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(AppError)
    async def on_app_error(_: Request, error: AppError):
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    async def on_bad_request(_: Request, __: RequestValidationError):
        return error_response(AppError("bad_request"))

    @app.exception_handler(HTTPException)
    async def on_http_error(_: Request, error: HTTPException):
        response = error_response(AppError("not_found" if error.status_code == 404 else "bad_request"))
        response.status_code = error.status_code
        return response

    @app.exception_handler(Exception)
    async def on_crash(_: Request, __: Exception):
        return error_response(AppError("internal"))

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.post("/api/info")
    def info(body: InfoRequest):
        url = validate_url(body.url, resolve)
        tools = find_tools()
        exit_code, stdout, stderr = process.run(ytdlp.info_args(tools, url), tools, INFO_TIMEOUT)
        if exit_code != 0:
            raise ytdlp.classify_error(stderr)
        try:
            data = json.loads(stdout)
        except ValueError:
            raise AppError("unknown") from None
        return ytdlp.parse_info(data)

    @app.post("/api/downloads", status_code=202)
    def start_download(body: DownloadRequest):
        url = validate_url(body.url, resolve)
        find_tools()  # fehlende Programme sofort melden
        return jobs.start(url, body.kind, body.height).as_dict()

    @app.get("/api/downloads/{job_id}")
    def download_status(job_id: UUID):
        return jobs.get(str(job_id)).as_dict()

    @app.delete("/api/downloads/{job_id}")
    def cancel_download(job_id: UUID):
        return jobs.cancel(str(job_id)).as_dict()

    @app.get("/api/downloads/{job_id}/file")
    def download_file(job_id: UUID):
        path = jobs.file(str(job_id))
        media_type = MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, filename=path.name, media_type=media_type)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
