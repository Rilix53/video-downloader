import http.server
import socket
import threading

import pytest

from app import __main__ as launch


@pytest.fixture
def serve():
    servers = []

    def start(body):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_port
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(launch.webbrowser, "open", urls.append)
    return urls


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_running_app_is_only_opened_in_browser(serve, opened):
    port = serve(b"<title>Video-Downloader</title>")
    assert launch.main(port) == 0
    assert opened == [f"http://127.0.0.1:{port}"]


def test_port_used_by_other_program_is_reported(serve, opened, capsys):
    port = serve(b"etwas anderes")
    assert launch.main(port) == 1
    assert opened == [] and str(port) in capsys.readouterr().out


def test_browser_opens_only_after_server_answers(opened, monkeypatch):
    port = free_port()
    seen = []
    monkeypatch.setattr(launch.webbrowser, "open", lambda url: seen.append(launch.probe(port)))

    def run(app, host, port, log_level):
        assert (app, host) == ("app.main:app", "127.0.0.1")
        assert seen == []
        body = b"<title>Video-Downloader</title>"
        with socket.create_server((host, port)) as s:
            while not seen:
                c, _ = s.accept()
                with c:
                    c.recv(4096)
                    c.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                launch.time.sleep(0.05)
    monkeypatch.setattr(launch.uvicorn, "run", run)
    assert launch.main(port) == 0
    assert seen == ["app"]
