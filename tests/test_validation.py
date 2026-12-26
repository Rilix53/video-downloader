import pytest

from app.errors import AppError
from app.validation import validate_url


def test_trims_surrounding_spaces():
    assert validate_url("  https://example.com/watch?v=1&t=2 ") == "https://example.com/watch?v=1&t=2"


@pytest.mark.parametrize("url", [
    "http://example.com", "HTTPS://Example.com/a", "https://user:pw@example.com/v.mp4", "http://localhost:9000/v.mp4",
    "http://192.168.178.1/v.mp4", "http://[::1]/v", "https://www.fomf.de/kurs", "https://gibt-es-nicht.example/",
    "https://例え.jp/", "https://example.com/?signatur=" + "a" * 5000,
])
def test_accepts_every_well_formed_web_address(url):
    assert validate_url(url) == url


@pytest.mark.parametrize("url", [
    "", "   ", "example.com/video", "file:///C:/Windows/win.ini", "ftp://example.com/a",
    "javascript:alert(1)", "--exec=calc", "-U", "https://", "https:///pfad", "https://example.com/a b",
    "https://example.com/a\nb", "https://example.com/\x00", "https://example.com\\@evil.test/",
    "https://example.com:99999/", "https://example.com/" + "a" * 30000,
])
def test_rejects_malformed_urls(url):
    with pytest.raises(AppError) as e:
        validate_url(url)
    assert e.value.code == "invalid_url"
    assert e.value.status == 422
