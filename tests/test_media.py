import threading

import pytest
from starlette.testclient import TestClient

from app import media
from app.errors import AppError
from app.login import LoginManager
from app.main import create_app
from app.media import MediaFinder, kind_of, vimeo_embeds
from conftest import wait_until

PAGE = "https://example.com/seite"
STREAM = "https://cdn.example.net/strom.m3u8"


def request(url, id="1", session="s1", headers=None, method="GET"):
    return {"method": "Network.requestWillBeSent", "sessionId": session,
            "params": {"requestId": id, "request": {"url": url, "method": method, "headers": headers or {}}}}


def response(url, id="1", session="s1", mime="", type="Fetch", status=200, headers=None):
    return {"method": "Network.responseReceived", "sessionId": session,
            "params": {"requestId": id, "type": type,
                       "response": {"url": url, "status": status, "mimeType": mime, "headers": headers or {}}}}


def seen(url, id="1", **extra):
    return [request(url, id, headers={"Referer": PAGE}), response(url, id, **extra)]


class ScriptedBrowser:
    """Spielt vorbereitete Netzwerk-Ereignisse ab."""

    def __init__(self, events=()):
        self.events, self.sent, self.opened, self.closed = list(events), [], 0, 0
        self.dies, self.jar = False, [{"domain": ".example.net", "name": "k", "value": "w"}]

    def __call__(self, profile, url, *options):
        self.profile, self.queue = profile, list(self.events)
        self.opened += 1
        return self

    def user_agent(self):
        return "Testbrowser"

    def attach_to_page(self):
        return "s1"

    def title(self):
        return "Titel der Seite"

    def cookies(self):
        return self.jar

    html = ""

    def evaluate(self, script, session=None):
        return self.html

    def set_cookie(self, cookie):
        self.sent.append(("cookie", cookie))

    def post(self, method, params=None, session=None):
        self.sent.append((method, params, session))

    def next_event(self, timeout):
        if self.queue:
            return self.queue.pop(0)
        if self.dies:
            raise ConnectionError
        threading.Event().wait(0.005)

    def close(self):
        self.closed += 1


@pytest.fixture
def finder(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "TIMEOUT", 0.3)
    monkeypatch.setattr(media, "SETTLE", {"embed": 0.03, "manifest": 0.03, "file": 0.06})
    monkeypatch.setattr(media, "PLAY_EVERY", 0.02)
    browser = ScriptedBrowser()
    finder = MediaFinder(tmp_path / "logins", browser)
    finder.browser = browser
    return finder


@pytest.mark.parametrize("url,mime,type,kind", [
    ("https://x.de/a.m3u8?sig=1", "", "Fetch", "manifest"), ("https://x.de/a.MPD", "", "XHR", "manifest"),
    ("https://x.de/play", "application/vnd.apple.mpegurl; charset=utf-8", "XHR", "manifest"),
    ("https://x.de/play", "application/dash+xml", "Fetch", "manifest"),
    ("https://x.de/v.mp4", "video/mp4", "Media", "file"), ("https://x.de/stream", "video/webm", "Media", "file"),
    ("https://x.de/v.mp4", "video/mp4", "Fetch", "loose"),
    ("https://x.de/1.ts", "video/mp2t", "XHR", None), ("https://x.de/1.m4s", "video/mp4", "Fetch", None),
    ("https://x.de/bild.jpg", "image/jpeg", "Image", None), ("https://x.de/", "text/html", "Document", None),
    ("blob:https://x.de/1", "video/mp4", "Media", None), ("data:video/mp4;base64,AA", "video/mp4", "Media", None),
])
def test_kind_of(url, mime, type, kind):
    assert kind_of(url, mime, type) == kind


def test_stream_is_found_with_everything_ytdlp_needs(finder):
    finder.browser.events = seen(STREAM)
    found = finder.find(PAGE)
    assert (found.url, found.title) == (STREAM, "Titel der Seite")
    assert found.headers == {"Referer": PAGE, "User-Agent": "Testbrowser"}
    assert found.cookies == finder.browser.jar
    assert finder.known(PAGE) is found
    assert finder.browser.closed == 1 and not finder.browser.profile.exists()


