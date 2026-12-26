# Implementierungsplan: Video-Downloader

Stand: 2026-12-26. Status: umgesetzt.

## Ziel

URL einfügen → Titel, Thumbnail und verfügbare Qualitäten sehen → MP4 oder MP3 wählen → Fortschritt
verfolgen → Datei liegt in `downloads/` und lässt sich im Browser speichern.

**Nicht enthalten:** Playlists, Livestreams, Login/Cookies, Umgehen von DRM, Zugriff aus dem Netzwerk,
Download-Verlauf über einen Neustart hinaus. Dateien in `downloads/` löscht die App nicht.

## Befund auf diesem Rechner

- Python 3.12.10, yt-dlp 2026.12.12, ffmpeg 9.1 und Deno 2.9.10 sind vorhanden.
- WinGet hat keine Verknüpfungen in `WinGet\Links` angelegt. Programme, die vor der Installation
  gestartet wurden, sehen yt-dlp und ffmpeg daher nicht im PATH. Das Backend sucht erst im PATH,
  dann in `%LOCALAPPDATA%\Microsoft\WinGet\Packages`.
- yt-dlp nutzt Deno für YouTube. Der Deno-Ordner wird dem Subprozess im PATH mitgegeben.

## Nachtrag

Das Backend nutzte zuerst FastAPI. Dessen Abhängigkeit pydantic_core wurde auf einem Laptop von der
Windows-App-Steuerung blockiert, deshalb läuft es jetzt direkt auf Starlette. Aus demselben Grund
läuft yt-dlp als Python-Paket in der `.venv` statt als `yt-dlp.exe` von WinGet.

## Ansätze

| Ansatz | Bewertung |
|---|---|
| **Job im Hintergrund, Browser fragt den Status jede Sekunde ab** (Vorschlag) | Einfach, robust, übersteht ein Neuladen der Seite |
| Server-Sent Events für den Fortschritt | Etwas flüssiger, aber mehr Code für Verbindungsabbrüche |
| yt-dlp direkt in den Browser streamen | Kein Ordner `downloads/`, kein verlässliches Zusammenführen von Bild und Ton |

## Aufbau

```
app/main.py        Routen, Host-/Origin-Prüfung, Fehlerantworten
app/validation.py  URL-Prüfung
app/errors.py      Fehlercodes und deutsche Meldungen
app/process.py     startet und beendet Subprozesse
app/tools.py       findet yt-dlp, ffmpeg, Deno
app/ytdlp.py       baut Argumente, liest Metadaten, übersetzt Fehler
app/jobs.py        Download-Jobs, Fortschritt, Abbruch
static/            index.html, style.css, app.js
tests/             pytest, ohne Internet
downloads/         fertige Dateien
requirements.txt, requirements-dev.txt, .gitignore
```

## Schnittstelle

| Route | Zweck |
|---|---|
| `GET /` | Oberfläche |
| `POST /api/info` `{url}` | Titel, Kanal, Dauer, Thumbnail, verfügbare Höhen, Ton vorhanden |
| `POST /api/downloads` `{url, kind: "mp4"\|"mp3", height?}` | startet einen Job, liefert die ID |
| `GET /api/downloads/{id}` | Status, Prozent, Tempo, Restzeit, Fehler, Dateiname |
| `DELETE /api/downloads/{id}` | bricht einen laufenden Job ab |
| `GET /api/downloads/{id}/file` | liefert die fertige Datei als Anhang |

Fehler kommen immer als `{"error": {"code", "message"}}` mit deutscher Meldung.

## Festlegungen

**Formate**
- MP4: angeboten werden nur Höhen, die es für das Video gibt. H.264/AAC wird bevorzugt, weil es überall
  läuft. Gibt es eine Höhe nur in VP9/AV1, wird dieses Format in MP4 verpackt, nicht neu kodiert.
- MP3: bester Ton, mit ffmpeg in VBR-Qualität 0 umgewandelt.

