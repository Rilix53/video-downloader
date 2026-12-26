import os
import subprocess
import sys

import pytest

from app import tools
from app.errors import AppError


def make(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def make_ffmpeg(folder):
    make(folder / "ffprobe.exe")
    return make(folder / "ffmpeg.exe")


def test_finds_tools_in_winget_packages_without_path(tmp_path):
    ff = make_ffmpeg(tmp_path / "Gyan.FFmpeg_X" / "ffmpeg-9" / "bin")
    deno = make(tmp_path / "DenoLand.Deno_X" / "deno.exe")
    found = tools.find_tools(search_path="", winget_dir=tmp_path)
    assert found.ffmpeg_dir == ff.parent
    assert found.deno_dir == deno.parent


def test_path_wins_over_winget(tmp_path):
    make_ffmpeg(tmp_path / "w" / "yt-dlp.FFmpeg_X" / "ff" / "bin")
    on_path = make_ffmpeg(tmp_path / "p")
    found = tools.find_tools(search_path=str(tmp_path / "p"), winget_dir=tmp_path / "w")
    assert found.ffmpeg_dir == on_path.parent
    assert found.deno_dir is None


def test_ytdlp_runs_through_the_python_of_the_app(tmp_path):
    # Die yt-dlp.exe enthält unsignierte DLLs, die die App-Steuerung von Windows blockiert.
    make_ffmpeg(tmp_path)
    make(tmp_path / "yt-dlp.exe")
    found = tools.find_tools(search_path=str(tmp_path), winget_dir=tmp_path / "none")
    assert found.ytdlp[0] == sys.executable
    assert tools.start_problem([*found.ytdlp, "--version"]) is None


def test_ytdlp_ignores_modules_planted_in_the_working_folder(tmp_path):
    make_ffmpeg(tmp_path)
    (tmp_path / "yt_dlp.py").write_text("raise SystemExit('untergeschoben')")
    found = tools.find_tools(search_path=str(tmp_path), winget_dir=tmp_path / "none")
    result = subprocess.run([*found.ytdlp, "--version"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0 and "untergeschoben" not in result.stderr


def test_missing_ytdlp_package_is_reported(tmp_path, monkeypatch):
    make_ffmpeg(tmp_path)
    monkeypatch.setattr(tools, "find_spec", lambda name: None)
    with pytest.raises(AppError) as e:
        tools.find_tools(search_path=str(tmp_path), winget_dir=tmp_path / "none")
    assert e.value.code == "ytdlp_missing"


def test_relative_path_entries_are_ignored(tmp_path, monkeypatch):
    make_ffmpeg(tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AppError) as e:
        tools.find_tools(search_path=os.pathsep.join([".", ""]), winget_dir=tmp_path / "none")
    assert e.value.code == "ffmpeg_missing"


def test_ffmpeg_without_ffprobe_counts_as_missing(tmp_path):
    make(tmp_path / "ffmpeg.exe")
    with pytest.raises(AppError) as e:
        tools.find_tools(search_path=str(tmp_path), winget_dir=tmp_path / "none")
    assert e.value.code == "ffmpeg_missing"


def test_missing_packages_lists_winget_ids_of_absent_tools(tmp_path):
    assert tools.missing_packages(search_path="", winget_dir=tmp_path) == [
        "yt-dlp.FFmpeg", "DenoLand.Deno"]
    make(tmp_path / "p" / "deno.exe")
    make(tmp_path / "p" / "ffmpeg.exe")  # ohne ffprobe unbrauchbar
    assert tools.missing_packages(search_path=str(tmp_path / "p"), winget_dir=tmp_path) == ["yt-dlp.FFmpeg"]


def test_blocked_program_is_reported_with_name_and_reason(tmp_path):
    broken = tmp_path / "ffmpeg.exe"
    broken.write_bytes(b"kein Programm")
    assert tools.start_problem([sys.executable, "--version"]) is None
    assert tools.start_problem([str(broken), "-version"]).startswith("ffmpeg.exe: ")
    assert tools.start_problem([sys.executable, "-c", "import sys; sys.exit('Grund')"]).endswith("Grund")
