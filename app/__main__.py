"""Startet die App und öffnet sie im Standardbrowser: python -m app"""

import http.client
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import uvicorn

HOST = "127.0.0.1"
PORT = 8000


def probe(port: int) -> str:
    """Sagt, wer auf dem Port antwortet: "app", "other" oder "nobody"."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{HOST}:{port}/", timeout=2) as response:
            return "app" if b"<title>Video-Downloader</title>" in response.read(65536) else "other"
    except urllib.error.HTTPError:
        return "other"
    except urllib.error.URLError:
        # Verbindung kam nicht zustande. Windows meldet das oft als Zeitüberschreitung statt als Ablehnung.
        return "nobody"
    except (OSError, ValueError, http.client.HTTPException):
        return "other"


def open_when_ready(port: int, timeout: float = 60) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if probe(port) == "app":
            webbrowser.open(f"http://{HOST}:{port}")
            return
        time.sleep(0.3)


def main(port: int = PORT) -> int:
    url = f"http://{HOST}:{port}"
    running = probe(port)
    if running == "app":
        print("Der Video-Downloader läuft schon und wird im Browser geöffnet.")
        webbrowser.open(url)
        return 0
    if running == "other":
        print(f"Ein anderes Programm benutzt gerade Port {port}. Starte den PC neu und versuche es noch einmal.")
        return 1
    print(f"Der Video-Downloader läuft unter {url}")
    print("Lass dieses Fenster offen. Zum Beenden einfach schließen.")
    threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
