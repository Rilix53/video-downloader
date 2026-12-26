import pytest

from conftest import wait_until

BASE = "https://example.com/"


@pytest.fixture
def log_text(client, downloads):
    return lambda: (downloads.parent / "app.log").read_text("utf-8")


def download(client, url):
    job_id = client.post("/api/downloads", json={"url": url, "kind": "mp4"}).json()["id"]
    return wait_until(lambda: (j := client.get(f"/api/downloads/{job_id}").json())["status"] in ("done", "error") and j)


def test_failed_check_is_logged_with_status_and_full_output(client, log_text):
    error = client.post("/api/info", json={"url": BASE + "http403"}).json()["error"]
    assert "HTTP Error 403" in error["detail"]
    text = log_text()
    for part in (BASE + "http403", "HTTP 403", "Exit-Code 1", "zweiter Versuch", "Forbidden"):
        assert part in text


def test_failed_download_is_logged(client, log_text):
    assert "HTTP Error 403" in download(client, BASE + "http403")["error"]["detail"]
    assert "Download fehlgeschlagen" in log_text() and "Exit-Code 1" in log_text()


def test_successful_download_is_logged(client, log_text):
    download(client, BASE + "ok")
    assert "Download fertig" in log_text()


def test_rejected_address_is_logged(client, log_text):
    client.post("/api/info", json={"url": "ftp://example.com/a"})
    assert "ftp://example.com/a" in log_text() and "invalid_url" in log_text()


def test_passwords_in_addresses_are_not_logged(client, log_text):
    client.post("/api/info", json={"url": "https://ich:geheim@example.com/http403"})
    assert "example.com/http403" in log_text() and "geheim" not in log_text()


def test_log_can_be_opened_in_the_browser(client):
    client.post("/api/info", json={"url": BASE + "http403"})
    r = client.get("/api/log")
    assert r.headers["content-type"].startswith("text/plain") and "HTTP 403" in r.text


def test_running_livestream_is_named_as_reason(client):
    assert download(client, BASE + "laeuft-live")["error"]["code"] == "is_live"
