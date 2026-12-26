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
META = "@@META "

MAX_ENTRIES = 500  # je Playlist


def _base_args(tools: Tools, cookies: Path | None, headers: dict[str, str] | None) -> list[str]:
    return [
        *tools.ytdlp, "--ignore-config", "--no-playlist",
        "--encoding", "utf-8", "--color", "never",
        "--ffmpeg-location", str(tools.ffmpeg_dir),
        *(["--cookies", str(cookies)] if cookies else []),
        *(part for name, value in (headers or {}).items() for part in ("--add-headers", f"{name}:{value}")),
    ]


def info_args(tools: Tools, url: str, cookies: Path | None = None, *, playlist: bool = False,
              upcoming: bool = False, headers: dict[str, str] | None = None) -> list[str]:
    return [
        *_base_args(tools, cookies, headers),
        *(["--yes-playlist"] if playlist else []),
        # Angekündigte Streams haben noch keine Formate, Titel und Startzeit aber schon.
        *(["--ignore-no-formats-error"] if upcoming else []),
        # Ein Eintrag mehr als erlaubt, um abgeschnittene Playlists zu erkennen.
        "--dump-single-json", "--flat-playlist", "--playlist-items", f"1:{MAX_ENTRIES + 1}", "--", url,
    ]


def download_args(tools: Tools, url: str, kind: str, height: int | None, cookies: Path | None = None, *,
                  item: int | None = None, live: str | None = None,
                  headers: dict[str, str] | None = None) -> list[str]:
    if kind == "mp3":
        formats = "ba[protocol^=m3u8]/b/ba" if live else "ba/b"
        selection = ["-f", formats, "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    else:
        # height:720 heißt: bis 720p das Beste, sonst das Nächstgrößere.
        selection = [
            "-f", "b/bv*+ba" if live else "bv*+ba/b/bv*",
            "-S", f"{f'height:{int(height)}' if height else 'res'},vcodec:h264,acodec:aac",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
        ]
    if live:
        # MPEG-TS bleibt lesbar, auch wenn die Aufnahme mittendrin endet.
        selection += ["--hls-use-mpegts", "--print", "before_dl:" + META + "%(.{id,title})j"]
        if live == "upcoming":
            selection += ["--wait-for-video", "30"]
    else:
        # Ein Livestream endet nie von selbst: mit Rückgabewert 101 abbrechen statt endlos laden.
        selection += ["--break-match-filters", "!is_live"]
    return [
        *_base_args(tools, cookies, headers),
        *(["--yes-playlist", "--playlist-items", str(int(item))] if item else ["--playlist-items", "1"]),
        *selection,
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


def convert_args(tools: Tools, source: Path, target: Path) -> list[str]:
    """Macht aus einer abgebrochenen Aufnahme eine normale Datei."""
    if target.suffix == ".mp3":
        streams = ["-vn", "-c:a", "libmp3lame", "-q:a", "0"]
    else:
        streams = ["-map", "0:v?", "-map", "0:a?", "-c", "copy", "-movflags", "+faststart"]
    return [*tools.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source), *streams, str(target)]


def _has_video(fmt: dict) -> bool:
    if fmt.get("ext") == "mhtml" or fmt.get("vcodec") == "none":
        return False
    return bool(fmt.get("vcodec")) or fmt.get("video_ext") != "none"


def _seconds(value: float | None) -> int | None:
    return int(value) if value else None


def _live_state(data: dict) -> str | None:
    if data.get("live_status") == "is_upcoming":
        return "upcoming"
    return "now" if data.get("is_live") or data.get("live_status") == "is_live" else None


def _parse_playlist(data: dict) -> dict:
    found, skipped = [], 0

    def collect(entries: list, nested: bool) -> None:
        nonlocal skipped
        for position, entry in enumerate(entries, 1):
            if entry and entry.get("entries") is not None:  # Bereich eines Kanals, z. B. "Shorts"
                collect(entry["entries"], True)
                continue
            linked = bool(entry) and str(entry.get("_type")).startswith("url")
            usable = linked or (bool(entry) and entry.get("formats") and not nested)
            if not usable or str(entry.get("ie_key")).endswith(("Tab", "Playlist")) or _live_state(entry) or entry.get("title") in ("[Private video]", "[Deleted video]"):
                skipped += 1
                continue
            found.append({
                "url": entry["url"] if linked else None,
                "item": None if linked else position,  # Video steckt direkt in der Seite
                "title": entry.get("title") or f"Video {len(found) + 1}",
                "duration": _seconds(entry.get("duration")),
            })

    collect(data.get("entries") or [], False)
    if not found:
        raise AppError("playlist")
    return {
        "type": "playlist", "title": data.get("title") or "Playlist",
        "channel": data.get("channel") or data.get("uploader"),
        "entries": found[:MAX_ENTRIES], "truncated": len(found) > MAX_ENTRIES, "skipped": skipped,
    }


def parse_info(data: dict) -> dict:
    if data.get("_type") == "playlist":
        entries = data.get("entries") or []
        # Viele Webseiten liefern ein einzelnes eingebettetes Video als Liste mit einem Eintrag.
        if len(entries) != 1 or not (entries[0] or {}).get("formats"):
            return _parse_playlist(data)
        data = entries[0]

    live = _live_state(data)
    formats = data.get("formats") or []
    video = [f for f in formats if _has_video(f)]
    has_audio = any(f.get("ext") != "mhtml" and f.get("acodec") != "none" for f in formats)
    if live == "now":  # Aufnahmen nutzen Spuren, die Bild und Ton schon zusammen enthalten
        video = [f for f in video if f.get("acodec") != "none"] or video
    if live != "upcoming" and not video and not has_audio:
        raise AppError("no_formats")

    thumbnail = data.get("thumbnail") or ""
    return {
        "type": "video",
        "title": data.get("title") or "Ohne Titel",
        "channel": data.get("channel") or data.get("uploader"),
        "duration": _seconds(data.get("duration")),
        "thumbnail": thumbnail if thumbnail.startswith("https://") else None,
        "heights": sorted({f["height"] for f in video if f.get("height")}, reverse=True),
        "has_video": bool(video) or live == "upcoming",
        "has_audio": has_audio or live == "upcoming",
        "live": live,
        "starts_at": _seconds(data.get("release_timestamp")) if live == "upcoming" else None,
    }


# Reihenfolge zählt: Spezielles vor Allgemeinem.
_ERROR_PATTERNS = [
    (r"WinError (4551|1260|225)\b|Anwendungssteuerung|Application Control", "blocked"),
    (r"\bDRM\b", "drm"),
    (r"HTTP Error 429|Too Many Requests|not a bot|rate.?limit", "rate_limited"),
    (r"Private video|video is private", "private"),
    (r"confirm your age|age.?restricted|\blog ?in\b|\bsign in\b|--cookies|authentication|members.only|HTTP Error 401", "login_required"),
    (r"geo.?restrict|your (country|location|region)", "geo_blocked"),
    (r"live event will begin|Premieres in", "upcoming"),
    (r"is offline|not currently live", "livestream"),
    (r"Unsupported URL|No video formats found|no video in this", "unsupported"),
    (r"Requested format is not available", "format_unavailable"),
    (r"No space left|Errno 28\b|not enough space", "disk_full"),
    (r"timed out|timeout", "timeout"),
    (r"getaddrinfo|Failed to resolve", "host_not_found"),
    (r"urlopen error|Connection|SSL|network", "network"),
    (r"unavailable|not available|HTTP Error 4(04|10)|has been removed|does not exist", "unavailable"),
    (r"Postprocessing|Conversion failed|ffmpeg|ffprobe", "convert"),
]


def classify_error(stderr: str, exit_code: int | None = None) -> AppError:
    """Sucht zur Fehlermeldung von yt-dlp den passenden Text. Die Originalzeile bleibt als Detail erhalten."""
    lines = [line[6:].strip() for line in stderr.splitlines() if line.startswith("ERROR:")]
    rest = stderr.strip().splitlines()
    code = "unknown"
    if exit_code == 101:  # --break-match-filters hat angehalten
        code = "is_live"
    elif lines:
        code = next((code for pattern, code in _ERROR_PATTERNS if re.search(pattern, lines[-1], re.IGNORECASE)), code)
    original = lines[-1] if lines else rest[-1] if rest else None
    error = AppError(code, original[:300] if original else None)
    error.exit_code, error.output = exit_code, stderr
    return error
