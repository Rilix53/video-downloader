import os
import subprocess
import time

import pytest

from app.errors import AppError
from app.jobs import JobManager, Progress, safe_filename
from conftest import wait_until

BASE = "https://example.com/"
FINAL = {"done", "error", "cancelled"}


@pytest.fixture
def manager(downloads, fake_tools):
    m = JobManager(downloads, lambda: fake_tools)
    yield m
    m.shutdown()


def finish(manager, job):
    wait_until(lambda: manager.get(job.id).status in FINAL)
    return manager.get(job.id)


def work_dirs(downloads):
    return list((downloads / ".tmp").iterdir())


def test_download_ends_in_downloads_folder_and_work_dir_is_removed(manager, downloads):
    job = finish(manager, manager.start(BASE + "ok", "mp4", 360))
    assert job.status == "done"
    assert job.path.parent == downloads.resolve()
    assert job.path.name == ".._.._Tëst_ a_b_ [x1].mp4"
    assert job.path.read_bytes() == b"inhalt"
    assert work_dirs(downloads) == []


def test_existing_file_is_not_overwritten(manager):
    first = finish(manager, manager.start(BASE + "ok", "mp4", None))
    first.path.write_bytes(b"alt")
    second = finish(manager, manager.start(BASE + "ok", "mp4", None))
    assert second.path.name == ".._.._Tëst_ a_b_ [x1] (2).mp4"
    assert first.path.read_bytes() == b"alt"


def test_playlist_number_is_put_in_front_of_the_name(manager):
    job = finish(manager, manager.start(BASE + "ok", "mp4", None, number=7))
    assert job.path.name.startswith("07 - ")


def test_ytdlp_error_is_translated(manager, downloads):
    job = finish(manager, manager.start(BASE + "private", "mp4", None))
    assert (job.status, job.error.code) == ("error", "private")
    assert work_dirs(downloads) == []


def test_success_without_file_is_an_error(manager):
    assert finish(manager, manager.start(BASE + "nofile", "mp4", None)).status == "error"


def test_cancel_kills_the_whole_process_tree(manager, downloads, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("FAKE_PID_FILE", str(pid_file))
    job = manager.start(BASE + "slow", "mp4", None)
    wait_until(lambda: pid_file.exists() and pid_file.read_text())
    manager.cancel(job.id)
    assert finish(manager, job).status == "cancelled"
    pid = pid_file.read_text()

    def gone():
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True).stdout
        return pid.encode() not in listing
    wait_until(gone)
    wait_until(lambda: work_dirs(downloads) == [])


def test_third_download_waits_and_can_be_cancelled_while_queued(manager, tmp_path, monkeypatch):
    gate = tmp_path / "gate"
    monkeypatch.setenv("FAKE_GATE_FILE", str(gate))
    running = [manager.start(BASE + "gate", "mp4", None) for _ in range(2)]
    wait_until(lambda: all(j.status == "downloading" for j in running))
    third = manager.start(BASE + "ok", "mp4", None)
    assert third.status == "queued"
    manager.cancel(third.id)
    assert third.status == "cancelled"
    gate.touch()
    assert [finish(manager, j).status for j in running] == ["done", "done"]
    assert third.status == "cancelled"


def test_only_old_work_dirs_are_cleared_on_start(downloads, fake_tools):
    old, active = downloads / ".tmp" / "alt", downloads / ".tmp" / "laeuft"
    for folder in (old, active):
        folder.mkdir(parents=True)
    two_days_ago = time.time() - 2 * 86400
    os.utime(old, (two_days_ago, two_days_ago))
    (downloads / "fertig.mp4").write_bytes(b"x")
    JobManager(downloads, lambda: fake_tools).shutdown()
    assert work_dirs(downloads) == [active]
    assert (downloads / "fertig.mp4").exists()


def test_unknown_job():
    with pytest.raises(AppError) as e:
        JobManager.get(type("M", (), {"_jobs": {}})(), "x")
    assert e.value.code == "job_not_found"


def event(name, done, total=100):
    return {"status": "downloading", "filename": name, "downloaded_bytes": done, "total_bytes": total}


def test_progress_weights_streams_by_size():
    p = Progress()
    p.set_sizes([{"filesize": 300}, {"filesize": 100}])
    assert p.update(event("a", 50)) == 37.5
    assert p.update(event("b", 0)) == 75.0
    assert p.update(event("b", 100)) == 100.0


def test_progress_never_runs_backwards():
    p = Progress()
    p.set_sizes([])
    assert p.update(event("a", 50)) == 50.0
    assert p.update(event("a", 50, total=200)) == 50.0


def test_progress_without_known_total_is_unknown():
    assert Progress().update({"filename": "a", "downloaded_bytes": 5}) is None


@pytest.mark.parametrize("title,expected", [
    ('a<b>c:"d"/\\|?*', "a_b_c__d______ [id].mp4"),
    ("CON.x", "_CON.x [id].mp4"),
    ("  Punkt. ", "Punkt. [id].mp4"),
    ("a\x00\u202eb", "ab [id].mp4"),
    ("", "video [id].mp4"),
])
def test_safe_filename(title, expected):
    assert safe_filename(title, "id", "mp4", 200) == expected


def test_safe_filename_respects_limit_in_utf16_units():
    name = safe_filename("😀" * 200, "id", "mp4", 60)
    assert len(name.encode("utf-16-le")) // 2 <= 60
    assert name.endswith(" [id].mp4")
