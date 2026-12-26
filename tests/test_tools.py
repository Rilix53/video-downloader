import os
import sys

import pytest

from app import tools
from app.errors import AppError


def make(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_finds_tools_in_winget_packages_without_path(tmp_path):
    yt = make(tmp_path / "yt-dlp.yt-dlp_X" / "yt-dlp.exe")
    ff = make(tmp_path / "Gyan.FFmpeg_X" / "ffmpeg-9" / "bin" / "ffmpeg.exe")
    make(ff.with_name("ffprobe.exe"))
    deno = make(tmp_path / "DenoLand.Deno_X" / "deno.exe")
    found = tools.find_tools(search_path="", winget_dir=tmp_path)
    assert found.ytdlp == [str(yt)]
    assert found.ffmpeg_dir == ff.parent
    assert found.deno_dir == deno.parent


def test_path_wins_over_winget(tmp_path):
    make(tmp_path / "w" / "yt-dlp.yt-dlp_X" / "yt-dlp.exe")
    on_path = make(tmp_path / "p" / "yt-dlp.exe")
    make(tmp_path / "p" / "ffmpeg.exe")
    make(tmp_path / "p" / "ffprobe.exe")
    found = tools.find_tools(search_path=str(tmp_path / "p"), winget_dir=tmp_path / "w")
    assert found.ytdlp == [str(on_path)]
    assert found.deno_dir is None


def test_relative_path_entries_are_ignored(tmp_path, monkeypatch):
    make(tmp_path / "yt-dlp.exe")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AppError) as e:
        tools.find_tools(search_path=os.pathsep.join([".", ""]), winget_dir=tmp_path / "none")
    assert e.value.code == "ytdlp_missing"


def test_ffmpeg_without_ffprobe_counts_as_missing(tmp_path):
    make(tmp_path / "yt-dlp.exe")
    make(tmp_path / "ffmpeg.exe")
    with pytest.raises(AppError) as e:
        tools.find_tools(search_path=str(tmp_path), winget_dir=tmp_path / "none")
    assert e.value.code == "ffmpeg_missing"


def test_missing_packages_lists_winget_ids_of_absent_tools(tmp_path):
    assert tools.missing_packages(search_path="", winget_dir=tmp_path) == [
        "yt-dlp.yt-dlp", "yt-dlp.FFmpeg", "DenoLand.Deno"]
    make(tmp_path / "p" / "yt-dlp.exe")
    make(tmp_path / "p" / "deno.exe")
    make(tmp_path / "p" / "ffmpeg.exe")  # ohne ffprobe unbrauchbar
    assert tools.missing_packages(search_path=str(tmp_path / "p"), winget_dir=tmp_path) == ["yt-dlp.FFmpeg"]


def test_blocked_program_is_reported_with_name_and_reason(tmp_path):
    broken = tmp_path / "ffmpeg.exe"
    broken.write_bytes(b"kein Programm")
    assert tools.start_problem([sys.executable, "--version"]) is None
    assert tools.start_problem([str(broken), "-version"]).startswith("ffmpeg.exe: ")
    assert tools.start_problem([sys.executable, "-c", "import sys; sys.exit('Grund')"]).endswith("Grund")
