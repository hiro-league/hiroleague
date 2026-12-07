"""What's new in the core (Onboarding, phase 6): after a core upgrade, its release notes show the owner once, in the
wizard before a new needed item, or on the dashboard when the upgrade adds none.

The notes are the core repo's changelog, the Core part of each release (domain/release_notes.py): its packages carry
it beside the code (``hirocli/changelog.md``, build-kit/package.py), and a checkout reads the repo's own
``CHANGELOG.md``. workspace.db keeps one value: the core's version whose notes the owner last saw (table
``whats_new``, one row, kept while the workspace is). With no row, nothing is new: a fresh install, or the first
version that keeps it, starts from the version it runs.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened

from .. import __version__
from .db import db_path, ensure_db
from .release_notes import Release, between, parse

log = Logger.get("SETUP.WHATS_NEW")

PACKAGED = "changelog.md"  # in hirocli's own folder, where the core's build puts it
COMPONENT = "Core"  # the owner reads the core's part; the kits' and the SDK's are for people building apps


def changelog_text(package: Path | None = None) -> str:
    """The core's changelog: the copy its package carries, or the checkout's own; "" when there is none."""
    here = package or Path(__file__).resolve().parents[1]
    places = [here / PACKAGED]
    # A checkout: hiroleague/hiroserver/hirocli/src/hirocli, the changelog at the repo's top
    if len(here.parents) > 3 and here.parents[2].name == "hiroserver":
        places.append(here.parents[3] / "CHANGELOG.md")
    for path in places:
        if path.is_file():
            try:
                return path.read_text(encoding="utf-8")
            except OSError as exc:  # only shown: an upgrade goes on without its notes
                log.warning("⚠️ What's new: the core's changelog can't be read", path=str(path), error=str(exc))
                return ""
    return ""


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        yield conn


def seen(workspace_path: Path) -> str | None:
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT version FROM whats_new WHERE id = 1").fetchone()
    return row[0] if row else None


def mark_seen(workspace_path: Path, version: str) -> None:
    with _connect(workspace_path) as conn:
        conn.execute("INSERT INTO whats_new (id, version) VALUES (1, ?) "
                     "ON CONFLICT(id) DO UPDATE SET version = excluded.version", (version,))
        conn.commit()


def unseen(workspace_path: Path, running: str = __version__, text: str | None = None) -> list[Release]:
    """The core's releases the owner hasn't seen the notes of, newest first. The first time it is asked it starts
    from the running version: nothing is new."""
    last = seen(workspace_path)
    if last is None:
        mark_seen(workspace_path, running)
        return []
    return between(parse(changelog_text() if text is None else text, COMPONENT), last, running)
