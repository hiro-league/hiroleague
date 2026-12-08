"""What the Background work page reads (Ground B phase 10): every job of the job table and every job that ended
lately, each with its times, its part's terms, its details and its runs, newest run first.

A job still in the table is read from it; one that ended (done, skipped, or cleared by the owner) is read from its runs,
which keep the work in plain words and the job's added time, for :data:`ENDED_DAYS`. A part's terms (its label, failures
allowed, ending, whether the owner is told and may run it again, how it describes a job) come from the running core's
runner; read without one (the command line), a job shows its part's name and no terms.

Synchronous over short connections: call it off the loop.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso

from . import wake_ups
from .data_store import data_db_path, ensure_data_db
from .mind_records import repeats_words
from .wake_ups import Job

# How long a job that ended stays on the page (its runs are kept 30 days)
ENDED_DAYS = 7
# The runs shown for one job, newest first (a job that repeats every few minutes would have hundreds)
MOST_RUNS = 30

# Where a job stands: waiting for its time, running now, failed for good (kept for the owner), or ended
WAITING, RUNNING, FAILED, DONE, SKIPPED = "waiting", "running", "failed", "done", "skipped"


@dataclass(frozen=True)
class JobDetails:
    """A job as its part describes it on the Background work page: labelled lines from its data, a link to the part's
    own page ("" = none), and the work in plain words when the job holds none (a reminder's job is named by its
    key)."""

    lines: list[tuple[str, str]] = field(default_factory=list)
    link: str = ""
    title: str = ""


def no_details(_job: Job) -> JobDetails:
    return JobDetails()


@dataclass(frozen=True)
class PartTerms:
    """A part's terms for its jobs, as the page shows them (the runner's registration, read by the route)."""

    label: str
    allowed: int
    ending: str
    tell_owner: bool
    may_run_again: bool
    describe: Callable[[Job], JobDetails] = no_details


@dataclass
class _Ended:
    """A job that ended, from its newest run."""

    part: str
    purpose: str
    what: str
    added_at: str
    every_s: int
    outcome: str
    runs: list[dict[str, Any]] = field(default_factory=list)


def _iso(text: str) -> str:
    return utc_iso(parse_iso8601_utc(text)) if text else ""


def _run(row: sqlite3.Row, set_off: Callable[[str], str] | None) -> dict[str, Any]:
    return {
        "at": _iso(row["ran_at"]), "due_at": _iso(row["due_at"]), "took_ms": int(row["took_ms"]),
        "outcome": row["outcome"], "step": row["step"], "error": row["error"], "words": row["words"],
        "story_id": row["story_id"],
        "set_off": set_off(row["story_id"]) if set_off is not None and row["story_id"] else "",
    }


def jobs(workspace_path: Path, terms: dict[str, PartTerms], now: datetime,
         running: Callable[[str, str], bool] | None = None,
         words_of: Callable[[str, str], str] | None = None,
         set_off: Callable[[str], str] | None = None) -> list[dict[str, Any]]:
    """Every job of the table, then every job that ended in the last :data:`ENDED_DAYS` days; each with its runs.
    ``running`` says which jobs the runner runs now (without one, a job marked running is); ``words_of`` names a job
    that holds no words of its own; ``set_off`` says what a run set off, by its story."""
    ensure_data_db(workspace_path)
    since = wake_ups.stamp(now - timedelta(days=ENDED_DAYS))
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM wake_up_runs WHERE ran_at >= ? ORDER BY ran_at DESC, id DESC",
                            (since,)).fetchall()
    runs: dict[tuple[str, str], list[sqlite3.Row]] = {}
    for r in rows:
        runs.setdefault((r["part"], r["purpose"]), []).append(r)
    out: list[dict[str, Any]] = []
    held = wake_ups.every_job(workspace_path)
    in_table = {(j.part, j.purpose) for j in held}
    for job in held:
        # The runner's own run, or work its caller holds as a job while it runs (an upgrade, an import)
        is_running = job.running_since is not None or (running is not None and running(job.part, job.purpose))
        state = RUNNING if is_running else FAILED if job.failed else WAITING
        out.append(_one(job, state, terms.get(job.part), runs.get((job.part, job.purpose), []), words_of, set_off))
    for key, its_runs in runs.items():
        if key in in_table:
            continue
        newest = its_runs[0]
        # A job that ended: its newest run says how; one whose newest run was put off or failed was removed by its
        # part meanwhile (set again with another key, or dropped), which ended it too
        state = SKIPPED if newest["outcome"] == "skipped" else DONE if newest["outcome"] == "done" else ""
        if not state:
            continue
        job = Job(key[0], key[1], parse_iso8601_utc(newest["due_at"] or newest["ran_at"]), int(newest["every_s"]),
                  what=newest["what"], added_at=parse_iso8601_utc(newest["added_at"]) if newest["added_at"] else None,
                  step=newest["step"], last_error=newest["error"])
        out.append(_one(job, state, terms.get(key[0]), its_runs, words_of, set_off))
    return out


def _one(job: Job, state: str, part: PartTerms | None, runs: list[sqlite3.Row],
         words_of: Callable[[str, str], str] | None, set_off: Callable[[str], str] | None) -> dict[str, Any]:
    details = part.describe(job) if part is not None else JobDetails()
    what = job.what or details.title or (words_of(job.part, job.purpose) if words_of is not None else "") or job.purpose
    shown = [_run(r, set_off) for r in runs[:MOST_RUNS]]
    return {
        "id": f"{job.part}:{job.purpose}", "part": job.part, "purpose": job.purpose,
        "feature": part.label if part is not None else job.part, "what": what, "state": state,
        "due": utc_iso(job.at), "repeats": repeats_words(job.every_s),
        "added_at": utc_iso(job.added_at) if job.added_at else "",
        "first_run": shown[-1]["at"] if shown else "", "tries": len(runs),
        "failed_runs": sum(1 for r in runs if r["outcome"] in ("failed", "cut off", "gave up", "skipped",
                                                                "keeps trying")),
        "failures": job.failures, "allowed": part.allowed if part is not None else 0,
        "ending": part.ending if part is not None else "", "owner_told": bool(part and part.tell_owner),
        "run_again_allowed": bool(part and part.may_run_again),
        "may_run_again": bool(part and part.may_run_again) and state in (WAITING, FAILED),
        "may_clear": state == FAILED,
        "step": job.step, "last_error": job.last_error,
        "running_since": utc_iso(job.running_since) if job.running_since else "",
        "details": [{"label": label, "value": value} for label, value in details.lines], "link": details.link,
        "runs": shown,
    }