def test_network_is_watched_before_the_page_opens(finder):
    finder.browser.events = seen(STREAM)
    finder.find(PAGE)
    methods = [entry[0] for entry in finder.browser.sent]
    assert methods.index("Network.enable") < methods.index("Page.navigate")


def test_first_manifest_wins_over_an_advert_and_sub_playlists(finder):
    finder.browser.events = [*seen("https://ads.example/werbung.mp4", "1", type="Media", mime="video/mp4"),
                             *seen(STREAM, "2"), *seen("https://cdn.example.net/720p.m3u8", "3")]
    assert finder.find(PAGE).url == STREAM


def test_largest_file_wins(finder):
    finder.browser.events = [
        *seen("https://x.de/klein.mp4", "1", type="Media", headers={"Content-Length": "500"}),
        *seen("https://x.de/film.mp4", "2", type="Media", status=206, headers={"content-range": "bytes 0-9/90000"})]
    assert finder.find(PAGE).url == "https://x.de/film.mp4"


def test_single_loose_file_is_used_but_segments_are_not(finder):
    finder.browser.events = seen("https://x.de/film.mp4") + seen("https://x.de/film.mp4", "2")
    assert finder.find(PAGE).url == "https://x.de/film.mp4"
    finder.browser.events = seen("https://x.de/teil1.mp4") + seen("https://x.de/teil2.mp4", "2")
    with pytest.raises(AppError, match="no_media"):
        finder.find(PAGE)


def test_failed_responses_do_not_count(finder):
    finder.browser.events = seen(STREAM, status=403)
    with pytest.raises(AppError, match="no_media"):
        finder.find(PAGE)
    assert finder.browser.closed == 1


def test_embedded_frames_are_watched_too(finder):
    finder.browser.events = [
        {"method": "Target.attachedToTarget", "sessionId": "s1", "params": {"sessionId": "s2"}},
        request(STREAM, session="s2"), response(STREAM, session="s2")]
    assert finder.find(PAGE).url == STREAM
    assert ("Network.enable", None, "s2") in finder.browser.sent
    assert ("Runtime.runIfWaitingForDebugger", None, "s2") in finder.browser.sent


def test_closing_the_window_ends_the_search(finder, monkeypatch):
    monkeypatch.setattr(media, "TIMEOUT", 60)
    finder.browser.dies = True
    with pytest.raises(AppError, match="no_media"):
        finder.find(PAGE)


def test_search_can_be_cancelled(finder, monkeypatch):
    monkeypatch.setattr(media, "TIMEOUT", 60)
    with pytest.raises(AppError, match="no_media"):
        finder.find(PAGE, cancelled=lambda: True)
    assert not finder.browser.profile.exists() if finder.browser.opened else True


def test_saved_login_is_used(finder, tmp_path):
    jar = tmp_path / "cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n#HttpOnly_.example.com\tTRUE\t/\tTRUE\t0\tsitzung\tgeheim\n", "utf-8")
    finder.browser.events = seen(STREAM)
    finder.find(PAGE, jar)
    kind, cookie = finder.browser.sent[0]
    assert kind == "cookie" and (cookie["domain"], cookie["name"], cookie["value"]) == (".example.com", "sitzung", "geheim")
    assert cookie["httpOnly"] and cookie["secure"]


VIMEO = "https://player.vimeo.com/video/76979871?h=8272103f6e"


@pytest.mark.parametrize("html,expected", [
    (f'<iframe src="{VIMEO}&amp;dnt=1"></iframe>', [VIMEO + "&dnt=1"]),
    ("<div data-src='//player.vimeo.com/video/5'></div>", ["https://player.vimeo.com/video/5"]),
    ('{"embed":"https:\\/\\/player.vimeo.com\\/video\\/5?h=a\\u0026x=1"}', ["https://player.vimeo.com/video/5?h=a&x=1"]),
    ('<iframe src="https://player.vimeo.com/video/5#t=3"></iframe>' * 2, ["https://player.vimeo.com/video/5"]),
    ('<iframe src="https://player.vimeo.com/video/5?background=1"></iframe>', []),  # nur Dekoration
    ('<a href="https://evil.example/player.vimeo.com/video/5">x</a> https://player.vimeo.com/api/player.js', []),
    (None, []),
])
def test_vimeo_embeds(html, expected):
    assert vimeo_embeds(html) == expected


