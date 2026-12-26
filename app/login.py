"""Anmeldungen bei Webseiten: Der Nutzer meldet sich im Browserfenster selbst an, hier landen nur die Cookies.

Jede Anmeldung gilt nur für die Webseite, für die sie angelegt wurde. Passwörter sieht die App nie.
"""

import logging
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from .browser import Browser
from .errors import AppError
from .log import log_failure

log = logging.getLogger(__name__)

HOST = re.compile(r"(?=.{1,200}$)[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+")
PROFILE_PREFIX = ".profil-"
POLL = 0.7


def _within(host: str, site: str) -> bool:
    return host == site or host.endswith("." + site)


def site_of(url: str) -> str:
    """Name der Webseite ohne "www.", zugleich Dateiname der gespeicherten Anmeldung."""
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").encode("idna").decode().lower()
    except (ValueError, UnicodeError):
        raise AppError("invalid_url") from None
    host = host.removeprefix("www.")
    if not HOST.fullmatch(host):
        raise AppError("invalid_url")
    return host


def cookies_for_site(cookies: list[dict], site: str) -> list[dict]:
    """Behält nur Cookies, die der Browser auch an diese Webseite schicken würde."""
    def matches(cookie: dict) -> bool:
        domain = cookie["domain"].lstrip(".").lower()
        return _within(domain, site) or (cookie["domain"].startswith(".") and _within(site, domain))
    return [cookie for cookie in cookies if matches(cookie)]


def to_netscape(cookies: list[dict]) -> str:
    """Wandelt Cookies in das Textformat um, das yt-dlp mit --cookies liest."""
    lines = ["# Netscape HTTP Cookie File"]
    for cookie in cookies:
        domain, expires = cookie["domain"], cookie.get("expires") or 0
        fields = [
            ("#HttpOnly_" if cookie.get("httpOnly") else "") + domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            cookie.get("path") or "/",
            "TRUE" if cookie.get("secure") else "FALSE",
            str(max(int(expires), 0)),
            cookie["name"], cookie["value"],
        ]
        if not any(re.search(r"[\t\r\n]", field) for field in fields):
            lines.append("\t".join(fields))
    return "\n".join(lines) + "\n"


def from_netscape(text: str) -> list[dict]:
    """Gegenstück zu to_netscape, in der Form, die der Browser zum Setzen erwartet."""
    cookies = []
    for line in text.splitlines():
        http_only = line.startswith("#HttpOnly_")
        fields = line.removeprefix("#HttpOnly_").split("\t")
        if len(fields) != 7 or (line.startswith("#") and not http_only):
            continue
        domain, _, path, secure, expires, name, value = fields
        cookie = {"name": name, "value": value, "path": path, "secure": secure == "TRUE", "httpOnly": http_only}
        if domain.startswith("."):
            cookie["domain"] = domain
        else:  # gilt nur für genau diesen Host
            cookie["url"] = f"{'https' if cookie['secure'] else 'http'}://{domain}{path}"
        if cookie["secure"]:
            cookie["sameSite"] = "None"  # sonst fehlt es in eingebetteten Playern
        if int(expires):
            cookie["expires"] = int(expires)
        cookies.append(cookie)
    return cookies


def remove_profile(profile: Path) -> None:
    # Der Browser gibt seine Dateien manchmal erst kurz nach dem Schließen frei.
    for _ in range(50):
        shutil.rmtree(profile, ignore_errors=True)
        if not profile.exists():
            return
        time.sleep(0.1)
    log.warning("Browser-Profil konnte nicht gelöscht werden: %s", profile)


class LoginManager:
    def __init__(self, folder: Path, open_browser: Callable[[Path, str], Browser] = Browser):
        self._folder = folder
        self._open_browser = open_browser
        self._lock = threading.Lock()
        self._site: str | None = None  # Webseite, deren Fenster gerade offen ist
        self._error: AppError | None = None
        self._finish = threading.Event()
        self._thread: threading.Thread | None = None

    def state(self) -> dict:
        with self._lock:
            return {
                "sites": sorted(path.stem for path in self._folder.glob("*.txt")),
                "open": self._site,
                "error": self._error.as_dict() if self._error else None,
            }

    def start(self, url: str) -> None:
        site = site_of(url)
        with self._lock:
            if self._site:
                raise AppError("login_open")
            self._site, self._error = site, None
            self._finish.clear()
        self._thread = threading.Thread(target=self._run, args=(url, site), daemon=True)
        self._thread.start()

    def finish(self) -> None:
        """Speichert die Anmeldung und schließt das Fenster."""
        self._finish.set()

    def remove(self, site: str) -> None:
        if not HOST.fullmatch(site):
            raise AppError("not_found")
        (self._folder / f"{site}.txt").unlink(missing_ok=True)

    def copy_for(self, url: str, folder: Path) -> Path | None:
        """Kopiert die passende Anmeldung nach `folder`, weil yt-dlp seine Cookie-Datei überschreibt."""
        try:
            host = site_of(url)
        except AppError:  # z. B. IPv6-Adresse: dafür gibt es keine Anmeldung
            return None
        matching = [path for path in self._folder.glob("*.txt") if _within(host, path.stem)]
        if not matching:
            return None
        try:
            return Path(shutil.copyfile(max(matching, key=lambda path: len(path.stem)), folder / "cookies.txt"))
        except FileNotFoundError:  # gerade abgemeldet
            return None

    def clean_up(self) -> None:
        """Löscht Browser-Profile, die nach einem Absturz liegen geblieben sind."""
        for profile in self._folder.glob(PROFILE_PREFIX + "*"):
            remove_profile(profile)

    def shutdown(self) -> None:
        self._finish.set()
        if self._thread:
            self._thread.join(15)

    def _run(self, url: str, site: str) -> None:
        error, profile = None, None
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            profile = Path(tempfile.mkdtemp(prefix=PROFILE_PREFIX, dir=self._folder))
            cookies = cookies_for_site(self._watch(self._open_browser(profile, url)), site)
            if not cookies:
                raise AppError("login_empty")
            (self._folder / f"{site}.txt").write_text(to_netscape(cookies), encoding="utf-8", newline="\n")
        except AppError as failure:
            error = failure
            log_failure("Anmeldung", url, failure)
        except Exception:
            log.exception("Anmeldung bei %s fehlgeschlagen", site)
            error = AppError("internal")
        finally:
            if profile:
                remove_profile(profile)
            with self._lock:
                self._site, self._error = None, error

    def _watch(self, browser: Browser) -> list[dict]:
        """Merkt sich laufend die Cookies, bis der Nutzer fertig ist oder das Fenster schließt."""
        cookies: list[dict] = []
        window_seen = False
        try:
            while True:
                done = self._finish.wait(POLL)
                cookies = browser.cookies()
                window = browser.has_window()
                window_seen = window_seen or window
                if done or (window_seen and not window):
                    return cookies
        except (OSError, ValueError):  # Browser wurde beendet
            return cookies
        finally:
            browser.close()
