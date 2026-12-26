from pathlib import Path

import pytest

from app import ytdlp
from app.errors import AppError
from app.tools import Tools

TOOLS = Tools(ytdlp=["yt-dlp.exe"], ffmpeg_dir=Path("C:/ff"), deno_dir=None)
URL = "https://example.com/v"


def info(**extra):
    return {
        "id": "abc", "title": "Titel", "uploader": "Kanal", "duration": 61.4,
        "thumbnail": "https://i.example/x.jpg", "live_status": "not_live",
        "formats": [
            {"format_id": "sb", "ext": "mhtml", "vcodec": "none", "acodec": "none", "height": 90},
            {"format_id": "a", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2"},
            {"format_id": "v1", "ext": "mp4", "vcodec": "avc1", "acodec": "none", "height": 720},
            {"format_id": "v2", "ext": "webm", "vcodec": "vp9", "acodec": "none", "height": 720},
            {"format_id": "v3", "ext": "webm", "vcodec": "vp9", "acodec": "none", "height": 1080},
        ], **extra,
    }


def test_parse_info_lists_each_height_once_descending():
    assert ytdlp.parse_info(info()) == {
        "title": "Titel", "channel": "Kanal", "duration": 61, "thumbnail": "https://i.example/x.jpg",
        "heights": [1080, 720], "has_video": True, "has_audio": True,
    }


def test_parse_info_drops_non_https_thumbnail():
    assert ytdlp.parse_info(info(thumbnail="http://i.example/x.jpg"))["thumbnail"] is None


def test_parse_info_audio_only():
    data = info()
    data["formats"] = data["formats"][:2]
    parsed = ytdlp.parse_info(data)
    assert (parsed["has_video"], parsed["has_audio"], parsed["heights"]) == (False, True, [])


def test_parse_info_direct_file_with_unknown_codecs_offers_both():
    data = info()
    data["formats"] = [{"format_id": "0", "ext": "mp4", "video_ext": "mp4"}]
    parsed = ytdlp.parse_info(data)
    assert (parsed["has_video"], parsed["has_audio"], parsed["heights"]) == (True, True, [])


@pytest.mark.parametrize("data,code", [
    (info(is_live=True), "livestream"),
    (info(live_status="is_upcoming"), "livestream"),
    ({"_type": "playlist", "entries": [{"id": "1"}, {"id": "2"}]}, "playlist"),
    ({"_type": "playlist", "entries": []}, "playlist"),
    ({"id": "x", "title": "x", "formats": []}, "no_formats"),
])
def test_parse_info_rejects(data, code):
    with pytest.raises(AppError) as e:
        ytdlp.parse_info(data)
    assert e.value.code == code


def test_parse_info_unwraps_page_with_single_embedded_video():
    assert ytdlp.parse_info({"_type": "playlist", "entries": [info()]})["title"] == "Titel"


@pytest.mark.parametrize("args", [
    ytdlp.info_args(TOOLS, URL),
    ytdlp.download_args(TOOLS, URL, "mp4", 720),
    ytdlp.download_args(TOOLS, URL, "mp3", None),
])
def test_every_call_ignores_config_and_separates_url(args):
    assert args[-2:] == ["--", URL]
    assert "--ignore-config" in args and "--no-playlist" in args
    assert args[args.index("--ffmpeg-location") + 1] == str(Path("C:/ff"))


def test_mp4_args_restrict_to_height():
    args = ytdlp.download_args(TOOLS, URL, "mp4", 720)
    selector = args[args.index("-f") + 1]
    assert all("[height=720]" in part for part in selector.split("/"))


@pytest.mark.parametrize("line,code", [
    ("ERROR: Unsupported URL: https://example.com/", "unsupported"),
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access to this video", "private"),
    ("ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate", "login_required"),
    ("ERROR: [generic] x: Unable to download webpage: HTTP Error 401: Unauthorized", "login_required"),
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "rate_limited"),
    ("ERROR: [x] This video is not available from your location due to geo restriction", "geo_blocked"),
    ("ERROR: [youtube] x: Video unavailable", "unavailable"),
    ("ERROR: [generic] Unable to download webpage: HTTP Error 404: Not Found", "unavailable"),
    ("ERROR: [x] 1: This video is DRM protected", "drm"),
    ("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests", "rate_limited"),
    ("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>", "network"),
    ("ERROR: Unable to download webpage: The read operation timed out", "timeout"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "disk_full"),
    ("ERROR: Postprocessing: Conversion failed!", "convert"),
    ("ERROR: Requested format is not available. Use --list-formats", "format_unavailable"),
    ("ERROR: Postprocessing: [WinError 4551] Eine Anwendungssteuerungsrichtlinie hat diese Datei blockiert", "blocked"),
    ("ERROR: etwas völlig Neues", "unknown"),
    ("", "unknown"),
])
def test_classify_error(line, code):
    assert ytdlp.classify_error("WARNING: Unsupported URL egal\n" + line).code == code


def test_unknown_error_carries_shortened_original_line():
    err = ytdlp.classify_error("ERROR: neu " + "x" * 1000)
    assert err.detail.startswith("neu x") and len(err.detail) <= 300


def test_output_without_error_prefix_is_kept_as_detail():
    assert ytdlp.classify_error("[PYI-1:ERROR] Failed to load Python DLL\n").detail == "[PYI-1:ERROR] Failed to load Python DLL"