def frame(url, referer="https://example.com/"):
    event = request(url, headers={"Referer": referer} if referer else {})
    event["params"]["type"] = "Document"
    return event


def test_vimeo_frame_wins_and_gets_the_page_as_referer(finder):
    finder.browser.events = [*seen(STREAM), frame(VIMEO)]
    found = finder.find(PAGE)
    assert found.url == VIMEO and found.headers == {"Referer": PAGE, "User-Agent": "Testbrowser"}
    assert found.title is None  # Vimeo kennt den Titel des Videos besser als die Seite


def test_vimeo_inside_another_site_keeps_that_site_as_referer(finder):
    finder.browser.events = [frame(VIMEO, "https://kurse.example.org/")]
    assert finder.find(PAGE).headers["Referer"] == "https://kurse.example.org/"


def test_vimeo_that_was_not_loaded_yet_is_found_in_the_html(finder):
    finder.browser.html = f'<div data-src="{VIMEO}"></div>'
    found = finder.find(PAGE)
    assert found.url == VIMEO and found.headers["Referer"] == PAGE


@pytest.fixture
def client(downloads, fake_tools, finder):
    app = create_app(downloads, lambda: fake_tools, LoginManager(downloads.parent / "logins"), log_file=downloads.parent / "app.log", finder=finder)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c


def finish(client, **body):
    job_id = client.post("/api/downloads", json={"url": PAGE, "kind": "mp4", **body}).json()["id"]
    return wait_until(lambda: (j := client.get(f"/api/downloads/{job_id}").json())["status"] in ("done", "error") and j)


def test_unsupported_page_is_checked_and_downloaded_through_the_browser(client, finder):
    finder.browser.events = seen(STREAM)
    assert client.post("/api/info", json={"url": PAGE}).json()["title"] == "Titel der Seite"
    job = finish(client)
    assert job["status"] == "done" and job["filename"].startswith("Titel der Seite")
    assert finder.browser.opened == 1  # Der Download nutzt den Fund der Prüfung


def test_download_without_check_searches_itself(client, finder):
    finder.browser.events = seen(STREAM)
    assert finish(client)["status"] == "done" and finder.browser.opened == 1


def test_expired_address_is_searched_again(client, finder):
    finder.browser.events = seen("https://cdn.example.net/abgelaufen.m3u8")
    finder.find(PAGE)
    finder.browser.events = seen(STREAM)
    assert finish(client)["status"] == "done" and finder.browser.opened == 2


def test_nothing_found_is_reported_shortly(client, downloads):
    assert client.post("/api/info", json={"url": PAGE}).json()["error"]["code"] == "no_media"
    assert finish(client)["error"]["code"] == "no_media"
    assert "no_media" in (downloads.parent / "app.log").read_text("utf-8")


def test_supported_and_failing_pages_do_not_open_the_browser(client, finder):
    client.post("/api/info", json={"url": "https://example.com/ok"})
    client.post("/api/info", json={"url": "https://example.com/private"})
    assert finder.browser.opened == 0


def test_missing_browser_keeps_the_original_message(client, finder, monkeypatch):
    def missing(*_):
        raise AppError("browser_missing")
    monkeypatch.setattr(finder, "_open_browser", missing)
    assert client.post("/api/info", json={"url": PAGE}).json()["error"]["code"] == "unsupported"


def test_job_can_be_cancelled_while_searching(client, finder, monkeypatch):
    monkeypatch.setattr(media, "TIMEOUT", 60)
    job_id = client.post("/api/downloads", json={"url": PAGE, "kind": "mp4"}).json()["id"]
    wait_until(lambda: client.get(f"/api/downloads/{job_id}").json()["status"] == "searching" and finder.browser.opened)
    client.delete(f"/api/downloads/{job_id}")
    wait_until(lambda: finder.browser.closed == 1)
    assert client.get(f"/api/downloads/{job_id}").json()["status"] == "cancelled"
