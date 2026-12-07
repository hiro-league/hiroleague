"""The setup link (Onboarding, phase 4): the one link that makes its opener the owner, ``http://<core name>.local/
welcome#<code>``, printed at the end of the install and by ``hiro setup link``.

- One link at a time: a new one replaces the old. workspace.db keeps only the SHA-256 of its code, so a copy of the
  database opens nothing.
- It works only while nobody is the owner: once an owner exists every code is refused, and the row is gone.
- Its code is spent when the owner is made, never when the page opens, so a reload or a closed tab loses nothing.
- The code rides after ``#``: the browser never sends it in an address, so no log holds it.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso

from .db import db_path, ensure_db
from .people import OWNER_ROLE, list_people

WELCOME_PATH = "/welcome"

LinkState = Literal["good", "used", "owner"]


class SetupLinkError(ValueError):
    """A setup link that can't be made or used now. Its message is for people."""


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        yield conn


def has_owner(workspace_path: Path) -> bool:
    """Someone holds the Owner role and can sign in: the link's work is done."""
    return any(OWNER_ROLE in p.role_ids and p.sign_in for p in list_people(workspace_path))


def new_code(workspace_path: Path) -> str:
    """A new link's code, replacing any other; refused once there is an owner."""
    if has_owner(workspace_path):
        raise SetupLinkError("Hiro has its owner already: sign in instead (a forgotten password: hiro people owner).")
    code = secrets.token_urlsafe(24)
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO setup_link (id, code_hash, created_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET code_hash = excluded.code_hash, created_at = excluded.created_at",
            (_hash(code), utc_iso(datetime.now(UTC))),
        )
        conn.commit()
    return code


def link_url(base: str, code: str) -> str:
    """The link as people open it: the admin's address, the welcome page, the code after #."""
    return f"{base.rstrip('/')}{WELCOME_PATH}#{code}"


def state_of(workspace_path: Path, code: str) -> LinkState:
    """What a link's code can do now: make the owner (good), nothing (used: spent, replaced or never made), or nothing
    because the owner exists (owner)."""
    if has_owner(workspace_path):
        return "owner"
    if not code:
        return "used"
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT code_hash FROM setup_link WHERE id = 1").fetchone()
    return "good" if row and row[0] and hmac.compare_digest(row[0], _hash(code)) else "used"


def spend(workspace_path: Path) -> None:
    """The owner is made: no code works any more."""
    with _connect(workspace_path) as conn:
        conn.execute("DELETE FROM setup_link")
        conn.commit()
