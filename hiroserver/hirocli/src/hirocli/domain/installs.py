"""The extensions the core installed (``hiro extension install``): one ``installs`` row each in workspace.db, by key.

A row is made once the person approved what the app asks (state ``approving``: their admin step still to come), and
keeps the install's progress: ``waiting`` once the service runs and the app hasn't paired yet, ``running`` once it has,
``failed`` when a step after the admin step failed (``step`` says why; removing it still works), ``removing`` while it
goes. It keeps what the person approved (``consent``), which the app is approved for when it pairs with its install's
code, and the package it installs from until it is unpacked. An app running from its own container has no row: it
shows as not installed by the core.

The install's pairing code is the app's way to pair with no shell: long and random, given in the service's
environment (app.env), bound to this key, and gone once used. Only its hash is kept here; the code itself is never
logged.

All functions are workspace-scoped and synchronous (CLI and admin threads); the runtime calls them from a worker
thread.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from hiro_channel_sdk.approvals import ApprovedItem
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso

from .db import db_path, ensure_db

TABLE = "installs"

APPROVING = "approving"  # the row is made; the person's admin step (account, service) is still to come
WAITING = "waiting"  # the service runs; the app hasn't paired with its install's code yet
RUNNING = "running"  # the app paired: its extension_records row has the same key
UPGRADING = "upgrading"  # an upgrade runs: ``step`` is the one it took last, ``upgrade_to`` its version
FAILED = "failed"  # a step after the admin step failed: ``step`` says why
REMOVING = "removing"
STATES = (APPROVING, WAITING, RUNNING, UPGRADING, FAILED, REMOVING)


@dataclass(frozen=True)
class Install:
    key: str
    kind: str
    title: str
    version: str
    previous_version: str
    port: int | None
    service: str
    account: str
    state: str
    step: str
    home: str  # the Hiro home it was installed under
    installed_at: str
    updated_at: str
    consent: tuple[ApprovedItem, ...] = ()  # what the person approved at install
    package: str = ""  # the stored package it installs from (packages.py), until it is unpacked
    command: str = ""  # the program its service runs (the manifest's command)
    upgrade_to: str = ""  # while it upgrades: the version it goes to
    upgrade_stamp: str = ""  # while it upgrades: the copy of its data that going back puts back


class InstallExists(ValueError):
    """The key is installed already (or being installed): the message is for people."""


def new_code() -> str:
    """An install's pairing code: long and random, since it lasts until the app pairs (an admin's code lasts 5 min)."""
    return secrets.token_urlsafe(24)


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _row(row: sqlite3.Row) -> Install:
    return Install(
        key=row["key"], kind=row["kind"], title=row["title"], version=row["version"],
        previous_version=row["previous_version"], port=row["port"], service=row["service"], account=row["account"],
        state=row["state"], step=row["step"], home=row["home"], installed_at=row["installed_at"],
        updated_at=row["updated_at"],
        consent=tuple(ApprovedItem.model_validate(i) for i in json.loads(row["consent"] or "[]")),
        package=row["package"], command=row["command"], upgrade_to=row["upgrade_to"],
        upgrade_stamp=row["upgrade_stamp"],
    )


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def list_installs(workspace_path: Path) -> list[Install]:
    with _connect(workspace_path) as conn:
        return [_row(r) for r in conn.execute(f"SELECT * FROM {TABLE} ORDER BY key").fetchall()]


def get_install(workspace_path: Path, key: str) -> Install | None:
    with _connect(workspace_path) as conn:
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE key = ?", (key,)).fetchone()
    return _row(row) if row else None


def add_install(workspace_path: Path, *, key: str, kind: str, title: str, version: str, port: int | None,
                service: str, account: str, home: str, consent: list[ApprovedItem] | tuple[ApprovedItem, ...] = (),
                package: str = "", command: str = "", code: str = "") -> Install:
    """A new install, state ``approving``. Raises InstallExists when the key (or the port) is taken by another row.
    Its pairing code is usually set when the service is about to start (``set_code``)."""
    now = utc_iso(datetime.now(UTC))
    agreed = json.dumps([i.model_dump() for i in consent])
    try:
        with _connect(workspace_path) as conn:
            conn.execute(
                f"INSERT INTO {TABLE} (key, kind, title, version, port, service, account, state, code_hash, home, "
                "installed_at, updated_at, consent, package, command) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?)",
                (key, kind, title, version, port, service, account, APPROVING, code_hash(code) if code else "", home,
                 now, now, agreed, package, command),
            )
            conn.commit()
    except sqlite3.IntegrityError as exc:
        raise InstallExists(f"“{key}” is installed already, or its port {port} is another install's.") from exc
    found = get_install(workspace_path, key)
    assert found is not None  # noqa: S101 — just written
    return found


def set_state(workspace_path: Path, key: str, state: str, *, step: str = "") -> None:
    if state not in STATES:
        raise ValueError(f"unknown install state {state!r}")
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET state = ?, step = ?, updated_at = ? WHERE key = ?",
                     (state, step, utc_iso(datetime.now(UTC)), key))
        conn.commit()


def set_code(workspace_path: Path, key: str, code: str) -> None:
    """The install's pairing code, given to the app in its environment: only its hash is kept."""
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET code_hash = ?, updated_at = ? WHERE key = ?",
                     (code_hash(code), utc_iso(datetime.now(UTC)), key))
        conn.commit()


