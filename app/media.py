"""Ausweichweg für Seiten, die yt-dlp nicht kennt: Seite im Browser öffnen und die Videoadresse mitlesen."""

import logging
import re
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .browser import Browser
from .errors import AppError
from .log import hide_credentials
from .login import PROFILE_PREFIX, from_netscape, remove_profile
from .validation import validate_url

log = logging.getLogger(__name__)

TIMEOUT = 20  # Sekunden ab dem Öffnen der Seite
SETTLE = {"embed": 1, "manifest": 2, "file": 6}  # so lange nach dem ersten Fund auf etwas Besseres warten
PLAY_EVERY = 1.5
MAX_AGE = 60 * 60
MAX_KNOWN = 50
# Verdeckte Fenster laden sonst keine Videos.
OPTIONS = ("--mute-audio", "--autoplay-policy=no-user-gesture-required", "--disable-backgrounding-occluded-windows",
           "--disable-renderer-backgrounding")

MANIFEST_ENDINGS = (".m3u8", ".mpd")
MANIFEST_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl", "audio/x-mpegurl",
                  "application/dash+xml"}
FILE_ENDINGS = (".mp4", ".m4v", ".webm", ".mov", ".mkv", ".mp3", ".m4a")
SEGMENT_ENDINGS = (".ts", ".m4s", ".cmfv", ".cmfa", ".aac", ".vtt")
SEGMENT_TYPES = {"video/mp2t", "video/iso.segment", "audio/iso.segment"}

# Startet das Video, falls die Seite das nicht selbst tut. Klickt nur auf bekannte Abspielknöpfe.
PLAY = """(() => {
  const media = [...document.querySelectorAll("video, audio")];
  media.filter((m) => m.paused).forEach((m) => { m.muted = true; m.play().catch(() => {}); });
  if (window.__clicked || media.some((m) => !m.paused && m.currentTime > 0)) return;
  const button = document.querySelector(".vjs-big-play-button, .jw-display-icon-display, .plyr__control--overlaid, " +
    "button[aria-label='Play' i], button[aria-label='Play video' i], button[aria-label='Abspielen' i]");
  if (button) { window.__clicked = true; button.click(); }
})()"""


VIMEO = re.compile(r"(?<![\w./-])(?:https?:)?(//player\.vimeo\.com/video/\d+(?:\?[^\s\"'<>\\#]*)?)", re.IGNORECASE)
# Nur die Umgebung der Fundstellen übertragen, ganze Seiten sind oft mehrere MB groß.
FIND_VIMEO = r"""(document.documentElement.outerHTML.match(/.{0,12}player\.vimeo\.com.{0,400}/gi) || []).join("\n")"""


@dataclass
class Media:
    url: str
    headers: dict[str, str]
    cookies: list[dict] = field(repr=False)
    title: str | None
    found: float = field(default_factory=time.monotonic)


def kind_of(url: str, mime: str, resource_type: str) -> str | None:
    """Ordnet eine Antwort ein: "manifest", "file" (vom Player direkt geladen), "loose" (unsicher) oder None."""
    parts = urlsplit(url)
    path, mime = parts.path.lower(), mime.split(";")[0].strip().lower()
    if parts.scheme not in ("http", "https"):
        return None
    if path.endswith(MANIFEST_ENDINGS) or mime in MANIFEST_TYPES:
        return "manifest"
    if path.endswith(SEGMENT_ENDINGS) or mime in SEGMENT_TYPES:
        return None
    if mime.startswith(("video/", "audio/")) or path.endswith(FILE_ENDINGS):
        return "file" if resource_type == "Media" else "loose"
    return None


def vimeo_embeds(html: object) -> list[str]:
    """Adressen eingebetteter Vimeo-Player, auch aus noch nicht geladenen Rahmen (data-src) und JSON."""
    if not isinstance(html, str):
        return []
    text = html.replace("\\/", "/").replace("\\u0026", "&").replace("&amp;", "&").replace("&quot;", '"')
    urls = dict.fromkeys("https:" + match for match in VIMEO.findall(text))
    return [url for url in urls if "background=1" not in url]  # stumme Hintergrundvideos


def _size(headers: dict) -> int:
    headers = {name.lower(): value for name, value in headers.items()}
    total = headers.get("content-range", "").rpartition("/")[2] or headers.get("content-length", "")
    return int(total) if total.isdecimal() else 0


