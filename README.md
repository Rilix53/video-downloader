# Video-Downloader

Videos von YouTube und vielen anderen Seiten als MP4 oder MP3 speichern. Läuft nur auf deinem eigenen Windows-PC.

## Einmal einrichten

1. Oben auf dieser Seite auf **Code** und dann auf **Download ZIP** klicken.
2. Rechtsklick auf die ZIP-Datei, **Alle extrahieren** wählen und als Ziel `C:\Video-Downloader` eintragen.
3. Den entpackten Ordner öffnen und **einrichten** doppelklicken. Das dauert ein paar Minuten.

Zeigt Windows „Der Computer wurde durch Windows geschützt“, auf **Weitere Informationen** und dann auf
**Trotzdem ausführen** klicken. Die Meldung kommt, weil die Datei aus dem Internet stammt.

Die Einrichtung installiert fehlende Programme über den Windows-Paketmanager: Python, yt-dlp, ffmpeg und Deno.
Den jeweiligen Lizenzbedingungen wird dabei automatisch zugestimmt.

## Benutzen

1. **Video-Downloader starten** doppelklicken. Der Browser öffnet sich von selbst.
2. Adresse des Videos einfügen, **Prüfen** klicken, Format wählen, **Download starten**.
3. Zum Beenden das schwarze Fenster schließen.

Die Videos liegen im Ordner `downloads`.

## Videos hinter einer Anmeldung

1. **Bei einer Webseite anmelden** aufklappen, die Adresse der Webseite einfügen, **Anmeldefenster öffnen** klicken.
2. Im neuen Browserfenster anmelden und das Fenster danach schließen.
3. Oben die Adresse des Videos einfügen und wie gewohnt herunterladen.

- Dein Passwort sieht die App nicht. Die Anmeldung liegt nur auf deinem PC im Ordner `logins`. Gib diesen Ordner
  niemandem weiter, sonst kann sich die Person als du ausgeben. **Abmelden** löscht die Anmeldung aus der App.
- Es klappt nicht bei jeder Seite, zum Beispiel nicht bei kopiergeschützten Videos (DRM).

## Wenn etwas nicht klappt

- **Downloads gehen plötzlich nicht mehr:** noch einmal **einrichten** doppelklicken. Das aktualisiert yt-dlp.
- **Ordner verschoben und nichts startet:** ebenfalls **einrichten** doppelklicken.

Lade nur Videos herunter, für die du die Erlaubnis hast.
