"""Protokoll in logs/app.log: hält fest, warum ein Download technisch gescheitert ist."""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .errors import AppError

log = logging.getLogger("app")


@contextmanager
def logging_to(file: Path) -> Iterator[None]:
    """Schreibt alles ins Protokoll, Warnungen und Fehler zusätzlich ins schwarze Fenster."""
    file.parent.mkdir(parents=True, exist_ok=True)
    to_file = RotatingFileHandler(file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    to_window = logging.StreamHandler()
    to_window.setLevel(logging.WARNING)
    for handler in (to_file, to_window):
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        yield
    finally:
        for handler in (to_file, to_window):
            log.removeHandler(handler)
            handler.close()


def hide_credentials(text: str) -> str:
    """Entfernt Zugangsdaten aus Adressen wie https://name:passwort@seite.de."""
    return re.sub(r"(https?://)[^/\s@]*@", r"\1", text, flags=re.IGNORECASE)


def log_failure(action: str, url: str, error: AppError) -> None:
    facts = [error.code]
    if error.exit_code is not None:
        facts.append(f"Exit-Code {error.exit_code}")
    status = re.findall(r"HTTP Error (\d{3})", error.output)
    if status:
        facts.append(f"HTTP {status[-1]}")
    lines = [f"{action} fehlgeschlagen ({', '.join(facts)}): {error.message}", f"Adresse: {url}"]
    lines += (error.output or error.detail or "").strip().splitlines()
    log.error("%s", hide_credentials("\n    ".join(lines)))
