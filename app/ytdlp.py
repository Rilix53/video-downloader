"""Baut yt-dlp-Aufrufe und wertet deren Ausgabe aus."""

import re
from pathlib import Path

from .errors import AppError
from .tools import Tools

# Kennung der Zeilen, die unsere Vorlagen ausgeben.
PROGRESS = "@@PROGRESS "
SIZES = "@@SIZES "
CONVERTING = "@@CONVERTING"
DONE = "@@DONE "


def _base_args(tools: Tools, cookies: Path | None) -> list[str]:
    return [
        *tools.ytdlp, "--ignore-config", "--no-playlist", "--no-warnings",
        "--encoding", "utf-8", "--color", "never",
        "--ffmpeg-location", str(tools.ffmpeg_dir),
        *(["--cookies", str(cookies)] if cookies else []),
    ]


def info_args(tools: Tools, url: str, cookies: Path | None = None) -> list[str]:
    # Zwei flache Einträge reichen, um eine Playlist zu erkennen, ohne sie ganz zu laden.
    return [*_base_args(tools, cookies), "--dump-single-json", "--flat-playlist", "--playlist-items", "1:2", "--", url]


def download_args(tools: Tools, url: str, kind: str, height: int | None, cookies: Path | None = None) -> list[str]:
    if kind == "mp3":
        selection = ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    else:
        h = f"[height={int(height)}]" if height else ""
        selection = [
            "-f", f"bv*{h}+ba/b{h}/bv*{h}",
            "-S", "res,vcodec:h264,acodec:aac",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
        ]
    return [
        *_base_args(tools, cookies), "--playlist-items", "1", "--match-filters", "!is_live", *selection,
        # Kurzer fester Name im Arbeitsordner: Windows erlaubt nur 260 Zeichen pro Pfad.
        "-o", "v.%(ext)s",
        "--newline", "--progress",
        "--progress-template", "download:" + PROGRESS
        + "%(progress.{status,filename,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j",
        "--progress-template", "postprocess:" + CONVERTING,
        "--print", "before_dl:" + SIZES + "%(requested_formats.:.{filesize,filesize_approx})j",
        "--print", "after_move:" + DONE + "%(.{id,title,filepath})j",
        "--", url,
    ]


def _has_video(fmt: dict) -> bool:
    if fmt.get("ext") == "mhtml" or fmt.get("vcodec") == "none":
        return False
    return bool(fmt.get("vcodec")) or fmt.get("video_ext") != "none"


def parse_info(data: dict) -> dict:
    if data.get("_type") == "playlist":
        entries = data.get("entries") or []
        # Viele Webseiten liefern ein einzelnes eingebettetes Video als Liste mit einem Eintrag.
        if len(entries) != 1 or not entries[0].get("formats"):
            raise AppError("playlist")
        data = entries[0]
    if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
        raise AppError("livestream")

    formats = data.get("formats") or []
    video = [f for f in formats if _has_video(f)]
    has_audio = any(f.get("ext") != "mhtml" and f.get("acodec") != "none" for f in formats)
    if not video and not has_audio:
        raise AppError("no_formats")

    thumbnail = data.get("thumbnail") or ""
    duration = data.get("duration")
    return {
        "title": data.get("title") or "Ohne Titel",
        "channel": data.get("channel") or data.get("uploader"),
        "duration": int(duration) if duration else None,
        "thumbnail": thumbnail if thumbnail.startswith("https://") else None,
        "heights": sorted({f["height"] for f in video if f.get("height")}, reverse=True),
        "has_video": bool(video),
        "has_audio": has_audio,
    }


# Reihenfolge zählt: Spezielles vor Allgemeinem.
_ERROR_PATTERNS = [
    (r"WinError (4551|1260|225)\b|Anwendungssteuerung|Application Control", "blocked"),
    (r"DRM", "drm"),
    (r"HTTP Error 429|Too Many Requests|not a bot|rate.?limit", "rate_limited"),
    (r"Private video|video is private", "private"),
    (r"confirm your age|age.?restricted|log ?in|sign in|--cookies|authentication|members.only|HTTP Error 401", "login_required"),
    (r"geo.?restrict|your (country|location|region)", "geo_blocked"),
    (r"live event will begin|Premieres in|is offline", "livestream"),
    (r"Unsupported URL|No video formats found|no video in this", "unsupported"),
    (r"Requested format is not available", "format_unavailable"),
    (r"No space left|Errno 28\b|not enough space", "disk_full"),
    (r"timed out|timeout", "timeout"),
    (r"getaddrinfo|urlopen error|Connection|Failed to resolve|SSL|network", "network"),
    (r"unavailable|not available|HTTP Error 4(04|10)|has been removed|does not exist", "unavailable"),
    (r"Postprocessing|Conversion failed|ffmpeg|ffprobe", "convert"),
]


def classify_error(stderr: str) -> AppError:
    lines = [line[6:].strip() for line in stderr.splitlines() if line.startswith("ERROR:")]
    if not lines:
        rest = stderr.strip().splitlines()
        return AppError("unknown", rest[-1][:300] if rest else None)
    for pattern, code in _ERROR_PATTERNS:
        if re.search(pattern, lines[-1], re.IGNORECASE):
            return AppError(code, lines[-1][:300] if code == "blocked" else None)
    return AppError("unknown", lines[-1][:300])
