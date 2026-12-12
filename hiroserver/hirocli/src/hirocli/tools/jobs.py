"""The Background work page's tools (Ground B phase 10): every job and its runs, and the owner's two actions on a job,
Run again and Clear. The read is ``domain/jobs_view.py``'s; the table's changes are ``domain/wake_ups.py``'s.

A part's terms (may a job run again, is it running now) are the running core's runner's: the admin passes it in
(``scheduler``). Run again and Clear are the admin's alone (no surface of their own): without the runner they refuse,
since nothing could say whether the job's part allows it or whether it is running. Not Hiro's tools.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.timestamps import utc_now

from .base import Tool, ToolParam

if TYPE_CHECKING:
    from ..runtime.running_work import RunningWork
    from ..runtime.scheduler import Scheduler

_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)
_PART = ToolParam(str, "The part the job belongs to (\"reminders\", \"memory\")")
_PURPOSE = ToolParam(str, "The job's key within its part")


class JobsError(Exception):
    """A job the owner can't act on, with words for a person."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


def _resolve(workspace: str | None, workspace_path: Path | None) -> Path:
    if workspace_path is not None:
        return workspace_path
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


def running_now(workspace_path: Path, running_work: RunningWork | None = None) -> list[dict[str, Any]]:
    """The live work running in a core now (Hiro's turns, the apps' asks: who, what kind, its name, since when), which
    a stop waits for (Ground B, phase 12). ``running_work`` is the core's own, given by the core that asks; another
    workspace's core is asked through its control port. Empty when that core doesn't run or doesn't answer. The jobs
    are left out: the Background work page lists them, and they run again after a start."""
    if running_work is not None:
        return [e.to_dict() for e in running_work.live()]
    from .server_control import live_work

    return live_work(workspace_path) or []


@dataclass
class JobsResult:
    # The table's jobs, the earliest first, then the jobs that ended lately; each with its times, terms and runs
    jobs: list[dict[str, Any]] = field(default_factory=list)
    # The live work running now, beside the jobs (running_now)
    running_now: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class JobActionResult:
    part: str = ""
    purpose: str = ""
    done: str = ""  # "run again" or "cleared"


class JobsTool(Tool):
    name = "jobs"
    description = (
        "Every job of the core's job table (the work Hiro's parts do in the background: memory saves, reminders, "
        "app upgrades, imports, messages waiting) and the jobs that ended in the last week: where each stands, its "
        "times, its failures, its part's terms, its details and its runs"
    )
    params = {"workspace": _WORKSPACE}
    surfaces = frozenset({"cli"})

    def execute(self, workspace: str | None = None, *, workspace_path: Path | None = None,
                scheduler: Scheduler | None = None, running_work: RunningWork | None = None) -> JobsResult:
        from ..domain import jobs_view, mind_events

        path = _resolve(workspace, workspace_path)
        now = utc_now()
        terms = scheduler.terms() if scheduler is not None else {}
        running = scheduler.is_running if scheduler is not None else None
        set_off = mind_events.set_off_since(path, now - timedelta(days=jobs_view.ENDED_DAYS))
        return JobsResult(jobs=jobs_view.jobs(path, terms, now, running, mind_events.job_words(path), set_off),
                          running_now=running_now(path, running_work))


class JobRunAgainTool(Tool):
    name = "job_run_again"
    description = "Run a job again now, its failures back to 0: only where its part allows it, never while it runs"
    params = {"part": _PART, "purpose": _PURPOSE, "workspace": _WORKSPACE}
    surfaces: frozenset[str] = frozenset()

    def execute(self, part: str, purpose: str, workspace: str | None = None, *,
                workspace_path: Path | None = None, scheduler: Scheduler | None = None) -> JobActionResult:
        from ..domain import wake_ups

        if scheduler is None:
            raise JobsError("A job runs again only while the core runs")
        registration = scheduler.registration(part)
        if registration is None or not registration.may_run_again:
            raise JobsError("This job's feature doesn't let it run again: running its work twice may not be safe")
        if scheduler.is_running(part, purpose):
            raise JobsError("This job is running now; it can't be run again until it ends")
        if not wake_ups.run_again(_resolve(workspace, workspace_path), part, purpose, utc_now()):
            raise JobsError("This job is no longer waiting: it ended or is running")
        return JobActionResult(part=part, purpose=purpose, done="run again")


class JobClearTool(Tool):
    name = "job_clear"
    description = "Clear a job that failed for good: it leaves the table, its runs stay"
    params = {"part": _PART, "purpose": _PURPOSE, "workspace": _WORKSPACE}
    surfaces: frozenset[str] = frozenset()

    def execute(self, part: str, purpose: str, workspace: str | None = None, *,
                workspace_path: Path | None = None, scheduler: Scheduler | None = None) -> JobActionResult:
        from ..domain import wake_ups

        if scheduler is not None and scheduler.is_running(part, purpose):
            raise JobsError("This job is running now; only a job that ended can be cleared")
        if not wake_ups.clear_failed(_resolve(workspace, workspace_path), part, purpose):
            raise JobsError("Only a job that failed for good can be cleared")
        return JobActionResult(part=part, purpose=purpose, done="cleared")
