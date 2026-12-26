import uuid

import pytest

from conftest import wait_until

URL = "https://example.com/ok"


def start(client, **body):
    r = client.post("/api/downloads", json={"url": URL, "kind": "mp4", "height": 360, **body})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def wait_final(client, job_id):
    def check():
        data = client.get(f"/api/downloads/{job_id}").json()
        return data if data["status"] in ("done", "error", "cancelled") else None
    return wait_until(check)


def code(response):
    return response.json()["error"]["code"]


def test_page_loads_with_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"


def test_info(client):
    body = client.post("/api/info", json={"url": URL}).json()
    assert body["title"] == "Tëst <b>" and body["heights"] == [360]


@pytest.mark.parametrize("url,expected", [
    ("file:///C:/x", "invalid_url"),
    ("https://example.com/private", "private"),
    ("https://example.com/garbage", "unknown"),
])
def test_info_errors_are_readable(client, url, expected):
    r = client.post("/api/info", json={"url": url})
    assert r.status_code >= 400 and code(r) == expected
    assert r.json()["error"]["message"]


def test_info_timeout_is_reported(client, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_PID_FILE", str(tmp_path / "pid"))
    monkeypatch.setattr("app.main.INFO_TIMEOUT", 0.01)
    assert code(client.post("/api/info", json={"url": URL})) == "timeout"


@pytest.mark.parametrize("kind,ending,mime", [("mp4", ".mp4", "video/mp4"), ("mp3", ".mp3", "audio/mpeg")])
def test_download_flow_delivers_attachment(client, kind, ending, mime):
    job_id = start(client, kind=kind)
    data = wait_final(client, job_id)
    assert data["status"] == "done" and data["percent"] == 100 and data["filename"].endswith(ending)
    r = client.get(f"/api/downloads/{job_id}/file")
    assert r.content == b"inhalt" and r.headers["content-type"] == mime
    assert r.headers["content-disposition"].startswith("attachment")


@pytest.mark.parametrize("body", [
    {}, {"url": URL}, {"url": URL, "kind": "exe"}, {"url": URL, "kind": "mp4", "height": "1]/evil"},
    {"url": URL, "kind": "mp4", "height": -1}, {"url": URL, "kind": "mp4", "height": True}, {"url": 5, "kind": "mp4"},
    {"url": URL, "kind": "mp4", "live": "x"}, {"url": URL, "kind": "mp4", "number": 0}, {"url": URL, "kind": "mp4", "item": "1"},
    {"url": URL, "kind": "mp4", "title": 5}, [], "text", {"url": URL, "kind": "mp4", "args": ["--exec"]},
])
def test_bad_download_requests(client, body):
    r = client.post("/api/downloads", json=body)
    assert r.status_code == 422 and code(r) == "bad_request"


def test_download_validates_url_again(client):
    assert code(client.post("/api/downloads", json={"url": "http://localhost/", "kind": "mp4"})) == "private_host"


@pytest.mark.parametrize("path", [
    "..%2f..%2fCLAUDE.md", "..%5c..%5cCLAUDE.md", "%2e%2e%2f%2e%2e", "C:%5cWindows%5cwin.ini", "abc",
])
def test_file_route_accepts_only_job_ids(client, path):
    r = client.get(f"/api/downloads/{path}/file")
    assert r.status_code in (404, 422) and "error" in r.json()


@pytest.mark.parametrize("path", ["/static/..%2fapp%2fmain.py", "/static/%2e%2e/CLAUDE.md", "/static/..%5cCLAUDE.md"])
def test_static_route_does_not_leave_its_folder(client, path):
    assert client.get(path).status_code == 404


def test_file_outside_downloads_is_refused(client, tmp_path):
    job_id = start(client)
    wait_final(client, job_id)
    secret = tmp_path / "geheim.txt"
    secret.write_text("geheim")
    client.app.state.jobs.get(job_id).path = client.app.state.jobs.downloads / ".." / "geheim.txt"
    assert code(client.get(f"/api/downloads/{job_id}/file")) == "file_missing"


def test_deleted_file_is_reported(client):
    job_id = start(client)
    wait_final(client, job_id)
    client.app.state.jobs.get(job_id).path.unlink()
    assert code(client.get(f"/api/downloads/{job_id}/file")) == "file_missing"


def test_unknown_and_unfinished_jobs(client, monkeypatch, tmp_path):
    assert code(client.get(f"/api/downloads/{uuid.uuid4()}")) == "job_not_found"
    gate = tmp_path / "gate"
    monkeypatch.setenv("FAKE_GATE_FILE", str(gate))
    job_id = start(client, url="https://example.com/gate")
    assert code(client.get(f"/api/downloads/{job_id}/file")) == "not_ready"
    assert client.delete(f"/api/downloads/{job_id}").status_code == 200
    assert wait_final(client, job_id)["status"] == "cancelled"


def test_foreign_host_is_rejected(client):
    r = client.get("/", headers={"host": "evil.example"})
    assert r.status_code == 403 and code(r) == "forbidden"


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://127.0.0.1:9999"])
def test_foreign_origin_is_rejected(client, origin):
    r = client.post("/api/info", json={"url": URL}, headers={"origin": origin})
    assert r.status_code == 403


def test_own_origin_is_allowed(client):
    r = client.post("/api/info", json={"url": URL}, headers={"origin": "http://127.0.0.1:8000"})
    assert r.status_code == 200


def test_broken_json_is_a_bad_request(client):
    assert code(client.post("/api/info", content=b"{kaputt")) == "bad_request"


def test_blocked_ytdlp_is_reported(client, fake_tools, tmp_path):
    broken = tmp_path / "yt-dlp.exe"
    broken.write_bytes(b"kein Programm")
    fake_tools.ytdlp[:] = [str(broken)]
    assert code(client.post("/api/info", json={"url": URL})) == "blocked"


def test_playlist_is_only_opened_on_request(client):
    assert client.post("/api/info", json={"url": URL}).json()["type"] == "video"
    body = client.post("/api/info", json={"url": URL, "playlist": True}).json()
    assert body["type"] == "playlist" and body["entries"][0]["title"] == "Teil 1"


def test_announced_stream_is_shown_instead_of_an_error(client):
    body = client.post("/api/info", json={"url": "https://example.com/bald"}).json()
    assert body["live"] == "upcoming" and body["starts_at"] == 1798455600


def test_all_downloads_are_listed_with_their_title(client):
    job_id = start(client, title="Mein <b>Titel")
    wait_final(client, job_id)
    assert [(j["id"], j["title"]) for j in client.get("/api/downloads").json()["jobs"]] == [(job_id, "Mein <b>Titel")]


def test_recording_can_be_stopped_and_fetched(client):
    job_id = start(client, url="https://example.com/live", live="now")
    wait_until(lambda: client.get(f"/api/downloads/{job_id}").json()["status"] == "recording")
    assert client.post(f"/api/downloads/{job_id}/stop").status_code == 200
    assert wait_final(client, job_id)["status"] == "done"
    assert client.get(f"/api/downloads/{job_id}/file").content == b"umgewandelt:aufnahme"
