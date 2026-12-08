"""The job table (Hiro Row 1 - Mind A's wake-up list, grown in Ground B phase 10): every piece of work a part of the
core wants done at a set time, in data.db's ``wake_ups`` table. The runner that acts on them is
``runtime/scheduler.py``.

A job is one piece of work of one part: the part's name, its key (``purpose``, the part's own words, unique with the
part), its time (UTC), how often it repeats (seconds, 0 = once), the work in plain words (``what``) and the data the
work needs (``data``, a small JSON object). The runner never knows what a job is for: it hands the job to the part's
handler.

- **Saved, so a restart loses nothing:** a job stays until its work is recorded as done (:func:`finish`), so a run a
  stop cut off runs again when the core is back, from the step it recorded (:func:`record_step`).
- **Each new time moves its version:** a run that ends removes its job only when nobody set it again meanwhile (the
  part may set the next time while it runs). Recording a step leaves the version alone.
- **Failures are counted here,** a run a stop cut off included (:func:`cut_off`), so a restart neither resets nor
  loses the count. A job with no tries left ends as its part registered: kept as failed (``failed = 1``, until the
  owner runs it again or clears it), removed, or never given up.
- **Times are stored to the second, UTC, ISO with ``Z``,** so they compare as text.

Functions are synchronous over short connections. The ``*_in`` forms write inside a caller's transaction (a reminder
and its job in one commit); after the commit, the caller calls :func:`tell` so a running runner reads the table
again.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db

# The words a run a stop cut off leaves as its error
CUT_OFF = "The core stopped during this run"
# What the owner reads when a run failed with an error nobody expected (its traceback is in the logs)
UNEXPECTED = "Something went wrong; the logs have the details"


@dataclass(frozen=True)
class Job:
    """One job, as the table keeps it."""

    part: str
    purpose: str
    at: datetime
    every_s: int = 0
    version: int = 0
    what: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    step: str = ""
    failures: int = 0
    last_error: str = ""
    running_since: datetime | None = None
    failed: bool = False
    added_at: datetime | None = None


def stamp(moment: datetime) -> str:
    """A moment as the table stores it: UTC, to the second, ISO with ``Z`` (compares as text)."""
    return utc_iso(moment.replace(microsecond=0))


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _moment(text: str) -> datetime | None:
    return parse_iso8601_utc(text) if text else None


def _data(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except ValueError:  # a row written by hand: the job runs with no data rather than never
        return {}
    return value if isinstance(value, dict) else {}


def _from_row(row: sqlite3.Row) -> Job:
    return Job(
        row["part"], row["purpose"], parse_iso8601_utc(row["at"]), int(row["every_s"]), int(row["version"]),
        what=row["what"], data=_data(row["data"]), step=row["step"], failures=int(row["failures"]),
        last_error=row["last_error"], running_since=_moment(row["running_since"]), failed=bool(row["failed"]),
        added_at=_moment(row["created_at"]),
    )


def set_in(conn: sqlite3.Connection, part: str, purpose: str, at: datetime, *, every_s: int = 0, what: str = "",
           data: dict[str, Any] | None = None, failed_once: str = "") -> None:
    """Set (or move) the job of ``part`` for ``purpose`` to ``at``, inside the caller's transaction. Set again, it is
    new work: its step, failures and error start afresh, and a failed one waits again. ``what`` and ``data`` left out
    keep what the job holds. ``failed_once`` (the error's words) sets it as work that already failed once outside a
    run (a memory save a turn tried itself), so its tries count from there."""
    now = stamp(utc_now())
    failures = 1 if failed_once else 0
    conn.execute(
        "INSERT INTO wake_ups (part, purpose, at, every_s, version, created_at, updated_at, what, data, failures, "
        "last_error) VALUES (?,?,?,?,1,?,?,?,?,?,?) "
        "ON CONFLICT(part, purpose) DO UPDATE SET at = excluded.at, every_s = excluded.every_s, "
        "version = wake_ups.version + 1, updated_at = excluded.updated_at, step = '', "
        "failures = excluded.failures, last_error = excluded.last_error, failed = 0, "
        "what = CASE WHEN ? THEN excluded.what ELSE wake_ups.what END, "
        "data = CASE WHEN ? THEN excluded.data ELSE wake_ups.data END",
        (part, purpose, stamp(at), max(0, every_s), now, now, what, json.dumps(data or {}), failures, failed_once,
         bool(what), data is not None),
    )


def remove_in(conn: sqlite3.Connection, part: str, purpose: str) -> bool:
    """Remove the job of ``part`` for ``purpose``, inside the caller's transaction; False when there was none."""
    return bool(conn.execute("DELETE FROM wake_ups WHERE part = ? AND purpose = ?", (part, purpose)).rowcount)


def set_job(workspace_path: Path, part: str, purpose: str, at: datetime, *, every_s: int = 0, what: str = "",
            data: dict[str, Any] | None = None, failed_once: str = "") -> None:
    """Set (or move) a job, and tell a running runner."""
    with _connect(workspace_path) as conn:
        set_in(conn, part, purpose, at, every_s=every_s, what=what, data=data, failed_once=failed_once)
        conn.commit()
    tell(workspace_path)


def remove(workspace_path: Path, part: str, purpose: str) -> bool:
    """Remove a job, and tell a running runner; False when there was none."""
    with _connect(workspace_path) as conn:
        gone = remove_in(conn, part, purpose)
        conn.commit()
    if gone:
        tell(workspace_path)
    return gone


def get(workspace_path: Path, part: str, purpose: str) -> Job | None:
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM wake_ups WHERE part = ? AND purpose = ?", (part, purpose)).fetchone()
    return _from_row(row) if row is not None else None


def of_part(workspace_path: Path, part: str) -> list[Job]:
    """A part's jobs, the earliest first."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups WHERE part = ? ORDER BY at, id", (part,)).fetchall()
    return [_from_row(r) for r in rows]


def every_job(workspace_path: Path) -> list[Job]:
    """Every job in the table, the earliest first (the Background work page)."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups ORDER BY at, id").fetchall()
    return [_from_row(r) for r in rows]


