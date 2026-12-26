"""Fehler mit Code und deutscher Meldung für die Oberfläche."""

MESSAGES = {
    # Eingabe
    "invalid_url": (422, "Das ist keine gültige Adresse. Sie muss mit http:// oder https:// beginnen."),
    "host_not_found": (422, "Diese Webseite wurde nicht gefunden. Prüfe die Adresse und deine Internetverbindung."),
    "bad_request": (422, "Die Anfrage ist unvollständig oder ungültig."),
    "forbidden": (403, "Diese Anfrage ist nicht erlaubt."),
    # Werkzeuge
    "ytdlp_missing": (503, "yt-dlp wurde nicht gefunden. Doppelklicke noch einmal auf „einrichten“."),
    "ffmpeg_missing": (503, "ffmpeg wurde nicht gefunden. Doppelklicke noch einmal auf „einrichten“."),
    "blocked": (503, "Windows blockiert ein benötigtes Programm (App-Steuerung oder Virenschutz)."),
    # yt-dlp
    "unsupported": (422, "Diese Seite wird nicht unterstützt oder zeigt kein Video. Falls man sich dort anmelden muss: unten „Bei einer Webseite anmelden“ nutzen."),
    "no_media": (422, "Auf dieser Seite wurde auch im Browser kein Video gefunden. Startet es nicht von selbst, prüfe noch einmal und klicke im Browserfenster auf Abspielen."),
    "private": (422, "Dieses Video ist privat."),
    "login_required": (422, "Für dieses Video ist eine Anmeldung nötig. Nutze unten „Bei einer Webseite anmelden“ und prüfe die Adresse danach noch einmal."),
    "geo_blocked": (422, "Dieses Video ist in deiner Region gesperrt."),
    "unavailable": (422, "Dieses Video ist nicht verfügbar. Vielleicht wurde es gelöscht."),
    "livestream": (422, "Dieser Livestream läuft gerade nicht."),
    "is_live": (422, "Dieses Video läuft gerade live. Prüfe seine Adresse einzeln, um es aufzunehmen."),
    "upcoming": (422, "Dieser Livestream hat noch nicht begonnen."),
    "playlist": (422, "In dieser Playlist wurden keine ladbaren Videos gefunden."),
    "drm": (422, "Dieses Video ist kopiergeschützt (DRM) und kann nicht geladen werden."),
    "no_formats": (422, "Für dieses Video gibt es keine ladbaren Formate."),
    "format_unavailable": (422, "Diese Qualität ist nicht mehr verfügbar. Prüfe die Adresse noch einmal."),
    "rate_limited": (502, "Die Seite blockt gerade zu viele Anfragen. Versuche es später noch einmal."),
    "network": (502, "Netzwerkfehler. Prüfe deine Internetverbindung."),
    "timeout": (504, "Die Seite hat zu lange nicht geantwortet. Versuche es noch einmal."),
    "disk_full": (507, "Auf dem Laufwerk ist kein Speicherplatz mehr frei."),
    "convert": (500, "Die Datei konnte nicht zusammengefügt oder umgewandelt werden."),
    "unknown": (502, "yt-dlp konnte dieses Video nicht laden. Oft hilft ein Update: noch einmal „einrichten“ doppelklicken."),
    # Anmeldung
    "login_open": (409, "Es ist schon ein Anmeldefenster offen. Schließe es zuerst."),
    "login_empty": (422, "Es wurde keine Anmeldung gefunden. Melde dich im Fenster an, bevor du es schließt."),
    "browser_missing": (503, "Für die Anmeldung wird Microsoft Edge oder Google Chrome gebraucht."),
    "browser_failed": (503, "Das Anmeldefenster konnte nicht geöffnet werden. Versuche es noch einmal."),
    # Jobs
    "recording_empty": (422, "Es wurde noch nichts aufgenommen."),
    "job_not_found": (404, "Dieser Download ist nicht bekannt."),
    "not_ready": (409, "Dieser Download ist noch nicht fertig."),
    "file_missing": (404, "Die Datei ist nicht mehr vorhanden."),
    "save_failed": (500, "Die Datei konnte nicht im Ordner downloads gespeichert werden."),
    "not_found": (404, "Nicht gefunden."),
    "internal": (500, "Unerwarteter Fehler in der App."),
}


class AppError(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.code = code
        self.status, self.message = MESSAGES[code]
        self.detail = detail
        # Nur fürs Protokoll: Rückgabewert und vollständige Ausgabe des Programms.
        self.exit_code: int | None = None
        self.output = ""

    def as_dict(self) -> dict:
        data = {"code": self.code, "message": self.message}
        if self.detail:
            data["detail"] = self.detail
        return data
