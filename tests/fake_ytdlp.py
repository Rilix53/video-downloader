"""Ersatz für yt-dlp in den Tests. Das Verhalten hängt vom Pfad der URL ab."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

args = sys.argv[1:]
assert args[-2] == "--"
url = args[-1]
mode = url.rsplit("/", 1)[-1]


def out(line):
    print(line, flush=True)


def progress(name, done, status="downloading"):
    out("@@PROGRESS " + json.dumps({"status": status, "filename": name, "downloaded_bytes": done,
                                    "total_bytes": 100, "speed": 50.0, "eta": 1}))


if mode == "private":
    print("ERROR: [x] 1: Private video", file=sys.stderr)
    sys.exit(1)

if mode == "http403":
    print("WARNING: [x] zweiter Versuch", file=sys.stderr)
    print("ERROR: [x] 1: Unable to download webpage: HTTP Error 403: Forbidden", file=sys.stderr)
    sys.exit(1)
if mode == "seite":
    print(f"ERROR: Unsupported URL: {url}", file=sys.stderr)
    sys.exit(1)
if mode in ("strom.m3u8", "abgelaufen.m3u8"):
    allowed = "Referer:https://example.com/seite" in args and "User-Agent:Testbrowser" in args and "--cookies" in args
    if not allowed or mode == "abgelaufen.m3u8":
        print("ERROR: [generic] HTTP Error 403: Forbidden", file=sys.stderr)
        sys.exit(1)
if mode == "laeuft-live" and "--break-match-filters" in args:
    sys.exit(101)

if "--dump-single-json" in args:
    if mode == "garbage":
        out("kein json")
        sys.exit(0)
    if mode == "bald":
        if "--ignore-no-formats-error" not in args:
            print("ERROR: [youtube] x: This live event will begin in 42 hours.", file=sys.stderr)
            sys.exit(1)
        out(json.dumps({"id": "x1", "title": "Bald", "live_status": "is_upcoming", "release_timestamp": 1798455600}))
        sys.exit(0)
    if "--yes-playlist" in args:
        out(json.dumps({"_type": "playlist", "title": "Serie", "entries": [
            {"_type": "url", "url": "https://example.com/ok", "title": "Teil 1"}]}))
        sys.exit(0)
    out(json.dumps({"id": "x1", "title": "Tëst <b>", "formats": [
        {"ext": "mp4", "vcodec": "avc1", "acodec": "mp4a", "height": 360}]}))
    sys.exit(0)

if mode == "slow":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FAKE_PID_FILE"]).write_text(str(child.pid))
    progress("v.f1.mp4", 10)
    time.sleep(60)
if mode.startswith("live"):
    out('@@META {"id": "s1", "title": "Stream"}')
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) if mode == "live" else None
    Path("v.mp4.part").write_bytes(b"kaputt" if mode == "live-kaputt" else b"aufnahme")
    if child:
        if "FAKE_PID_FILE" in os.environ:
            Path(os.environ["FAKE_PID_FILE"]).write_text(str(child.pid))
        time.sleep(60)
    if mode != "live-ende":
        print("ERROR: [x] Verbindung verloren", file=sys.stderr)
        sys.exit(1)
if mode == "nofile":
    sys.exit(0)

ext = "mp3" if "-x" in args else "mp4"
out("@@CONVERTING")
out('@@SIZES [{"filesize": 300}, {"filesize_approx": 100}]')
progress("v.f1.mp4", 50)
if mode == "gate":
    gate = Path(os.environ["FAKE_GATE_FILE"])
    while not gate.exists():
        time.sleep(0.02)
progress("v.f1.mp4", 100, "finished")
progress("v.f2.m4a", 100, "finished")
out("@@CONVERTING")
target = Path(f"v.{ext}").resolve()
target.write_bytes(b"inhalt")
out("@@DONE " + json.dumps({"id": "x1", "title": "../../Tëst: a/b?", "filepath": str(target)}))
