import threading

import pytest
from starlette.testclient import TestClient

from app import login, ytdlp
from app.errors import AppError
from app.login import LoginManager, cookies_for_site, site_of, to_netscape
from app.main import create_app
from conftest import wait_until


def cookie(domain, name="sitzung", value="geheim", **extra):
    return {"domain": domain, "name": name, "value": value, "path": "/", "expires": -1, **extra}


class FakeBrowser:
    """Ersatz für das Browserfenster: `cookies` setzt der Test, `window` ist das sichtbare Fenster."""

    def __init__(self):
        self.jar, self.window, self.dead, self.closed = [], True, False, False
        self.opened = threading.Event()

    def __call__(self, profile, url):
        self.profile, self.url = profile, url
        (profile / "Cookies").write_text("geheim")
        self.opened.set()
        return self

    def cookies(self):
        if self.dead:
            raise ConnectionError
        return self.jar

    def has_window(self):
        return self.window

    def close(self):
        self.closed = True


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.setattr(login, "POLL", 0.01)
    return FakeBrowser()


@pytest.fixture
def manager(tmp_path, browser):
    manager = LoginManager(tmp_path / "logins", browser)
    yield manager
    manager.shutdown()


@pytest.fixture
def client(downloads, fake_tools, manager):
    app = create_app(downloads, lambda: fake_tools, lambda host: ["93.184.216.34"], manager)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c


def closed(manager):
    return wait_until(lambda: manager.state()["open"] is None and manager.state())


def log_in(manager, browser, url="https://www.example.com/login", domain=".example.com"):
    browser.jar = [cookie(domain)]
    manager.start(url)
    manager.finish()
    return closed(manager)


@pytest.mark.parametrize("url,site", [
    ("https://www.Example.com/a", "example.com"), ("https://tv.example.com:8443/", "tv.example.com"),
    ("https://münchen.de", "xn--mnchen-3ya.de"),
])
def test_site_of(url, site):
    assert site_of(url) == site


@pytest.mark.parametrize("url", ["https://[::1]/", "https://intranet/", "https://a..b/", "kaputt"])
def test_site_of_refuses_unusable_names(url):
    with pytest.raises(AppError):
        site_of(url)


def test_only_cookies_of_the_site_are_kept():
    jar = [cookie(d) for d in (".example.com", "video.example.com", ".tv.example.com", "example.com",
                               ".evil-example.com", "accounts.google.com", ".com.evil")]
    assert [c["domain"] for c in cookies_for_site(jar, "example.com")] == [
        ".example.com", "video.example.com", ".tv.example.com", "example.com"]
    # Eine Unterseite bekommt die Cookies der ganzen Domain, aber nicht die ihrer Nachbarn.
    assert [c["domain"] for c in cookies_for_site(jar, "tv.example.com")] == [".example.com", ".tv.example.com"]


def test_cookie_file_is_readable_for_ytdlp(tmp_path):
    from yt_dlp.cookies import YoutubeDLCookieJar
    file = tmp_path / "cookies.txt"
    file.write_text(to_netscape([
        cookie(".example.com", httpOnly=True, secure=True), cookie("example.com", "b", "ü", expires=4102444800.5),
        cookie("example.com", "kaputt", "a\tb"), cookie("example.com", "zeile", "a\nb"),
    ]), encoding="utf-8", newline="\n")
    jar = YoutubeDLCookieJar(str(file))
    jar.load()
    assert {(c.name, c.value, c.secure) for c in jar} == {("sitzung", "geheim", True), ("b", "ü", False)}


def test_login_is_stored_and_profile_deleted(manager, browser):
    state = log_in(manager, browser)
    assert state == {"sites": ["example.com"], "open": None, "error": None}
    assert browser.closed and not browser.profile.exists()


def test_closing_the_window_saves_the_login(manager, browser):
    browser.jar = [cookie(".example.com")]
    manager.start("https://example.com")
    assert browser.opened.wait(5) and manager.state()["open"] == "example.com"
    # Erst nach mindestens einer Abfrage mit offenem Fenster schließen.
    wait_until(lambda: browser.jar)
    threading.Event().wait(0.1)
    browser.window = False
    assert closed(manager)["sites"] == ["example.com"]


