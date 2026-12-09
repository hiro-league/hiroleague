"""Knowledge ingest job ownership tokens for crash recovery."""

from __future__ import annotations

import os
import socket
import uuid

from hiro_commons.process import is_running

_BOOT_UUID = uuid.uuid4().hex[:8]


def current_owner_token() -> str:
    """Return a token identifying this process boot for ingest job ownership."""
    return f"{socket.gethostname()}:{os.getpid()}:{_BOOT_UUID}"


def is_owner_token_alive(token: str | None) -> bool:
    """Return True when ``token`` refers to a live process on this host."""
    if not token:
        return False
    parts = token.split(":", 2)
    if len(parts) != 3:
        return False
    host, pid_str, _boot = parts
    if host != socket.gethostname():
        # Local workspace files are single-host; treat foreign hosts as not live here.
        return False
    try:
        pid = int(pid_str)
    except ValueError:
        return False
    # A fix (Ground B): os.kill(pid, 0) is CTRL_C_EVENT on Windows, so checking an owner sent a Ctrl-C to its console
    return is_running(pid)
