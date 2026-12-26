# Video-Downloader

Lokale Web-App für Windows: URL einfügen, Vorschau ansehen, als MP4 oder MP3 herunterladen.
Starlette + uvicorn im Backend, reines HTML/CSS/JS im Frontend (kein Build-Step, kein Node.js).
Entwurf und Aufgaben: `docs/PLAN.md`.

## Befehle (PowerShell, im Projektordner)

Der Projektordner braucht einen kurzen Pfad (unter etwa 100 Zeichen, z. B. `C:\Projekte\video-downloader`).
Sonst scheitert `pip` an der 260-Zeichen-Grenze von Windows.

Für Nutzer ohne Technikkenntnisse: `einrichten.bat` (einmalig, erneut ausführen aktualisiert yt-dlp) und
`Video-Downloader starten.bat`. Anleitung in `README.md`.

Von Hand einrichten:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Starten, dann http://127.0.0.1:8000 öffnen:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Tests:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

Der direkte Aufruf von `python.exe` macht `Activate.ps1` und eine geänderte Execution Policy unnötig.

yt-dlp aktualisieren (hilft oft, wenn eine Seite plötzlich nicht mehr geht):

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade yt-dlp yt-dlp-ejs
```

ffmpeg und Deno kommen über winget (`yt-dlp.FFmpeg`, `DenoLand.Deno`), yt-dlp über `requirements.txt`.

## Regeln

- yt-dlp als Python-Paket starten, nicht als `yt-dlp.exe`: deren unsignierte DLLs blockiert Windows 11.
- Keine Python-Pakete mit vorkompilierten Teilen (`.pyd`, z. B. FastAPI/pydantic): die App-Steuerung von
  Windows 11 blockiert sie auf manchen PCs. `tests/test_dependencies.py` prüft das.
- yt-dlp und ffmpeg nur als Argumentliste starten, nie mit `shell=True`. Die URL steht immer hinter `--`.
- Der Client schickt nur URL, Format-Art, Höhe, Anzeigetitel, Nummer, Position und Live-Art, nie yt-dlp-Argumente,
  Format-Strings oder Pfade.
- Playlists startet der Client als einzelne Downloads. Aufnahmen (`live`) haben eigene Plätze (`MAX_RECORDINGS`).
- Aufnahmen nie ungefragt löschen: `aufnahme.json` im Arbeitsordner kennzeichnet sie, `rescue()` rettet sie beim Start.
- Programme nur über `process.popen` starten: Das Job-Objekt beendet sie, wenn die App endet.
- URLs nur technisch prüfen (`validation.py`: http/https, Hostname, gültige Zeichen), keine Sperrlisten für Seiten.
- Ausweichweg (`media.py`): nur bei „Unsupported URL“ liest ein Wegwerf-Browser die Videoadresse mit. Header und Cookies
  dieses Fensters bleiben im Arbeitsspeicher und im Arbeitsordner des Jobs. Kein DRM umgehen.
- Fehler landen mit Rückgabewert, HTTP-Status und Programmausgabe in `logs/app.log` (`log.py`), nie Cookies oder
  Zugangsdaten aus Adressen.
- Dateien nur über die Job-ID ausliefern und prüfen, dass der aufgelöste Pfad in `downloads/` liegt.
- Texte von yt-dlp (Titel, Fehler) im Frontend nur mit `textContent` einsetzen, nie mit `innerHTML`.
- Anmeldungen (`login.py`, `browser.py`): Der Nutzer meldet sich selbst im Edge- oder Chrome-Fenster an, die App nimmt
  nie Passwörter entgegen. Cookies nur für die gewählte Webseite speichern, nur in `logins/` (nie einchecken), nie an
  das Frontend oder ins Log geben. yt-dlp bekommt immer eine Kopie.
- Server nur an `127.0.0.1` binden, mit einem einzigen Worker (Jobs liegen im Arbeitsspeicher).
- `.bat`-Dateien nur in ASCII und mit CRLF speichern; `winget` darin mit `call` aufrufen.
- UI-Texte und Fehlermeldungen auf Deutsch.
- Arbeitsdateien heißen immer `v.<ext>`; der Endname entsteht in `jobs.py` und wird an die Pfadlänge angepasst.
- Tests laufen ohne Internet; yt-dlp wird dort ersetzt. Nie den echten Ordner `logins/` benutzen: `create_app` räumt dort auf.
