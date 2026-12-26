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
        "type": "video", "live": None, "starts_at": None,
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
    ({"_type": "playlist", "entries": []}, "playlist"),
    ({"_type": "playlist", "entries": [{"_type": "url", "url": "https://e.com/1", "title": "[Private video]"}]}, "playlist"),
    ({"id": "x", "title": "x", "formats": []}, "no_formats"),
])
def test_parse_info_rejects(data, code):
    with pytest.raises(AppError) as e:
        ytdlp.parse_info(data)
    assert e.value.code == code


def link(n, **extra):
    return {"_type": "url", "url": f"https://e.com/{n}", "title": f"Teil {n}", "duration": 61.0, **extra}


def test_playlist_lists_links_and_skips_unavailable_and_live_entries():
    parsed = ytdlp.parse_info({"_type": "playlist", "title": "Serie", "uploader": "Kanal", "entries": [
        link(1), None, link(2, title="[Deleted video]"), link(3, live_status="is_live"), link(4, live_status="was_live")]})
    assert parsed == {
        "type": "playlist", "title": "Serie", "channel": "Kanal", "truncated": False, "skipped": 3,
        "entries": [
            {"url": "https://e.com/1", "item": None, "title": "Teil 1", "duration": 61},
            {"url": "https://e.com/4", "item": None, "title": "Teil 4", "duration": 61},
        ],
    }


def test_channel_sections_are_merged():
    parsed = ytdlp.parse_info({"_type": "playlist", "title": "Kanal", "entries": [
        {"_type": "playlist", "title": "Videos", "entries": [link(1)]},
        {"_type": "playlist", "title": "Shorts", "entries": [link(2)]}]})
    assert [e["url"] for e in parsed["entries"]] == ["https://e.com/1", "https://e.com/2"]


def test_videos_embedded_in_one_page_are_addressed_by_position():
    page = {"_type": "playlist", "title": "Seite", "entries": [info(title="A"), info(title="B")]}
    assert [(e["url"], e["item"], e["title"]) for e in ytdlp.parse_info(page)["entries"]] == [(None, 1, "A"), (None, 2, "B")]


def test_playlists_inside_a_playlist_are_skipped():
    # Sonst würde von jeder dieser Playlists nur das erste Video geladen.
    parsed = ytdlp.parse_info({"_type": "playlist", "entries": [link(1), link(2, ie_key="YoutubeTab")]})
    assert (len(parsed["entries"]), parsed["skipped"]) == (1, 1)


def test_long_playlist_is_truncated():
    parsed = ytdlp.parse_info({"_type": "playlist", "entries": [link(n) for n in range(501)]})
    assert len(parsed["entries"]) == 500 and parsed["truncated"]


def test_running_livestream_offers_heights_with_picture_and_sound():
    data = info(live_status="is_live")
    data["formats"].append({"format_id": "94", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a", "height": 480})
    parsed = ytdlp.parse_info(data)
    assert (parsed["live"], parsed["heights"]) == ("now", [480])


def test_announced_stream_reports_start_time():
    parsed = ytdlp.parse_info({"id": "x", "title": "Bald", "live_status": "is_upcoming", "release_timestamp": 1798455600})
    assert (parsed["live"], parsed["starts_at"], parsed["has_video"]) == ("upcoming", 1798455600, True)


def test_parse_info_unwraps_page_with_single_embedded_video():
    assert ytdlp.parse_info({"_type": "playlist", "entries": [info()]})["title"] == "Titel"


@pytest.mark.parametrize("args", [
    ytdlp.info_args(TOOLS, URL),
    ytdlp.download_args(TOOLS, URL, "mp4", 720),
    ytdlp.download_args(TOOLS, URL, "mp3", None),
    ytdlp.download_args(TOOLS, URL, "mp4", 720, live="upcoming"),
    ytdlp.info_args(TOOLS, URL, playlist=True),
])
def test_every_call_ignores_config_and_separates_url(args):
    assert args[-2:] == ["--", URL]
    assert "--ignore-config" in args and "--no-playlist" in args
    assert args[args.index("--ffmpeg-location") + 1] == str(Path("C:/ff"))


def test_mp4_args_prefer_chosen_height():
    args = ytdlp.download_args(TOOLS, URL, "mp4", 720)
    assert args[args.index("-S") + 1].startswith("height:720,")


def test_separate_picture_and_sound_are_merged_first():
    args = ytdlp.download_args(TOOLS, URL, "mp4", 720, headers={"Referer": "https://e.com/kurs"})
    assert args[args.index("-f") + 1].startswith("bv*+ba/")
    assert args[args.index("--merge-output-format") + 1] == "mp4" and "--ffmpeg-location" in args
    assert args[args.index("--add-headers") + 1] == "Referer:https://e.com/kurs"


def test_only_recordings_accept_livestreams():
    assert "!is_live" in ytdlp.download_args(TOOLS, URL, "mp4", None)
    assert "!is_live" not in ytdlp.download_args(TOOLS, URL, "mp4", None, live="now")


def test_only_announced_streams_are_waited_for():
    assert "--wait-for-video" in ytdlp.download_args(TOOLS, URL, "mp4", None, live="upcoming")
    assert "--wait-for-video" not in ytdlp.download_args(TOOLS, URL, "mp4", None, live="now")


def test_item_selects_position_on_page():
    args = ytdlp.download_args(TOOLS, URL, "mp4", None, item=3)
    assert args[args.index("--playlist-items") + 1] == "3" and args.index("--yes-playlist") > args.index("--no-playlist")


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
    ("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>", "host_not_found"),
    ("ERROR: Unable to download webpage: The read operation timed out", "timeout"),
    ("ERROR: unable to write data: [Errno 28] No space left on device", "disk_full"),
    ("ERROR: Postprocessing: Conversion failed!", "convert"),
    ("ERROR: Requested format is not available. Use --list-formats", "format_unavailable"),
    ("ERROR: Postprocessing: [WinError 4551] Eine Anwendungssteuerungsrichtlinie hat diese Datei blockiert", "blocked"),
    ("ERROR: [youtube] x: This live event will begin in 42 hours.", "upcoming"),
    ("ERROR: [youtube] x: Premieres in 5 hours", "upcoming"),
    ("ERROR: [twitch:stream] x: The channel is offline; it is offline", "livestream"),
    ("ERROR: [youtube] aDrMx1: Video unavailable", "unavailable"),
    ("ERROR: [x] bloginhalt: HTTP Error 404: Not Found", "unavailable"),
    ("ERROR: [generic] Unable to download webpage: [Errno 11001] getaddrinfo failed", "host_not_found"),
    ("ERROR: [generic] x: Failed to resolve 'gibtsnicht.example'", "host_not_found"),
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


def test_known_errors_keep_the_original_line():
    assert ytdlp.classify_error("ERROR: [x] 1: Private video").detail == "[x] 1: Private video"
