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

## Ganze Playlists

1. Adresse der Playlist oder des Kanals einfügen und **Prüfen** klicken. Bei einem Video aus einer Playlist erscheint
   der Knopf **Ganze Playlist anzeigen**.
2. Nicht gewünschte Videos abwählen, Format und Qualität wählen, laden. Zwei Videos laufen gleichzeitig, der Rest wartet.

Auf Wunsch bekommen die Dateien die Nummer aus der Playlist vorangestellt. Angezeigt werden höchstens 500 Videos.

## Livestreams aufnehmen

1. Adresse des Livestreams einfügen, **Prüfen** und **Aufnahme starten** klicken. Aufgenommen wird ab diesem Moment.
2. **Aufnahme beenden** speichert das bisher Aufgenommene. Endet der Stream, wird von selbst gespeichert.

- Angekündigte Streams lassen sich mit **Aufnahme vormerken** einplanen. Nach einem Neustart der App neu vormerken.
- Die App muss geöffnet bleiben, und der PC darf nicht in den Energiesparmodus gehen.
- Wird das Fenster mitten in einer Aufnahme geschlossen, rettet die App das Aufgenommene beim nächsten Start.
- Schon beendete Streams lädst du wie ein normales Video.

## Unbekannte Webseiten

Kennt yt-dlp eine Seite nicht, öffnet die App sie kurz in Edge oder Chrome und sucht dort höchstens 20 Sekunden nach
der Videoadresse. Startet das Video nicht von selbst, klicke im Fenster auf Abspielen. Danach schließt es sich.
Eingebettete Vimeo-Videos werden dabei erkannt und mit Bild und Ton geladen.
Kopiergeschützte Videos (DRM) gehen auch so nicht.

## Videos hinter einer Anmeldung

1. **Bei einer Webseite anmelden** aufklappen, die Adresse der Webseite einfügen, **Anmeldefenster öffnen** klicken.
2. Im neuen Browserfenster anmelden und das Fenster danach schließen.
3. Oben die Adresse des Videos einfügen und wie gewohnt herunterladen.

- Dein Passwort sieht die App nicht. Die Anmeldung liegt nur auf deinem PC im Ordner `logins`. Gib diesen Ordner
  niemandem weiter, sonst kann sich die Person als du ausgeben. **Abmelden** löscht die Anmeldung aus der App.
- Es klappt nicht bei jeder Seite, zum Beispiel nicht bei kopiergeschützten Videos (DRM).

## Wenn etwas nicht klappt

- **Grund nachsehen:** unten auf der Seite **Fehlerprotokoll öffnen** klicken. Dort stehen HTTP-Status und die genaue
  Meldung von yt-dlp. Es enthält auch die Adressen deiner Videos. Die Datei liegt in `logs\app.log`.
- **Downloads gehen plötzlich nicht mehr:** noch einmal **einrichten** doppelklicken. Das aktualisiert yt-dlp.
- **Ordner verschoben und nichts startet:** ebenfalls **einrichten** doppelklicken.

Lade nur Videos herunter, für die du die Erlaubnis hast.