def test_killed_browser_keeps_the_last_cookies(manager, browser):
    browser.jar = [cookie(".example.com")]
    manager.start("https://example.com")
    browser.opened.wait(5)
    threading.Event().wait(0.1)
    browser.dead = True
    assert closed(manager)["sites"] == ["example.com"]


def test_window_without_login_is_reported(manager, browser):
    state = log_in(manager, browser, domain=".andere.example")
    assert state["sites"] == [] and state["error"]["code"] == "login_empty"


def test_failed_login_keeps_the_old_one(manager, browser):
    log_in(manager, browser)
    assert log_in(manager, browser, domain=".andere.example")["sites"] == ["example.com"]


def test_only_one_window_at_a_time(manager, browser):
    manager.start("https://example.com")
    with pytest.raises(AppError, match="login_open"):
        manager.start("https://example.org")


@pytest.mark.parametrize("url", ["https://www.fomf.de/user/login", "https://fomf.ch"])
def test_streaming_only_sites_are_refused(manager, browser, tmp_path, url):
    with pytest.raises(AppError, match="login_not_allowed"):
        manager.start(url)
    assert not browser.opened.is_set() and manager.copy_for(url, tmp_path) is None


def test_login_is_only_used_for_its_site(manager, browser, tmp_path):
    log_in(manager, browser)
    copy = manager.copy_for("https://video.example.com/1", tmp_path)
    assert copy.parent == tmp_path and "geheim" in copy.read_text()
    for url in ("https://example.org/", "https://evil-example.com/", "https://example.com.evil.org/", "https://[::1]/"):
        assert manager.copy_for(url, tmp_path) is None


def test_leftover_profiles_are_deleted(manager, tmp_path):
    leftover = tmp_path / "logins" / ".profil-alt"
    leftover.mkdir(parents=True)
    manager.clean_up()
    assert not leftover.exists()


def test_cookies_come_before_the_url(fake_tools, tmp_path):
    for args in (ytdlp.info_args(fake_tools, "https://x.de", tmp_path / "c"),
                 ytdlp.download_args(fake_tools, "https://x.de", "mp4", None, tmp_path / "c")):
        assert args[args.index("--cookies") + 1] == str(tmp_path / "c") and args[-2:] == ["--", "https://x.de"]
    assert "--cookies" not in ytdlp.info_args(fake_tools, "https://x.de")


def test_api_flow(client, manager, browser):
    browser.jar = [cookie(".example.com")]
    r = client.post("/api/logins", json={"url": "https://example.com/login"})
    assert r.status_code == 202 and r.json()["open"] == "example.com"
    assert client.post("/api/logins/finish").status_code == 200
    closed(manager)
    r = client.get("/api/logins")
    assert r.json()["sites"] == ["example.com"] and "geheim" not in r.text
    assert client.delete("/api/logins/example.com").json()["sites"] == []


@pytest.mark.parametrize("body,expected", [
    ({"url": "http://localhost/"}, "private_host"), ({"url": "file:///C:/x"}, "invalid_url"),
    ({"url": "https://fomf.de"}, "login_not_allowed"), ({"url": "https://example.com", "args": 1}, "bad_request"),
])
def test_api_refuses_bad_logins(client, browser, body, expected):
    r = client.post("/api/logins", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == expected
    assert not browser.opened.is_set()


def test_foreign_pages_cannot_open_or_delete_logins(client, manager, browser):
    log_in(manager, browser)
    browser.opened.clear()
    evil = {"origin": "https://evil.example"}
    assert client.post("/api/logins", json={"url": "https://example.com"}, headers=evil).status_code == 403
    assert client.delete("/api/logins/example.com", headers=evil).status_code == 403
    assert not browser.opened.is_set() and manager.state()["sites"] == ["example.com"]


@pytest.mark.parametrize("site", ["..%5c..%5cgeheim", "..%2fgeheim", "%2e%2e", "C:%5cgeheim"])
def test_delete_stays_in_its_folder(client, tmp_path, site):
    secret = tmp_path / "geheim.txt"
    secret.write_text("x")
    assert client.delete(f"/api/logins/{site}").status_code in (404, 405)
    assert secret.exists()
