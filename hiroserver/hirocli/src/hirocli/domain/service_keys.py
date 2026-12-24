"""The keys of a Hiro that runs as a service: its secrets file (``hiro.env``), the one place they are kept.

A service has no password store: its account's keyring is empty and refuses nothing, so a key given to it was lost
while the page said it was saved. A key typed in the admin goes into the file the service's keys are read from at start,
and into this process's environment, so it works at once. Started by hand, Hiro keeps its keys in the person's password
store (``CredentialStore``), and nothing here is used.

- Linux: ``/etc/hiro/<service>.env``, which systemd reads (``EnvironmentFile=``).
- Mac and Windows: the file the service names (HIRO_SECRETS_FILE), which the core reads itself.

The file is the core's account's to write, on all three (the service's install sets that).
"""

from __future__ import annotations

import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from threading import Lock

from hiro_commons.env_file import writable_value, write_env_values
from hiro_commons.log import Logger
from hiro_commons.systemd_service import env_file_path

from ..constants import ENV_SECRETS_FILE, ENV_SERVICE_MANAGER

log = Logger.get("SERVICE")

_ONE_WRITER = Lock()


class KeyNotKept(RuntimeError):
    """A key couldn't be saved or removed; the message is for people and never holds the key."""


def secrets_file() -> Path | None:
    """The service's secrets file; None when Hiro doesn't run as a service."""
    manager = os.environ.get(ENV_SERVICE_MANAGER, "")
    if manager == "systemd":
        from ..linux_service import service_name

        return Path(str(env_file_path(service_name(_started_workspace()))))
    named = os.environ.get(ENV_SECRETS_FILE, "").strip()
    return Path(named) if named and manager in ("launchd", "winsw") else None


def _started_workspace() -> str | None:
    """The workspace the unit starts the core with: its service, and so its file, is named after it."""
    args = sys.argv
    at = args.index("--workspace") + 1 if "--workspace" in args else len(args)
    return args[at] if at < len(args) else None


def keep(path: Path, names: Sequence[str], value: str) -> None:
    """Save a key under its first name, in the file and in this process; its other names no longer hold one."""
    if os.environ.get(names[0]) == value:
        return  # it came from the file: a key found there and added in the admin has nothing to write
    if not writable_value(value):
        raise KeyNotKept("That doesn't look like a key: it has a space, a quote or another character a key never has.")
    _write(path, {names[0]: value, **dict.fromkeys(names[1:])})


def forget(path: Path, names: Sequence[str]) -> None:
    """Take a key out of the file and of this process, under every name it has."""
    _write(path, dict.fromkeys(names))


def _write(path: Path, values: dict[str, str | None]) -> None:
    try:
        with _ONE_WRITER:
            write_env_values(path, values)
    except (OSError, UnicodeDecodeError) as exc:
        log.error("❌ The service's keys file couldn't be written", path=str(path), names=sorted(values),
                  error=f"{type(exc).__name__}: {exc}")
        if isinstance(exc, PermissionError):
            raise KeyNotKept(f"Hiro isn't allowed to write its keys file yet. {_permit(path)}, then try again.") from exc
        raise KeyNotKept(f"Hiro couldn't write its keys file, {path}.") from exc
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    log.info("🔑 The service's keys file was changed", path=str(path),
             saved=sorted(n for n, v in values.items() if v is not None))


def _permit(path: Path) -> str:
    """The one command that lets Hiro write the file, for a service installed before it could."""
    account = getpass.getuser()
    if sys.platform == "win32":
        service = path.stem
        return (f'Run this once on that computer, in an administrator PowerShell: '
                f'icacls "{path}" /grant "NT SERVICE\\{service}:M"')
    return f"Run this once on that computer: sudo chown {account} '{path.as_posix()}'"
