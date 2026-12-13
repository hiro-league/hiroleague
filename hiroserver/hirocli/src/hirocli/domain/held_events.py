"""The permission gate's waiting list (Hiro Row 1 - Mind A): the events the gate holds, in data.db's ``held_events``.

An event that a rule of the gate says must wait is written here, with its facts (the event as JSON: the hub's to read),
the rule that held it, when it is judged again and when it loses its value. The gate keeps one wake-up for the
scheduler (part :data:`GATE`, purpose :data:`REVIEW`) at the earliest moment one of them is judged again, written in
the same transaction as the list, so the two never disagree. A row stays until its event passes or is dropped.

What a reminder holds stays in the reminders: a held check-in is a row here, never a field of its reminder.

Functions are synchronous over short connections: call them off the loop.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from . import wake_ups
from .data_store import data_db_path, ensure_data_db

# The gate's part of the scheduler, and its one wake-up: the review of what it holds
GATE = "gate"
REVIEW = "review"


@dataclass(frozen=True)
class HeldEvent:
    """One event the gate holds."""

    id: int
    sending_id: str
    kind: str
    for_person: str
    event: str  # the event's facts, as JSON
    rule: str  # the rule that held it, in words
    review_at: datetime
    loses_value_at: datetime | None
    tries: int
    held_at: str


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _from_row(row: sqlite3.Row) -> HeldEvent:
    return HeldEvent(
        id=int(row["id"]), sending_id=row["sending_id"], kind=row["kind"], for_person=row["for_person"],
        event=row["event"], rule=row["rule"], review_at=parse_iso8601_utc(row["review_at"]),
        loses_value_at=parse_iso8601_utc(row["loses_value_at"]) if row["loses_value_at"] else None,
        tries=int(row["tries"]), held_at=row["held_at"],
    )


def _plan_review_in(conn: sqlite3.Connection) -> None:
    """The gate's wake-up at the earliest review, or none when it holds nothing."""
    row = conn.execute("SELECT MIN(review_at) AS at FROM held_events").fetchone()
    if row is not None and row["at"]:
        wake_ups.set_in(conn, GATE, REVIEW, parse_iso8601_utc(row["at"]))
    else:
        wake_ups.remove_in(conn, GATE, REVIEW)


def hold(workspace_path: Path, *, sending_id: str, kind: str, for_person: str, event: str, rule: str,
         review_at: datetime, loses_value_at: datetime | None) -> None:
    """Keep an event the gate holds, judged again at ``review_at``. An event held already (its sending id) is held
    again with the new rule and time, so it is never held twice."""
    now = utc_iso(utc_now())
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO held_events (sending_id, kind, for_person, event, rule, review_at, loses_value_at, held_at, "
            "updated_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(sending_id) DO UPDATE SET rule = excluded.rule, "
            "review_at = excluded.review_at, updated_at = excluded.updated_at",
            (sending_id, kind, for_person, event, rule, utc_iso(review_at),
             utc_iso(loses_value_at) if loses_value_at else "", now, now),
        )
        _plan_review_in(conn)
        conn.commit()
    wake_ups.tell(workspace_path)


def held(workspace_path: Path) -> list[HeldEvent]:
    """Everything the gate holds, the first held first."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM held_events ORDER BY held_at, id").fetchall()
    return [_from_row(r) for r in rows]


def wait_again(workspace_path: Path, held_id: int, *, rule: str, review_at: datetime, tried: bool = False) -> None:
    """A review that holds it again: its rule and its next review (``tried``: a send that failed, counted)."""
    with _connect(workspace_path) as conn:
        conn.execute("UPDATE held_events SET rule = ?, review_at = ?, tries = tries + ?, updated_at = ? WHERE id = ?",
                     (rule, utc_iso(review_at), 1 if tried else 0, utc_iso(utc_now()), held_id))
        _plan_review_in(conn)
        conn.commit()
    wake_ups.tell(workspace_path)


def release(workspace_path: Path, held_id: int) -> None:
    """It passed or was dropped: it leaves the list."""
    with _connect(workspace_path) as conn:
        conn.execute("DELETE FROM held_events WHERE id = ?", (held_id,))
        _plan_review_in(conn)
        conn.commit()
    wake_ups.tell(workspace_path)


def review_now(workspace_path: Path) -> None:
    """Judge everything held again now (the limits changed): each one's review moves to now, and so does the
    gate's wake-up. Nothing happens when the gate holds nothing."""
    with _connect(workspace_path) as conn:
        moved = conn.execute("UPDATE held_events SET review_at = ?", (utc_iso(utc_now()),)).rowcount
        if not moved:
            return
        _plan_review_in(conn)
        conn.commit()
    wake_ups.tell(workspace_path)


def plan_review(workspace_path: Path) -> None:
    """Set the gate's wake-up again from what it holds (after a review: whatever the review did, the wake-up follows
    the list)."""
    with _connect(workspace_path) as conn:
        _plan_review_in(conn)
        conn.commit()
    wake_ups.tell(workspace_path)
