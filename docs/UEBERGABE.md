# Übergabe: Video-Downloader auf Laptop B zum Laufen bringen

Stand: 2026-12-26. Für Claude (oder einen Menschen), der auf Laptop B ohne den bisherigen Chat weiterarbeitet.

- **Laptop A:** Entwicklungsrechner. Dort läuft alles.
- **Laptop B:** Zielrechner für eine Person ohne Technikkenntnisse. Dort blockiert Windows einzelne Programme.

## Ziel

Auf Laptop B reichen zwei Doppelklicks: einmal `einrichten.bat`, danach immer `Video-Downloader starten.bat`.
MP4 und MP3 lassen sich herunterladen. Aufbau und Regeln der App stehen in `CLAUDE.md` und `docs/PLAN.md`.

## Was auf Laptop B passiert ist

**Ergebnis vom 2026-12-26:** Die App läuft auf Laptop B, auch bei eingeschalteter App-Steuerung (Smart App Control).

- Die App-Steuerung war zuerst aktiv (`On`) und hat die Dateien unten blockiert. Der Nutzer hat sie selbst aus- und
  danach wieder eingeschaltet.
- Bei `On` geprüft: `Video-Downloader starten.bat` liefert die Seite, alle automatischen Tests, ein YouTube-Video als
  MP4 und MP3 geladen und fehlerfrei dekodiert, keine neue Blockierung im Windows-Protokoll.
- `einrichten.bat` lief komplett bei `Off` durch. Bei `On` wurde nur ihre Startprobe (`app.tools --check`) wiederholt.
- **Ursache unklar:** `ffprobe.exe` aus `yt-dlp.FFmpeg` war um 13:12 Uhr blockiert, dieselbe Datei startet nach dem
  Aus- und Einschalten. Eine neue ffmpeg-Fassung könnte wieder blockiert werden.
- Laptop B hat einen ARM64-Prozessor. Installiert sind `yt-dlp.FFmpeg` (ARM64, wird benutzt) und `Gyan.FFmpeg` (x64).
  Beide starten bei `On`, der Code bleibt daher bei `yt-dlp.FFmpeg`.

| Blockiert | Meldung | Stand |
|---|---|---|
| `einrichten.bat` | Warnung ohne „Trotzdem ausführen“ | Gelöst: in den Eigenschaften der ZIP-Datei „Zulassen“ anhaken, erst danach entpacken |
| `pydantic_core` (FastAPI) | „DLL load failed … Anwendungssteuerungsrichtlinie“ | Gelöst: Backend läuft auf Starlette, ohne kompilierte Pakete |
| DLLs in `yt-dlp.exe` | „Ein Teil dieser App wurde blockiert“ | Umgebaut: yt-dlp läuft als Python-Paket, auf Laptop B bei `On` getestet |
| `ffprobe.exe` (Paket `yt-dlp.FFmpeg`) | `[WinError 4551]` | Startet jetzt bei `On`, Ursache unklar (siehe oben) |
| `ffmpeg.exe` (gleiches Paket) | nicht bekannt | Startet bei `On` |
| DLLs in Git für ARM64 | `failed to load library 'libcurl-4.dll'` | Gelöst: x64-Fassung (`winget install … --architecture x64`) läuft bei `On` |

Python selbst startet auf Laptop B. `deno.exe` ist gültig signiert, ffmpeg und ffprobe sind unsigniert, auch
die Fassung von Gyan.

## Repository auf Laptop B einrichten

Laptop B nutzt ein anderes GitHub-Konto als Laptop A. Laut Nutzer hat es Schreibrechte auf dieses Repository.
Nicht forken, sondern direkt darin arbeiten:

```powershell
winget install --id Git.Git -e --source winget
```

Danach ein neues PowerShell-Fenster öffnen:

```powershell
git clone https://github.com/Rilix53/video-downloader.git C:\Projekte\video-downloader
cd C:\Projekte\video-downloader
```

- Beim ersten `git push` fragt Git im Browser nach der Anmeldung. Dort das Konto von Laptop B wählen.
- Vor dem ersten Commit `git config user.name` und `git config user.email` prüfen. Das Repository ist öffentlich, die
  E-Mail-Adresse steht in jedem Commit. Den Nutzer fragen, welche er verwenden will.
- Vor jeder Arbeit `git pull`, da auch auf Laptop A Änderungen entstehen können.
- Mit `git clone` geholte Dateien tragen normalerweise keine Internet-Markierung, „Zulassen“ entfällt dann.

## Nächste Schritte

Zurzeit ist nichts offen. Die Schritte gelten, falls Windows wieder etwas blockiert.

1. **Status abfragen** (`On`, `Evaluation` oder `Off`):

   ```powershell
   (Get-MpComputerStatus).SmartAppControlState
   ```

2. **`einrichten.bat` mit dem aktuellen Stand ausführen.** Am Ende startet sie yt-dlp, ffmpeg, ffprobe und Deno zur
   Probe und nennt jedes blockierte Programm. Einzeln geht das im Projektordner so (keine Ausgabe = alles startet):

   ```powershell
   .\.venv\Scripts\python.exe -m app.tools --check
   ```

3. **Verbreitetere ffmpeg-Fassung probieren.** Windows lässt bekannte Dateien eher durch, sicher ist das nicht:

   ```powershell
   winget install --id Gyan.FFmpeg -e --source winget
   & (gci $env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan* -r -i ffmpeg.exe).FullName -version
   & (gci $env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan* -r -i ffprobe.exe).FullName -version
   ```

4. **Je nach Ergebnis:**
   - **Beide starten:** In `app/tools.py` (`missing_packages`) und `einrichten.bat` `yt-dlp.FFmpeg` durch `Gyan.FFmpeg`
     ersetzen. `_find` nimmt den ersten Treffer im PATH, danach den neuesten. Auf Laptop B sind dann beide Fassungen
     installiert, die startbare muss also bevorzugt oder die andere deinstalliert werden. README prüfen.
   - **Nur ffprobe ist blockiert:** Laut Quelltext kann yt-dlp den Ton-Codec auch über `ffmpeg` bestimmen, wenn ffprobe
     fehlt. Das ist nicht getestet. `find_tools` verlangt ffprobe bisher neben ffmpeg.
   - **ffmpeg ist auch blockiert:** Den Nutzer entscheiden lassen:
     - **App ohne ffmpeg:** nur Videos, bei denen Bild und Ton schon in einer Datei stecken (oft geringe Auflösung),
       und Ton als M4A statt MP3.
     - **App-Steuerung abschalten:** schwächt den Schutz des ganzen Laptops und lässt sich je nach Windows-Version
       nicht ohne Weiteres rückgängig machen. Nur der Nutzer selbst entscheidet und schaltet das um.

5. **Fertig ist es, wenn** auf Laptop B ein kurzes Video je einmal als MP4 und MP3 geladen wurde und sich abspielen lässt.

## Nicht tun

- Die App-Steuerung oder den Virenschutz nicht selbst abschalten oder umgehen.
- Keine Python-Pakete mit `.pyd`-Dateien hinzufügen (`tests/test_dependencies.py` prüft das).
- Nicht wieder auf `yt-dlp.exe` umstellen.

## Stand des Codes

- Repository: https://github.com/Rilix53/video-downloader, Branch `main`.
- Auf Laptop A geprüft: alle automatischen Tests, frische Einrichtung, je ein YouTube-Video als MP4 und MP3.
- Tests ausführen: siehe `CLAUDE.md`.
- `.bat`-Dateien nur in ASCII mit CRLF speichern, sonst brechen die Sprungmarken.
