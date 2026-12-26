import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.login import LoginManager
from app.main import create_app
from app.tools import Tools

FAKE = [sys.executable, str(Path(__file__).with_name("fake_ytdlp.py"))]
FAKE_FFMPEG = [sys.executable, str(Path(__file__).with_name("fake_ffmpeg.py"))]


def wait_until(check, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("Zeitüberschreitung im Test")


@pytest.fixture
def fake_tools(tmp_path):
    return Tools(ytdlp=list(FAKE), ffmpeg_dir=tmp_path, deno_dir=None, ffmpeg_command=FAKE_FFMPEG)


@pytest.fixture
def downloads(tmp_path):
    return tmp_path / "downloads"


@pytest.fixture
def client(downloads, fake_tools):
    app = create_app(downloads, find_tools=lambda: fake_tools, logins=LoginManager(downloads.parent / "logins"),
                     log_file=downloads.parent / "app.log")
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c