def set_upgrade(workspace_path: Path, key: str, *, step: str, to: str | None = None, stamp: str | None = None) -> None:
    """An upgrade's step, recorded before it is taken (``upgrading``), with its target version and its copy's stamp
    when they change."""
    sets, values = ["state = ?", "step = ?", "updated_at = ?"], [UPGRADING, step, utc_iso(datetime.now(UTC))]
    if to is not None:
        sets.append("upgrade_to = ?")
        values.append(to)
    if stamp is not None:
        sets.append("upgrade_stamp = ?")
        values.append(stamp)
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET {', '.join(sets)} WHERE key = ?", (*values, key))
        conn.commit()


def end_upgrade(workspace_path: Path, key: str, *, version: str | None = None, previous: str | None = None,
                state: str = RUNNING, step: str = "") -> None:
    """The upgrade is over: settled on ``version`` (the one before kept as ``previous``), or back where it was."""
    sets = ["state = ?", "step = ?", "upgrade_to = ''", "upgrade_stamp = ''", "updated_at = ?"]
    values: list[object] = [state, step, utc_iso(datetime.now(UTC))]
    if version is not None:
        sets += ["version = ?", "previous_version = ?"]
        values += [version, previous or ""]
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET {', '.join(sets)} WHERE key = ?", (*values, key))
        conn.commit()


def set_package(workspace_path: Path, key: str, package: str) -> None:
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET package = ?, updated_at = ? WHERE key = ?",
                     (package, utc_iso(datetime.now(UTC)), key))
        conn.commit()


def remove_install(workspace_path: Path, key: str) -> bool:
    with _connect(workspace_path) as conn:
        gone = conn.execute(f"DELETE FROM {TABLE} WHERE key = ?", (key,)).rowcount
        conn.commit()
    return gone > 0


def install_for_code(workspace_path: Path, code: str) -> Install | None:
    """The install whose pairing code this is, while it still has one (waiting to pair), else None."""
    wanted = code_hash(code.strip())
    with _connect(workspace_path) as conn:
        rows = conn.execute(f"SELECT * FROM {TABLE} WHERE code_hash != ''").fetchall()
    return next((_row(r) for r in rows if hmac.compare_digest(r["code_hash"], wanted)), None)


def code_used(workspace_path: Path, key: str) -> None:
    """The app paired with its install's code: the code is gone, and the install runs."""
    # Fix: the step kept saying "Waiting for the app to pair" once it had paired (seen on the PC, Nov 26, 2026)
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE {TABLE} SET code_hash = '', state = ?, step = '', updated_at = ? WHERE key = ?",
                     (RUNNING, utc_iso(datetime.now(UTC)), key))
        conn.commit()
