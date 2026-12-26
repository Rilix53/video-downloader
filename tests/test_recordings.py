import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.jobs import JobManager
from conftest import wait_until

BASE = "https://example.com/"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def manager(downloads, fake_tools):
    m = JobManager(downloads, lambda: fake_tools)
    yield m
    m.shutdown()


def record(manager, mode="live", **extra):
    return manager.start(BASE + mode, extra.pop("kind", "mp4"), None, live="now", **extra)


def recording(job):
    wait_until(lambda: job.status == "recording" and job.as_dict()["size"])
    return job


def final(job):
    wait_until(lambda: job.status in ("done", "error", "cancelled"))
    return job


def gone(pid):
    listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True).stdout
    return str(pid).encode() not in listing


def test_stopping_a_recording_saves_it(manager, downloads):
    job = recording(record(manager))
    manager.stop(job.id)
    assert final(job).status == "done"
    assert job.path.name == "Stream [s1].mp4" and job.path.read_bytes() == b"umgewandelt:aufnahme"
    wait_until(lambda: list((downloads / ".tmp").iterdir()) == [])


def test_audio_recording_is_saved_as_mp3(manager):
    job = recording(record(manager, kind="mp3"))
    manager.stop(job.id)
    assert final(job).path.suffix == ".mp3"


def test_discarded_recording_leaves_nothing(manager, downloads):
    job = recording(record(manager))
    manager.cancel(job.id)
    wait_until(lambda: list(downloads.rglob("*")) == [downloads / ".tmp"])
    assert job.status == "cancelled"


def test_recording_survives_a_broken_stream(manager):
    assert final(record(manager, "live-bruch")).path.read_bytes() == b"umgewandelt:aufnahme"


def test_stream_that_ends_by_itself_is_saved(manager):
    assert final(record(manager, "live-ende")).path.read_bytes() == b"inhalt"


def test_unconvertible_recording_is_kept_in_original_form(manager):
    job = final(record(manager, "live-kaputt"))
    assert job.status == "done" and job.path.suffix == ".ts" and job.path.read_bytes() == b"kaputt"


def test_stopping_before_the_stream_starts_cancels(manager, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_PID_FILE", str(tmp_path / "pid"))
    job = record(manager, "slow")
    wait_until(lambda: (tmp_path / "pid").exists())
    manager.stop(job.id)
    assert final(job).status == "cancelled"


def test_recordings_do_not_block_downloads(manager):
    for _ in range(2):
        recording(record(manager))
    assert final(manager.start(BASE + "ok", "mp4", None)).status == "done"


def test_shutdown_saves_running_recordings(manager):
    job = recording(record(manager))
    manager.shutdown()
    assert job.status == "done" and job.path.exists()


def leftover(downloads, data=b"rest"):
    folder = downloads / ".tmp" / "alt"
    folder.mkdir(parents=True)
    (folder / "aufnahme.json").write_text(json.dumps({"id": "s1", "title": "Stream", "kind": "mp4"}), "utf-8")
    if data:
        (folder / "v.mp4.part").write_bytes(data)
    os.utime(folder, (0, 0))  # auch sehr alte Aufnahmen bleiben erhalten
    return folder


def test_recording_left_by_a_crash_is_rescued(downloads, fake_tools):
    folder = leftover(downloads)
    m = JobManager(downloads, lambda: fake_tools)
    m.rescue()
    m.shutdown()
    assert (downloads / "Stream [s1].mp4").read_bytes() == b"umgewandelt:rest"
    assert not folder.exists()


def test_recording_still_in_use_is_left_alone(downloads, fake_tools):
    folder = leftover(downloads)
    m = JobManager(downloads, lambda: fake_tools)
    with open(folder / "v.mp4.part", "ab"):
        m.rescue()
        m.shutdown()
    assert (folder / "v.mp4.part").exists()


def test_empty_leftover_is_removed(downloads, fake_tools):
    folder = leftover(downloads, data=None)
    m = JobManager(downloads, lambda: fake_tools)
    m.rescue()
    m.shutdown()
    assert not folder.exists()


def test_programs_end_when_the_app_is_killed(tmp_path):
    # Sonst nähme ffmpeg unsichtbar weiter auf, nachdem jemand das schwarze Fenster geschlossen hat.
    script = """
import os, sys, time
from pathlib import Path
from app import process
from app.tools import Tools
process.popen(sys.argv[1:], Tools([], Path("."), None), cwd=os.environ["WORK"])
time.sleep(60)
"""
    pid_file = tmp_path / "pid"
    app = subprocess.Popen(
        [sys.executable, "-c", script, sys.executable, str(ROOT / "tests" / "fake_ytdlp.py"), "--", BASE + "slow"],
        cwd=ROOT, env={**os.environ, "FAKE_PID_FILE": str(pid_file), "WORK": str(tmp_path)})
    wait_until(lambda: pid_file.exists() and pid_file.read_text())
    app.kill()
    app.wait()
    wait_until(lambda: gone(pid_file.read_text()))
