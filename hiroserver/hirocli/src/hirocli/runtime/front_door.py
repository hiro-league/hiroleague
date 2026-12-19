"""The one client for the front door: Caddy's admin API (docs/site-names-design.md).

The core only ever loads Caddy's whole configuration (``POST /load``, in Caddy's JSON): no file, no reload command. Caddy
keeps what it loaded in its own autosave and brings it back after a restart (``caddy run --resume``), so the front
door serves through every core restart and deploy. Where the API listens comes from the core's service
(``HIRO_FRONT_DOOR``, set by ``hiro service install``); a core without it, a dev core or one whose machine has no
front door yet, never touches any Caddy.

The API listens on a unix socket on every system, which only Caddy's and the core's accounts may open; the core
reaches it with the standard library's HTTP client over ``runtime/unix_socket.py`` (Python on Windows has no unix
sockets of its own), in a thread.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import sys
import time

from hiro_commons.log import Logger

from ..domain.front_door import (
    ENV_FRONT_DOOR,
    ENV_FRONT_DOOR_HTTPS,
    AdminAddress,
    FrontDoorAddressError,
    parse_admin,
)
from . import unix_socket

log = Logger.get("FRONT_DOOR")

LOAD_TIMEOUT_S = 15.0  # Caddy applies a load at once; it only waits for its old servers to let go of their ports
SLOW_S = 3.0
# Where the front door listens when not port 80 on every address (`bind:port`): an environment on the PC, where a
# person can't give the port away; never set on a real install.
ENV_FRONT_DOOR_LISTEN = "HIRO_FRONT_DOOR_LISTEN"


# And the port it answers https on there (443 when not set)
ENV_FRONT_DOOR_HTTPS_PORT = "HIRO_FRONT_DOOR_HTTPS_PORT"

NO_HTTPS_RULE = ("Windows keeps port 443 closed to your home network: Hiro was installed before it had https. Run "
                 "hiro service install once more, as an administrator, then turn https on.")


class FrontDoorError(RuntimeError):
    """Caddy didn't take the configuration; the message is for people (Caddy keeps what it had)."""


class FrontDoorRefused(FrontDoorError):
    """Caddy answered, and refused this configuration (another one may be taken); ``reason`` is Caddy's own words."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"The front door (Caddy) refused the names: {reason}")
        self.reason = reason


class _SocketConnection(http.client.HTTPConnection):
    """HTTP/1.1 over a unix socket: the host is a name only (Caddy checks no Host on a socket)."""

    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = unix_socket.connect(self._path, self.timeout)


class FrontDoor:
    """Caddy's admin API, over its unix socket."""

    def __init__(self, admin: AdminAddress, *, http_port: int = 80, bind: str = "", https_port: int = 443,
                 https_note: str = "") -> None:
        self.admin = admin
        self.http_port = http_port
        self.bind = bind
        self.https_port = https_port
        self.https_note = https_note  # why the house can't reach https here, in words ("": it can)

    def _post(self, path: str, body: bytes, content_type: str) -> tuple[int, bytes]:
        """One call to the admin API (blocking: run in a thread); (status, body)."""
        connection = _SocketConnection(self.admin.socket, LOAD_TIMEOUT_S)
        try:
            connection.request("POST", path, body=body, headers={"Content-Type": content_type})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def _away(self, exc: Exception) -> FrontDoorError:
        return FrontDoorError(
            f"The front door (Caddy) isn't answering on {self.admin.caddy}: is its service running? "
            f"({type(exc).__name__})"
        )

    async def load(self, config: str) -> None:
        """Make ``config`` (Caddy's JSON) its whole configuration; raises FrontDoorError with Caddy's reason."""
        started = time.monotonic()
        status, body = 0, b""
        for attempt in (1, 2):
            try:
                status, body = await asyncio.to_thread(self._post, "/load", config.encode("utf-8"),
                                                       "application/json")
                break
            except ConnectionError as exc:
                # Caddy restarts its admin API at each load, and on Windows (2.11.9, Dec 2026) the next connection
                # can land on the old listener, which drops it unanswered; the one after is answered. A load is the
                # whole configuration, so sending it again changes nothing else.
                if attempt == 2:
                    raise self._away(exc) from exc
                log.debug("Front door — Caddy dropped the call while its admin API restarted; sent again",
                          error=type(exc).__name__)
            except (OSError, http.client.HTTPException) as exc:
                raise self._away(exc) from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if status >= 300:
            raise FrontDoorRefused(_reason(status, body))
        if elapsed_ms > SLOW_S * 1000:
            log.warning(f"⚠️ Front door — Caddy was slow to take the names: {elapsed_ms} ms", elapsed_ms=elapsed_ms)
        else:
            log.debug("Front door — Caddy took the names", elapsed_ms=elapsed_ms)


def _reason(status: int, body: bytes) -> str:
    """Caddy's own words for a refusal (``{"error": "..."}``), cut short."""
    text = body.decode("utf-8", errors="replace")
    try:
        answer = json.loads(text)
        said = str(answer.get("error") or "") if isinstance(answer, dict) else text
    except ValueError:
        said = text
    if "PRIVATE KEY" in said:  # the configuration holds each name's key: never in a log line or an answer
        return f"status {status}"
    return (said.strip() or f"status {status}")[:400]


def from_environment() -> tuple[FrontDoor | None, str]:
    """The front door this core drives, from its service's environment; (None, why) when it drives none."""
    text = os.environ.get(ENV_FRONT_DOOR, "").strip()
    if not text:
        return None, ("This machine has no front door yet: `hiro service install` sets it up. The name is kept, and "
                      "proxied once it is.")
    try:
        admin = parse_admin(text)
    except FrontDoorAddressError as exc:
        return None, str(exc)
    port, bind = 80, ""
    listen = os.environ.get(ENV_FRONT_DOOR_LISTEN, "").strip()
    if listen:
        host, _, port_text = listen.rpartition(":")
        if port_text.isdigit():
            port, bind = int(port_text), host
    https_text = os.environ.get(ENV_FRONT_DOOR_HTTPS_PORT, "").strip()
    closed = sys.platform == "win32" and not listen and not os.environ.get(ENV_FRONT_DOOR_HTTPS, "").strip()
    return FrontDoor(admin, http_port=port, bind=bind, https_port=int(https_text) if https_text.isdigit() else 443,
                     https_note=NO_HTTPS_RULE if closed else ""), ""
