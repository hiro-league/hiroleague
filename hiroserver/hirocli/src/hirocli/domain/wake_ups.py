"""The scheduler's wake-up list (Hiro Row 1 - Mind A): the set times of every part that needs one, in data.db's
``wake_ups`` table. The timer that acts on them is ``runtime/scheduler.py``.

A wake-up is one set time for one part: the part's name, what it is for (``purpose``, the part's own words, unique
with the part), its time (UTC) and how often it repeats (seconds, 0 = once). The scheduler never knows what a wake-up
is for: it calls the part back with its purpose.

- **Saved, so a restart loses nothing:** a wake-up stays until the part's work is recorded as done
  (:func:`finish`), so a run a stop cut off runs again when the core is back.
- **Each change moves its version:** a run that ends removes its wake-up only when nobody set it again meanwhile
  (the part may set the next time while it runs).
- **Times are stored to the second, UTC, ISO with ``Z``,** so they compare as text.

Functions are synchronous over short connections. The ``*_in`` forms write inside a caller's transaction (a reminder
and its wake-up in one commit); after the commit, the caller calls :func:`tell` so a running scheduler reads the list
again.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db


@dataclass(frozen=True)
class WakeUp:
    """One set time, as the list keeps it."""

    part: str
    purpose: str
    at: datetime
    every_s: int = 0
    version: int = 0


def stamp(moment: datetime) -> str:
    """A moment as the list stores it: UTC, to the second, ISO with ``Z`` (compares as text)."""
    return utc_iso(moment.replace(microsecond=0))


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _from_row(row: sqlite3.Row) -> WakeUp:
    return WakeUp(row["part"], row["purpose"], parse_iso8601_utc(row["at"]), int(row["every_s"]), int(row["version"]))


def set_in(conn: sqlite3.Connection, part: str, purpose: str, at: datetime, *, every_s: int = 0) -> None:
    """Set (or move) the wake-up of ``part`` for ``purpose`` to ``at``, inside the caller's transaction."""
    now = stamp(utc_now())
    conn.execute(
        "INSERT INTO wake_ups (part, purpose, at, every_s, version, created_at, updated_at) VALUES (?,?,?,?,1,?,?) "
        "ON CONFLICT(part, purpose) DO UPDATE SET at = excluded.at, every_s = excluded.every_s, "
        "version = wake_ups.version + 1, updated_at = excluded.updated_at",
        (part, purpose, stamp(at), max(0, every_s), now, now),
    )


def remove_in(conn: sqlite3.Connection, part: str, purpose: str) -> bool:
    """Remove the wake-up of ``part`` for ``purpose``, inside the caller's transaction; False when there was none."""
    return bool(conn.execute("DELETE FROM wake_ups WHERE part = ? AND purpose = ?", (part, purpose)).rowcount)


def set_wake_up(workspace_path: Path, part: str, purpose: str, at: datetime, *, every_s: int = 0) -> None:
    """Set (or move) a wake-up, and tell a running scheduler."""
    with _connect(workspace_path) as conn:
        set_in(conn, part, purpose, at, every_s=every_s)
        conn.commit()
    tell(workspace_path)


def remove(workspace_path: Path, part: str, purpose: str) -> bool:
    """Remove a wake-up, and tell a running scheduler; False when there was none."""
    with _connect(workspace_path) as conn:
        gone = remove_in(conn, part, purpose)
        conn.commit()
    if gone:
        tell(workspace_path)
    return gone


def get(workspace_path: Path, part: str, purpose: str) -> WakeUp | None:
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM wake_ups WHERE part = ? AND purpose = ?", (part, purpose)).fetchone()
    return _from_row(row) if row is not None else None


def of_part(workspace_path: Path, part: str) -> list[WakeUp]:
    """A part's wake-ups, the earliest first."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups WHERE part = ? ORDER BY at, id", (part,)).fetchall()
    return [_from_row(r) for r in rows]


def due(workspace_path: Path, now: datetime) -> list[WakeUp]:
    """The wake-ups whose time has come, the earliest first."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups WHERE at <= ? ORDER BY at, id", (stamp(now),)).fetchall()
    return [_from_row(r) for r in rows]


def earliest(workspace_path: Path) -> datetime | None:
    """The time of the earliest wake-up, or None when the list is empty."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT MIN(at) AS at FROM wake_ups").fetchone()
    return parse_iso8601_utc(row["at"]) if row and row["at"] else None


def next_after(workspace_path: Path, now: datetime) -> datetime | None:
    """The time of the earliest wake-up still ahead of ``now``, or None."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT MIN(at) AS at FROM wake_ups WHERE at > ?", (stamp(now),)).fetchone()
    return parse_iso8601_utc(row["at"]) if row and row["at"] else None


def finish(workspace_path: Path, ran: WakeUp, now: datetime) -> str:
    """Record a run's work as done: a wake-up that happens once goes; a repeating one moves to its next time (from
    its own time, or from now when that is already past: a time passed while the core was off runs once). Nothing
    changes when the part set it again while it ran (its version moved). Answers what became of it: "removed",
    "repeats" or "kept"."""
    with _connect(workspace_path) as conn:
        if ran.every_s > 0:
            step = timedelta(seconds=ran.every_s)
            following = ran.at + step
            if following <= now:
                following = now + step
            done = conn.execute(
                "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ? "
                "WHERE part = ? AND purpose = ? AND version = ?",
                (stamp(following), stamp(now), ran.part, ran.purpose, ran.version),
            ).rowcount
            what = "repeats"
        else:
            done = conn.execute(
                "DELETE FROM wake_ups WHERE part = ? AND purpose = ? AND version = ?",
                (ran.part, ran.purpose, ran.version),
            ).rowcount
            what = "removed"
        conn.commit()
    return what if done else "kept"


def put_off(workspace_path: Path, ran: WakeUp, until: datetime) -> bool:
    """Move a wake-up that ran to ``until`` (a run that failed, or one set again in the past), unless the part set it
    again meanwhile; False when it did."""
    with _connect(workspace_path) as conn:
        done = conn.execute(
            "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ? "
            "WHERE part = ? AND purpose = ? AND version = ?",
            (stamp(until), stamp(utc_now()), ran.part, ran.purpose, ran.version),
        ).rowcount
        conn.commit()
    return bool(done)


def tell(workspace_path: Path) -> None:
    """Say on the bus that the list changed: a running scheduler reads it again. (A command line run has no scheduler:
    the bus drops it, and the running server's timer reads the list again within the hour, ``runtime/scheduler.py``.)"""
    from .events import DomainEvent, DomainEventType, get_domain_event_bus

    get_domain_event_bus().publish(DomainEvent(DomainEventType.WAKE_UPS_CHANGED, workspace_path, {}))
