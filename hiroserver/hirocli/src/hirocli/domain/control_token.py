"""The control port's token: what a caller of the core's control port shows to be let in.

The control port (``runtime/http_server.py``) runs tools, takes packages and stops the core. Its callers are the
``hiro`` command and the admin, and their trust has always been "this terminal can read the workspace folder": they
read the pid file and the config from it. The token makes that same trust checkable over the port: the core writes a
new random token into the workspace's ``run/`` folder at each start, a caller reads it and sends it as a bearer
token, and anything that can't read the folder (another account, an app on the machine, a web page) is refused.
It is no sign-in: no account, no password, nothing for a person to type.

- **One per start:** a restart writes a new token, and the old one is dead.
- **Readable by the core's account only** on Linux and macOS (mode 0600, as ``found_keys.py``); on Windows the file
  takes its folder's rights (a service's workspace is the service's, SYSTEM's and the administrators' alone).
"""

from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

from ..constants import CONTROL_TOKEN_FILENAME

# The header a caller sends it in: ``Authorization: Bearer <token>``.
AUTH_HEADER = "Authorization"
BEARER = "Bearer "


class ControlTokenError(Exception):
    """The token can't be read: words for the person at the terminal."""


def token_path(workspace_path: Path) -> Path:
    return workspace_path / CONTROL_TOKEN_FILENAME


def token_mode(*, group_reads: bool) -> int:
    """0640 for a service core's token (the administrators in its group read it: `hiro status`, the deploy's health
    check), 0600 otherwise. Pure."""
    return 0o640 if group_reads else 0o600


def new_token(workspace_path: Path, *, group_reads: bool = False) -> str:
    """Write a new token for this start (the old one dies) and answer it. Written whole or not at all: a temporary
    file made with its mode (token_mode) before the token goes in, then renamed over the old one."""
    token = secrets.token_urlsafe(32)
    target = token_path(workspace_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, token_mode(group_reads=group_reads))
    try:
        os.write(fd, token.encode("ascii"))
    finally:
        os.close(fd)
    os.replace(temp, target)
    return token


def remove_token(workspace_path: Path, token: str) -> None:
    """The core stopped: its token goes with it. Only its own: a restart's new process may already have written its
    token there."""
    target = token_path(workspace_path)
    try:
        if target.read_text(encoding="ascii").strip() == token:
            target.unlink(missing_ok=True)
    except FileNotFoundError:
        return


def read_token(workspace_path: Path) -> str:
    """The running core's token, for a caller of its port; else :class:`ControlTokenError` in words."""
    target = token_path(workspace_path)
    try:
        token = target.read_text(encoding="ascii").strip()
    except FileNotFoundError as exc:
        raise ControlTokenError(
            "Hiro's control token is missing: start Hiro again (`hiro restart`) so it writes a new one."
        ) from exc
    except PermissionError as exc:
        raise ControlTokenError(
            f"This terminal can't read Hiro's control token ({target}): run the command as the account that runs "
            "Hiro, or as an administrator in its group (hiro; a new group reaches a terminal at the next sign-in)."
        ) from exc
    if not token:
        raise ControlTokenError("Hiro's control token is empty: start Hiro again (`hiro restart`).")
    return token


def auth_headers(workspace_path: Path) -> dict[str, str]:
    """The header a call to the running core's control port carries."""
    return {AUTH_HEADER: BEARER + read_token(workspace_path)}


def matches(expected: str, header_value: str | None) -> bool:
    """Whether an ``Authorization`` header carries ``expected``, compared in constant time."""
    if not expected or not header_value or not header_value.startswith(BEARER):
        return False
    return hmac.compare_digest(header_value[len(BEARER):].strip().encode(), expected.encode())
