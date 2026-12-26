"""Öffnet Edge oder Chrome mit einem leeren Wegwerf-Profil und liest die Cookies aus.

Die Verbindung läuft über das DevTools-Protokoll des Browsers (WebSocket auf 127.0.0.1). Der kleine
WebSocket-Client steht hier selbst, weil verbreitete Pakete dafür kompilierte Teile mitbringen.
"""

import base64
import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path

from .errors import AppError
from .process import kill_tree

START_TIMEOUT = 20
MAX_MESSAGE = 64 * 1024 * 1024


def find_browser() -> Path | None:
    folders = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for relative in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for folder in folders:
            if folder and (path := Path(folder) / relative).is_file():
                return path
    return None


class _WebSocket:
    def __init__(self, port: int, path: str):
        self._socket = socket.create_connection(("127.0.0.1", port), timeout=10)
        self._buffer = b""
        key = base64.b64encode(os.urandom(16)).decode()
        self._socket.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                              f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                              "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        while b"\r\n\r\n" not in self._buffer:
            self._fill()
        head, self._buffer = self._buffer.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("Der Browser hat die Verbindung abgelehnt")

    def _fill(self) -> None:
        data = self._socket.recv(65536)
        if not data:
            raise ConnectionError("Der Browser wurde geschlossen")
        self._buffer += data

    def _read(self, size: int) -> bytes:
        while len(self._buffer) < size:
            self._fill()
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data

    def _send(self, opcode: int, data: bytes) -> None:
        if len(data) < 126:
            head = bytes([0x80 | opcode, 0x80 | len(data)])
        elif len(data) < 65536:
            head = bytes([0x80 | opcode, 0x80 | 126]) + struct.pack("!H", len(data))
        else:
            head = bytes([0x80 | opcode, 0x80 | 127]) + struct.pack("!Q", len(data))
        mask = os.urandom(4)
        self._socket.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def send(self, text: str) -> None:
        self._send(1, text.encode())

    def receive(self) -> str:
        message = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                size, = struct.unpack("!H", self._read(2))
            elif size == 127:
                size, = struct.unpack("!Q", self._read(8))
            if size + len(message) > MAX_MESSAGE:
                raise ConnectionError("Antwort des Browsers ist zu groß")
            data, opcode = self._read(size), first & 0x0F
            if opcode == 8:
                raise ConnectionError("Der Browser wurde geschlossen")
            if opcode == 9:
                self._send(10, data)
            elif opcode in (0, 1, 2):
                message += data
                if first & 0x80:
                    return message.decode("utf-8", "replace")

    def close(self) -> None:
        self._socket.close()


class Browser:
    """Ein sichtbares Browserfenster. Nach dem Schließen melden alle Aufrufe OSError."""

    def __init__(self, profile: Path, url: str):
        program = find_browser()
        if program is None:
            raise AppError("browser_missing")
        try:
            self._process = subprocess.Popen(
                [str(program), f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run",
                 "--no-default-browser-check", "--disable-sync", "--disable-background-mode",
                 "--disable-features=msImplicitSignin", "--new-window", url],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            raise AppError("blocked", f"{program.name}: {error}") from None
        self._last_id = 0
        try:
            self._connection = self._connect(profile / "DevToolsActivePort")
        except (OSError, ValueError) as error:
            kill_tree(self._process)
            raise AppError("browser_failed", str(error)) from None

    @staticmethod
    def _connect(port_file: Path) -> _WebSocket:
        end = time.monotonic() + START_TIMEOUT
        while True:
            try:
                port, path = port_file.read_text().split()
                return _WebSocket(int(port), path)
            except (OSError, ValueError):
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)

    def _call(self, method: str) -> dict:
        self._last_id += 1
        self._connection.send(json.dumps({"id": self._last_id, "method": method}))
        while True:
            answer = json.loads(self._connection.receive())
            if answer.get("id") == self._last_id:
                if "error" in answer:
                    raise OSError(answer["error"].get("message"))
                return answer["result"]

    def cookies(self) -> list[dict]:
        return self._call("Storage.getCookies")["cookies"]

    def has_window(self) -> bool:
        return any(target["type"] == "page" for target in self._call("Target.getTargets")["targetInfos"])

    def close(self) -> None:
        try:
            self._call("Browser.close")
        except (OSError, ValueError):
            pass  # schon geschlossen
        self._connection.close()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            kill_tree(self._process)
