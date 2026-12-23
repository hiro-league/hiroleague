"""A small web on this computer: a server whose pages the tests write, and names that lead to it. Nothing beyond this
computer is reached."""

from __future__ import annotations

import gzip
import ipaddress
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from hirocli.services.web import fetch, guard

PUBLIC = "93.184.215.14"


@dataclass
class Answer:
    body: bytes = b""
    status: int = 200
    kind: str = "text/html; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class Web:
    """``pages``: what each path answers; ``leads``: where each name leads; ``asked``: (host, path) of each request."""

    port: int
    pages: dict[str, Answer] = field(default_factory=dict)
    leads: dict[str, list[str]] = field(default_factory=dict)
    asked: list[tuple[str, str]] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)

    def page(self, path: str, body: str = "", **answer: object) -> None:
        self.pages[path] = Answer(body=body.encode(), **answer)  # type: ignore[arg-type]

    def packed(self, path: str, body: bytes) -> None:
        self.pages[path] = Answer(body=gzip.compress(body), headers={"Content-Encoding": "gzip"})

    def redirect(self, path: str, to: str, status: int = 302) -> None:
        self.pages[path] = Answer(status=status, headers={"Location": to})


class _ToHere(httpx.AsyncBaseTransport):
    """Every connection goes to the test's server, whatever public address was checked."""

    def __init__(self, port: int) -> None:
        self._port = port
        self._inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert guard.is_public(ipaddress.ip_address(request.url.host))  # a number, already checked
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        request.extensions.pop("sni_hostname", None)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _handler(web: Callable[[], Web]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            here = web()
            here.asked.append((self.headers["Host"], self.path))
            here.headers.append({k.lower(): v for k, v in self.headers.items()})
            answer = here.pages.get(self.path, Answer(status=404))
            self.send_response(answer.status)
            self.send_header("Content-Type", answer.kind)
            self.send_header("Content-Length", str(len(answer.body)))
            for name, value in answer.headers.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(answer.body)
            except OSError:  # the reader stopped at its size limit
                self.close_connection = True

        def log_message(self, *_: object) -> None:
            return

    return Handler


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Iterator[Web]:
    holder: list[Web] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(lambda: holder[0]))
    here = Web(port=server.server_address[1])
    holder.append(here)
    serving = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    serving.start()

    async def look_up(host: str, _port: int) -> list[guard.Ip]:
        try:
            return [ipaddress.ip_address(host.split("%")[0])]
        except ValueError:
            return [ipaddress.ip_address(a) for a in here.leads.get(host, [PUBLIC])]

    monkeypatch.setattr(guard, "look_up", look_up)
    monkeypatch.setattr(guard, "own_networks", lambda: [])
    monkeypatch.setattr(fetch, "_transport", lambda: _ToHere(here.port))
    yield here
    server.shutdown()
    server.server_close()
    serving.join()