**yt-dlp-Aufruf**
- Immer mit `--ignore-config`, `--no-playlist`, `--ffmpeg-location` und `--` vor der URL.
- Metadaten über `--dump-single-json`, Zeitlimit 60 Sekunden.
- Fortschritt über `--newline` und `--progress-template`, Endpfad über `--print after_move:filepath`.
- Höchstens 2 Downloads gleichzeitig, weitere warten.
- Abbruch beendet den ganzen Prozessbaum, damit kein ffmpeg weiterläuft.

**Dateien**
- Jeder Job arbeitet in `downloads/.tmp/<id>/`. Erst die fertige Datei wandert nach `downloads/`.
- Name: `Titel [Video-ID].mp4`. Die App bereinigt und kürzt ihn selbst statt über `--windows-filenames`,
  damit auch Zwischendateien unter der 260-Zeichen-Grenze von Windows bleiben. Bei gleichem Namen
  wird eine Nummer angehängt, nichts wird überschrieben.

**Sicherheit**
- URL: nur `http`/`https`, höchstens 2048 Zeichen, mit Hostname, ohne Zugangsdaten, Steuer- oder
  Leerzeichen. `localhost` und Hosts, die auf private IP-Adressen auflösen, werden abgelehnt.
  Restrisiko: Weiterleitungen innerhalb von yt-dlp prüft die App nicht.
- Pfade: Die Auslieferung nimmt nur eine Job-ID (UUID) an und prüft den aufgelösten Pfad gegen
  `downloads/`.
- Host-Header nur `127.0.0.1`/`localhost`, fremde `Origin` abgelehnt. So kann keine andere Webseite im
  Browser Downloads auslösen.
- Das Thumbnail lädt der Browser direkt vom Anbieter, nur über `https` und ohne Referrer.

**Fehlermeldungen**
- Eigene Texte für: nicht unterstützte Seite, privat, Anmeldung oder Altersfreigabe nötig, regional
  gesperrt, nicht verfügbar, Livestream, DRM, Netzwerkfehler, Zeitüberschreitung, zu viele Anfragen,
  Speicher voll, yt-dlp oder ffmpeg fehlt.
- Alles andere: allgemeine Meldung mit der gekürzten Originalzeile zum Aufklappen.

## Oberfläche

```
┌──────────────────────────────────────────────┐
│  Video-Downloader                            │
│  [ https://…                    ] [ Prüfen ] │
│ ┌──────────┐  Titel des Videos               │
│ │ Thumbnail│  Kanal · 12:34                  │
│ └──────────┘                                 │
│  ( MP4 | MP3 )   Qualität [ 1080p ▾ ]        │
│  [ Download starten ]                        │
│  ▓▓▓▓▓▓▓▓░░░░░░  58 % · 4,2 MB/s · 0:12      │
│  Fertig: Titel.mp4   [ Datei speichern ]     │
└──────────────────────────────────────────────┘
```

Eine Spalte, dunkel, auch auf schmalen Fenstern nutzbar, per Tastatur bedienbar, Status für
Screenreader angesagt.

## Aufgaben

Bei Backend-Aufgaben entsteht der Test zuerst.

1. **Grundgerüst:** `.venv`, Requirements, `.gitignore`, `GET /`.
   Fertig, wenn der Server startet und die Seite lädt.
2. **Werkzeugsuche:** PATH, dann WinGet-Ordner, sonst verständlicher Fehler.
   Fertig, wenn yt-dlp und ffmpeg auch ohne PATH-Eintrag gefunden werden.
3. **URL-Prüfung:** Tests für `file://`, `-`-Präfix, Zugangsdaten, `localhost`, private IPv4/IPv6, Überlänge.
4. **Metadaten:** Argumente, Auswertung der Formate, Fehlerübersetzung, `POST /api/info`.
5. **Jobs:** Start, Warteschlange, Fortschritt, Abbruch, Aufräumen, Statusrouten.
6. **Auslieferung:** Datei-Route; Tests für `..`, kodierte Pfade, unbekannte ID, unfertigen Job, Host/Origin.
7. **Oberfläche:** Ablauf wie oben, samt Lade-, Fehler- und Abbruchzustand.
8. **Prüfung mit echtem yt-dlp:** MP4 und MP3 je einmal laden, mit ffprobe kontrollieren; dazu ungültige
   URL, nicht unterstützte Seite und Abbruch im Browser durchspielen.
