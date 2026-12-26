import socket

import pytest

from app.errors import AppError
from app.validation import validate_url


def resolver(*ips):
    return lambda host: list(ips)


PUBLIC = resolver("93.184.216.34")


def test_accepts_and_trims_public_url():
    assert validate_url("  https://example.com/watch?v=1&t=2 ", PUBLIC) == "https://example.com/watch?v=1&t=2"


@pytest.mark.parametrize("url", [
    "", "   ", "example.com/video", "file:///C:/Windows/win.ini", "ftp://example.com/a",
    "javascript:alert(1)", "--exec=calc", "-U", "https://", "https:///pfad",
    "https://user:pw@example.com/", "https://user@example.com/", "https://example.com/a b",
    "https://example.com/a\nb", "https://example.com/\x00", "https://example.com\\@evil.test/",
    "https://example.com:99999/", "https://example.com/" + "a" * 2048,
])
def test_rejects_malformed_urls(url):
    with pytest.raises(AppError) as e:
        validate_url(url, PUBLIC)
    assert e.value.code == "invalid_url"
    assert e.value.status == 422


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.178.1", "169.254.169.254", "0.0.0.0",
    "100.64.0.1", "224.0.0.1", "::1", "fe80::1", "fe80::1%4", "fd00::1", "::ffff:127.0.0.1",
])
def test_rejects_hosts_resolving_to_non_public_addresses(ip):
    with pytest.raises(AppError) as e:
        validate_url("https://harmlos.example/", resolver("93.184.216.34", ip))
    assert e.value.code == "private_host"


@pytest.mark.parametrize("url", ["http://localhost/", "http://LOCALHOST./x", "http://a.localhost/"])
def test_rejects_localhost_by_name(url):
    with pytest.raises(AppError) as e:
        validate_url(url, PUBLIC)
    assert e.value.code == "private_host"


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://[::1]/", "http://2130706433/", "http://192.168.1.1:80/"])
def test_rejects_literal_private_addresses_with_real_resolver(url):
    with pytest.raises(AppError) as e:
        validate_url(url)
    assert e.value.code in {"private_host", "host_not_found"}


def test_unknown_host_is_reported():
    def fail(host):
        raise socket.gaierror()
    with pytest.raises(AppError) as e:
        validate_url("https://gibtsnicht.example/", fail)
    assert e.value.code == "host_not_found"
