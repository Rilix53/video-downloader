"""Prüft vom Nutzer eingegebene Adressen."""

import ipaddress
import re
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

from .errors import AppError

MAX_LENGTH = 2048


def resolve_host(host: str) -> list[str]:
    return [entry[4][0] for entry in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def validate_url(url: str, resolve: Callable[[str], list[str]] = resolve_host) -> str:
    url = url.strip(" \t\r\n")
    # Backslash ablehnen: Parser sind sich uneinig, wo dort der Hostname endet.
    if not url or len(url) > MAX_LENGTH or re.search(r"[\s\x00-\x1f\x7f\\]", url):
        raise AppError("invalid_url")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        parts.port  # löst bei ungültigem Port ValueError aus
    except ValueError:
        raise AppError("invalid_url") from None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        raise AppError("invalid_url")
    if host == "localhost" or host.endswith(".localhost"):
        raise AppError("private_host")
    try:
        addresses = resolve(host)
    except (OSError, UnicodeError):
        raise AppError("host_not_found") from None
    if not addresses:
        raise AppError("host_not_found")
    if not all(_is_public(address) for address in addresses):
        raise AppError("private_host")
    return url