def due(workspace_path: Path, now: datetime) -> list[Job]:
    """The jobs whose time has come, the earliest first; a failed one waits for the owner, and one marked running is
    running already (the runner's own, or work its caller holds, ``domain/held_jobs.py``)."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups WHERE at <= ? AND failed = 0 AND running_since = '' "
                            "ORDER BY at, id", (stamp(now),)).fetchall()
    return [_from_row(r) for r in rows]


def earliest(workspace_path: Path) -> datetime | None:
    """The time of the earliest job still to run, or None when there is none."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT MIN(at) AS at FROM wake_ups WHERE failed = 0").fetchone()
    return parse_iso8601_utc(row["at"]) if row and row["at"] else None


def next_after(workspace_path: Path, now: datetime) -> datetime | None:
    """The time of the earliest job still ahead of ``now``, or None."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT MIN(at) AS at FROM wake_ups WHERE at > ? AND failed = 0 AND running_since = ''",
                           (stamp(now),)).fetchone()
    return parse_iso8601_utc(row["at"]) if row and row["at"] else None


def cut_off(workspace_path: Path, started: datetime) -> list[Job]:
    """At start, before any job runs: every job still marked running from before the process ``started`` was cut off
    by a stop (one marked since is work held in this process, ``domain/held_jobs.py``). Each counts one failure, with
    :data:`CUT_OFF` as its error, and is no longer marked running; it is due now at the latest (work its caller held
    had a time far ahead), so it runs again at once, from the step it recorded. Answers the jobs as they were (their
    failures before this one)."""
    now, before = stamp(utc_now()), stamp(started)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM wake_ups WHERE running_since != '' AND running_since < ?",
                            (before,)).fetchall()
        conn.execute("UPDATE wake_ups SET failures = failures + 1, last_error = ?, running_since = '', updated_at = ?, "
                     "at = MIN(at, ?) WHERE running_since != '' AND running_since < ?", (CUT_OFF, now, now, before))
        conn.commit()
    return [_from_row(r) for r in rows]


def mark_running(workspace_path: Path, job: Job, now: datetime) -> None:
    """Mark a job running from ``now``, so a stop during its run is found at the next start."""
    with _connect(workspace_path) as conn:
        conn.execute("UPDATE wake_ups SET running_since = ? WHERE part = ? AND purpose = ?",
                     (stamp(now), job.part, job.purpose))
        conn.commit()


def record_step(workspace_path: Path, job: Job, step: str) -> None:
    """Record the last step a run finished, so a run after a stop goes on from it. Leaves the version alone; nothing
    changes when the part set the job again meanwhile (that is new work)."""
    with _connect(workspace_path) as conn:
        conn.execute("UPDATE wake_ups SET step = ? WHERE part = ? AND purpose = ? AND version = ?",
                     (step, job.part, job.purpose, job.version))
        conn.commit()


def finish(workspace_path: Path, ran: Job, now: datetime) -> str:
    """Record a run's work as done: a job that happens once goes; a repeating one moves to its next time (from its own
    time, or from now when that is already past: a time passed while the core was off runs once), its step and
    failures afresh. Nothing changes when the part set it again while it ran (its version moved) but its mark of
    running. Answers what became of it: "removed", "repeats" or "kept"."""
    with _connect(workspace_path) as conn:
        if ran.every_s > 0:
            step = timedelta(seconds=ran.every_s)
            following = ran.at + step
            if following <= now:
                following = now + step
            done = conn.execute(
                "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ?, step = '', failures = 0, "
                "last_error = '', running_since = '' WHERE part = ? AND purpose = ? AND version = ?",
                (stamp(following), stamp(now), ran.part, ran.purpose, ran.version),
            ).rowcount
            what = "repeats"
        else:
            done = conn.execute(
                "DELETE FROM wake_ups WHERE part = ? AND purpose = ? AND version = ?",
                (ran.part, ran.purpose, ran.version),
            ).rowcount
            what = "removed"
        if not done:
            _not_running(conn, ran)
        conn.commit()
    return what if done else "kept"


def put_off(workspace_path: Path, ran: Job, until: datetime) -> bool:
    """Move a job that ran to ``until`` with no failure counted (its part asked for a later time, or set it again in
    the past), unless the part set it again meanwhile; False when it did."""
    with _connect(workspace_path) as conn:
        done = conn.execute(
            "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ?, running_since = '' "
            "WHERE part = ? AND purpose = ? AND version = ?",
            (stamp(until), stamp(utc_now()), ran.part, ran.purpose, ran.version),
        ).rowcount
        if not done:
            _not_running(conn, ran)
        conn.commit()
    return bool(done)


def failed_once(workspace_path: Path, ran: Job, error: str, until: datetime) -> int | None:
    """Count one failure of a run, keep its error, and try it again at ``until``; answers the failures in a row now,
    or None when the part set the job again meanwhile (that is new work: nothing is counted)."""
    with _connect(workspace_path) as conn:
        done = conn.execute(
            "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ?, failures = failures + 1, "
            "last_error = ?, running_since = '' WHERE part = ? AND purpose = ? AND version = ?",
            (stamp(until), stamp(utc_now()), error, ran.part, ran.purpose, ran.version),
        ).rowcount
        if not done:
            _not_running(conn, ran)
            conn.commit()
            return None
        row = conn.execute("SELECT failures FROM wake_ups WHERE part = ? AND purpose = ?",
                           (ran.part, ran.purpose)).fetchone()
        conn.commit()
    return int(row["failures"]) if row else None


def end_failed(workspace_path: Path, part: str, purpose: str) -> bool:
    """A job with no tries left that its part keeps as failed: it waits for the owner to run it again or clear it."""
    with _connect(workspace_path) as conn:
        done = conn.execute("UPDATE wake_ups SET failed = 1, running_since = '', updated_at = ? "
                            "WHERE part = ? AND purpose = ?", (stamp(utc_now()), part, purpose)).rowcount
        conn.commit()
    return bool(done)


def run_again(workspace_path: Path, part: str, purpose: str, now: datetime) -> bool:
    """The owner's Run again: due now, its failures back to 0, failed no more. Never touches a job that is running;
    False when there is no such job or it is running."""
    with _connect(workspace_path) as conn:
        done = conn.execute(
            "UPDATE wake_ups SET at = ?, version = version + 1, updated_at = ?, failures = 0, failed = 0 "
            "WHERE part = ? AND purpose = ? AND running_since = ''",
            (stamp(now), stamp(now), part, purpose),
        ).rowcount
        conn.commit()
    if done:
        tell(workspace_path)
    return bool(done)


def clear_failed(workspace_path: Path, part: str, purpose: str) -> bool:
    """The owner's Clear: removes a job that failed for good (its runs stay); False when there is no such job."""
    with _connect(workspace_path) as conn:
        gone = conn.execute("DELETE FROM wake_ups WHERE part = ? AND purpose = ? AND failed = 1",
                            (part, purpose)).rowcount
        conn.commit()
    return bool(gone)


def _not_running(conn: sqlite3.Connection, ran: Job) -> None:
    """A run ended on a job its part set again meanwhile: the new work waits, no longer marked running."""
    conn.execute("UPDATE wake_ups SET running_since = '' WHERE part = ? AND purpose = ?", (ran.part, ran.purpose))


def tell(workspace_path: Path) -> None:
    """Say on the bus that the table changed: a running runner reads it again. (A command line run has no runner: the
    bus drops it, and the running server's timer reads the table again within the hour, ``runtime/scheduler.py``.)"""
    from .events import DomainEvent, DomainEventType, get_domain_event_bus

    get_domain_event_bus().publish(DomainEvent(DomainEventType.WAKE_UPS_CHANGED, workspace_path, {}))
