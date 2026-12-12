"""The Background work page's routes (Ground B phase 10): every job of the job table and the jobs that ended lately,
and the owner's two actions on a job. Each route calls its tool (``tools/jobs.py``), with the running core's runner.

- ``GET /jobs``: every job, with its times, terms, details and runs (the page reads it again every few seconds).
- ``POST /jobs/run-again``: the owner runs a job again, where its part allows it, never while it runs.
- ``POST /jobs/clear``: the owner clears a job that failed for good.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.jobs import JobClearTool, JobRunAgainTool, JobsError, JobsTool

jobs_router = APIRouter()


class JobLineOut(BaseModel):
    label: str
    value: str


class JobRunOut(BaseModel):
    """One run of a job: when it ran and was due, how long it took, how it ended, its step, error and story."""

    at: str
    due_at: str
    took_ms: int
    outcome: str  # done, failed, later, cut off, gave up, skipped or keeps trying
    step: str
    error: str
    words: str
    story_id: str
    set_off: str  # what the run set off: the events it sent, the held events it judged again, its look round


class JobOut(BaseModel):
    """One job, as the Background work page shows it (named as the frontend's type)."""

    id: str
    part: str
    purpose: str
    feature: str
    what: str
    state: str  # waiting, running, failed, done or skipped
    due: str
    repeats: str
    added_at: str
    first_run: str
    tries: int
    failed_runs: int
    failures: int
    allowed: int
    ending: str  # kept, skip, never ("" without the runner)
    owner_told: bool
    run_again_allowed: bool  # the feature's term
    may_run_again: bool  # the owner's button now: allowed, and the job waits or failed
    may_clear: bool
    step: str
    last_error: str
    running_since: str
    details: list[JobLineOut]
    link: str
    runs: list[JobRunOut]


class RunningOut(BaseModel):
    """One piece of live work running now (runtime/running_work.py's Entry): the app's name or the core, its kind,
    its name, since when (Ground B, phase 12)."""

    id: str
    who: str
    kind: str
    what: str
    name: str | None
    since: str
    limit_s: float | None
    story: str | None


class JobsOut(BaseModel):
    jobs: list[JobOut]
    running_now: list[RunningOut]


class JobPick(BaseModel):
    part: str
    purpose: str


class JobActionOut(BaseModel):
    part: str
    purpose: str
    done: str


def _workspace(workspace_id: str | None) -> Path:
    entry, _ = resolve_workspace(workspace_id)
    return Path(entry.path)


def _scheduler(request: Request) -> Any:
    return getattr(request.app.state.ctx, "scheduler", None)


def _running_work(request: Request) -> Any:
    return getattr(request.app.state.ctx, "running_work", None)


def _jobs(workspace_id: str | None, scheduler: Any, running_work: Any) -> JobsOut:
    result = JobsTool().execute(workspace_path=_workspace(workspace_id), scheduler=scheduler,
                                running_work=running_work)
    return JobsOut.model_validate(asdict(result))


def _run_again(workspace_id: str | None, scheduler: Any, pick: JobPick) -> JobActionOut:
    result = JobRunAgainTool().execute(pick.part, pick.purpose, workspace_path=_workspace(workspace_id),
                                       scheduler=scheduler)
    return JobActionOut.model_validate(asdict(result))


def _clear(workspace_id: str | None, scheduler: Any, pick: JobPick) -> JobActionOut:
    result = JobClearTool().execute(pick.part, pick.purpose, workspace_path=_workspace(workspace_id),
                                    scheduler=scheduler)
    return JobActionOut.model_validate(asdict(result))


@jobs_router.get("/jobs", response_model=JobsOut)
async def jobs(request: Request, workspace_id: WorkspaceIdDep) -> JobsOut:
    """Every job and the jobs that ended lately."""
    return await run_in_threadpool(_jobs, workspace_id, _scheduler(request), _running_work(request))


@jobs_router.post("/jobs/run-again", response_model=JobActionOut)
async def job_run_again(request: Request, workspace_id: WorkspaceIdDep,
                        pick: JobPick) -> JobActionOut | JSONResponse:
    """Run a job again now (the owner's)."""
    try:
        return await run_in_threadpool(_run_again, workspace_id, _scheduler(request), pick)
    except JobsError as exc:
        return api_failure(exc.words, 409)


@jobs_router.post("/jobs/clear", response_model=JobActionOut)
async def job_clear(request: Request, workspace_id: WorkspaceIdDep, pick: JobPick) -> JobActionOut | JSONResponse:
    """Clear a job that failed for good (the owner's)."""
    try:
        return await run_in_threadpool(_clear, workspace_id, _scheduler(request), pick)
    except JobsError as exc:
        return api_failure(exc.words, 409)
