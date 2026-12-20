"""A fake front door: a small real server speaking Caddy's admin API on a unix socket, for the names the core serves
(test_site_names.py) and https on them (test_https_names.py); and reading a configuration it was given."""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler
from typing import Any

from hirocli.runtime import unix_socket


def routes(server: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """A server's routes by the name they match ("" for any other name): each one's inner routes, or its handlers."""
    found = {}
    for route in server["routes"]:
        name = route["match"][0]["host"][0] if "match" in route else ""
        first = route["handle"][0]
        found[name] = first["routes"] if first["handler"] == "subroute" else route["handle"]
    return found


def goes_to(server: dict[str, Any], name: str) -> str:
    """Where a name is sent: its first inner route's upstream."""
    return routes(server)[name][0]["handle"][0]["upstreams"][0]["dial"]


def _listen(path: str) -> socket.socket:
    """A listening unix socket at ``path``; on Windows bound through Winsock (Python has no AF_UNIX there)."""
    if sys.platform != "win32":
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
    else:
        server = socket.socket(unix_socket.AF_UNIX_WINDOWS, socket.SOCK_STREAM, 0)
        ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)  # type: ignore[attr-defined]
        ws2.bind.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int]
        address = unix_socket._SockaddrUn(unix_socket.AF_UNIX_WINDOWS, path.encode("utf-8"))
        if ws2.bind(server.fileno(), ctypes.byref(address), ctypes.sizeof(address)) != 0:
            raise OSError(ctypes.get_last_error(), f"bind {path}")  # type: ignore[attr-defined]
    server.listen(8)
    return server


def _accept(server: socket.socket) -> socket.socket:
    if sys.platform != "win32":
        return server.accept()[0]
    ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)  # type: ignore[attr-defined]
    ws2.accept.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    ws2.accept.restype = ctypes.c_size_t
    handle = ws2.accept(server.fileno(), None, None)
    if handle == ctypes.c_size_t(-1).value:  # INVALID_SOCKET: the server was closed
        raise OSError("closed")
    return socket.socket(fileno=handle)


class FakeCaddy:
    """A small real server speaking Caddy's admin API on a unix socket, as Caddy does on every system: POST /load
    answers 200, or 400 with Caddy's error shape. Its folder is a short one of its own: a socket's path is at most
    107 bytes, which a test's own folder can pass on Windows."""

    def __init__(self) -> None:
        self.loads: list[tuple[str, str]] = []
        self.loaded = threading.Event()  # set at each load: a test waits on it, never on a fixed time
        self.refuse = ""  # every load refused, with these words
        self.refuse_https = ""  # only a load that opens the https port
        self.drop = 0  # the next calls closed unanswered, as Caddy's old admin listener does after a load on Windows
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 — http.server's name
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
                fake.loads.append((self.headers.get("Content-Type") or "", body))
                fake.loaded.set()
                why = fake.refuse or (fake.refuse_https if '"https": {' in body else "")
                if why:
                    payload = json.dumps({"error": why}).encode()
                    self.send_response(400)
                else:
                    payload = b""
                    self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args: Any) -> None:
                pass

        self.folder = tempfile.mkdtemp(prefix="hc")
        path = os.path.join(self.folder, "a.sock").replace("\\", "/")
        self.address = f"unix/{path}"
        self.server = _listen(path)
        self._handler = Handler
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn = _accept(self.server)
            except OSError:
                return  # closed
            if self.drop:
                self.drop -= 1
                conn.close()
                continue
            try:
                self._handler(conn, ("caddy", 0), None)
                conn.shutdown(socket.SHUT_WR)  # a clean end: Windows resets a unix socket closed with data unread
                conn.settimeout(2)
                while conn.recv(1024):
                    pass
            except OSError:
                pass  # the client went first
            finally:
                conn.close()

    @property
    def servers(self) -> dict[str, Any]:
        """The servers of the last load, refused or not."""
        return json.loads(self.loads[-1][1])["apps"]["http"]["servers"]

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.server.shutdown(socket.SHUT_RDWR)  # wakes a blocked accept on Linux
        self.server.close()
        shutil.rmtree(self.folder, ignore_errors=True)
