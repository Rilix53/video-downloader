"""Prüft nur, ob eine Eingabe technisch eine http(s)-Adresse ist. Welche Seite es ist, spielt keine Rolle."""

import re
from urllib.parse import urlsplit

from .errors import AppError

MAX_LENGTH = 30_000  # Windows erlaubt höchstens 32767 Zeichen pro Programmaufruf


def validate_url(url: str) -> str:
    url = url.strip(" \t\r\n")
    if len(url) > MAX_LENGTH or re.search(r"[\s\x00-\x1f\x7f\\]", url):  # in Adressen nicht erlaubte Zeichen
        raise AppError("invalid_url")
    try:
        parts = urlsplit(url)
        parts.port  # löst bei ungültigem Port ValueError aus
    except ValueError:
        raise AppError("invalid_url") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise AppError("invalid_url")
    return url