class _Watcher:
    """Wertet die Netzwerk-Ereignisse einer Seite samt eingebetteter Rahmen aus."""

    def __init__(self, browser: Browser):
        self._browser = browser
        self._requests: dict[tuple, dict] = {}
        self._found: dict[str, dict[str, tuple[int, dict]]] = {
            "embed": {}, "manifest": {}, "file": {}, "loose": {}}
        self._first: dict[str, float] = {}
        self.sessions: list[str] = []

    def watch(self, session: str) -> None:
        self.sessions.append(session)
        self._browser.post("Network.enable", None, session)
        # Eingebettete Player laufen oft in eigenen Prozessen: anhalten, mitlesen, weiterlaufen lassen.
        self._browser.post("Target.setAutoAttach",
                           {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, session)
        self._browser.post("Runtime.runIfWaitingForDebugger", None, session)

    def handle(self, event: dict) -> None:
        params, session = event.get("params", {}), event.get("sessionId")
        if event["method"] == "Target.attachedToTarget":
            self.watch(params["sessionId"])
        elif event["method"] == "Network.requestWillBeSent":
            request = self._requests[session, params["requestId"]] = params["request"]
            if params.get("type") == "Document":
                self.add_embeds(request["url"], request["headers"])
        elif event["method"] == "Network.responseReceived":
            answer = params["response"]
            request = self._requests.get((session, params["requestId"]), {})
            kind = kind_of(answer["url"], answer.get("mimeType") or "", params.get("type") or "")
            if kind and answer["status"] in (200, 206) and request.get("method", "GET") == "GET":
                self._first.setdefault(kind, time.monotonic())
                self._found[kind].setdefault(answer["url"], (_size(answer["headers"]), request.get("headers", {})))

    def add_embeds(self, html: object, headers: dict) -> None:
        for url in vimeo_embeds(html):
            self._first.setdefault("embed", time.monotonic())
            self._found["embed"].setdefault(url, (0, headers))

    def settled(self) -> bool:
        return any(time.monotonic() - self._first[kind] > wait for kind, wait in SETTLE.items() if kind in self._first)

    def best(self) -> tuple[str, str, dict] | None:
        """Art, Adresse und Header. Vimeo-Player vor Übersicht vor Datei, bei Dateien die größte (Werbung ist kürzer)."""
        files, loose = self._found["file"], self._found["loose"]
        for kind in ("embed", "manifest"):  # die erste Übersicht nennt alle Qualitäten, spätere nur noch einzelne
            if self._found[kind]:
                url = next(iter(self._found[kind]))
                return kind, url, self._found[kind][url][1]
        # Mehrere lose Dateien sind meist nur Bruchstücke eines Streams.
        candidates = files or (loose if len(loose) == 1 else {})
        if not candidates:
            return None
        url = max(candidates, key=lambda url: candidates[url][0])
        return "file", url, candidates[url][1]


class MediaFinder:
    def __init__(self, folder: Path, open_browser: Callable[..., Browser] = Browser):
        self._folder = folder  # Profile liegen bei den Anmeldungen, dort räumt LoginManager.clean_up() auf
        self._open_browser = open_browser
        self._window = threading.Lock()  # nur ein Fenster gleichzeitig
        self._known: dict[str, Media] = {}

    def known(self, page: str) -> Media | None:
        media = self._known.get(page)
        return media if media and time.monotonic() - media.found < MAX_AGE else None

    def find_instead(self, error: AppError, page: str, cookie_file: Path | None = None,
                     cancelled: Callable[[], bool] = lambda: False) -> Media:
        """Wie find(), behält aber die ursprüngliche Meldung, wenn sich kein Browser öffnen lässt."""
        try:
            return self.find(page, cookie_file, cancelled)
        except AppError as failure:
            if failure.code == "no_media":
                raise
            log.warning("Suche im Browser nicht möglich: %s %s", failure.message, failure.detail or "")
            raise error from None

    def find(self, page: str, cookie_file: Path | None = None, cancelled: Callable[[], bool] = lambda: False) -> Media:
        """Öffnet die Seite und liefert die gefundene Videoadresse. Ohne Fund: AppError "no_media"."""
        while not self._window.acquire(timeout=0.3):
            if cancelled():
                raise AppError("no_media")
        try:
            log.info("yt-dlp kennt die Seite nicht, Suche im Browser: %s", hide_credentials(page))
            self._folder.mkdir(parents=True, exist_ok=True)
            profile = Path(tempfile.mkdtemp(prefix=PROFILE_PREFIX, dir=self._folder))
            try:
                media = self._search(profile, page, cookie_file, cancelled)
            finally:
                remove_profile(profile)
        finally:
            self._window.release()
        log.info("Im Browser gefunden: %s", hide_credentials(media.url))
        self._known.pop(page, None)
        self._known[page] = media
        for old in list(self._known)[:-MAX_KNOWN]:
            self._known.pop(old, None)
        return media

    def _search(self, profile: Path, page: str, cookie_file: Path | None, cancelled: Callable[[], bool]) -> Media:
        browser = self._open_browser(profile, "about:blank", *OPTIONS)
        try:
            agent = browser.user_agent()
            for cookie in from_netscape(cookie_file.read_text("utf-8")) if cookie_file else []:
                browser.set_cookie(cookie)
            watcher = _Watcher(browser)
            watcher.watch(session := browser.attach_to_page())
            browser.post("Page.navigate", {"url": page}, session)
            self._watch(browser, watcher, cancelled)
            best = None if cancelled() else watcher.best()
            if best is None:
                raise AppError("no_media")
            kind, url, sent = best
            sent = {name.lower(): value for name, value in sent.items()}
            headers = {name: sent[name.lower()] for name in ("Referer", "Origin") if sent.get(name.lower())}
            if kind == "embed" and urlsplit(headers.get("Referer", page)).hostname == urlsplit(page).hostname:
                # Vimeo prüft, auf welcher Seite der Player eingebettet ist.
                headers["Referer"] = page
            headers["User-Agent"] = agent
            title = None if kind == "embed" else browser.title()  # Vimeo nennt den Titel des Videos selbst
            return Media(validate_url(url), headers, browser.cookies(), title)
        except (OSError, ValueError, KeyError) as error:  # Fenster geschlossen
            log.warning("Suche im Browser abgebrochen: %s", error)
            raise AppError("no_media") from None
        finally:
            browser.close()

    @staticmethod
    def _watch(browser: Browser, watcher: _Watcher, cancelled: Callable[[], bool]) -> None:
        end, next_play = time.monotonic() + TIMEOUT, time.monotonic() + PLAY_EVERY
        while time.monotonic() < end and not watcher.settled() and not cancelled():
            event = browser.next_event(min(0.25, max(end - time.monotonic(), 0)))
            if event:
                watcher.handle(event)
            if time.monotonic() > next_play:
                next_play = time.monotonic() + PLAY_EVERY
                for session in watcher.sessions:
                    browser.post("Runtime.evaluate", {"expression": PLAY, "userGesture": True}, session)
                watcher.add_embeds(browser.evaluate(FIND_VIMEO), {})
