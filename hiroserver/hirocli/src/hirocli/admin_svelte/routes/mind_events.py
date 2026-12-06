"""The Events page's routes (Hiro Row 1 - Mind A): one day of what Hiro's parts did, for debugging them. Each route
calls its tool (``tools/mind_events.py``). Under ``/mind``: ``/events`` is the admin's live stream (``events.py``).

- ``GET /mind/events?day=YYYY-MM-DD``: the events the hub received that day.
- ``GET /mind/held``: what the gate holds now.
- ``GET /mind/wake-ups?day=``: the scheduler's wake-ups that ran that day, and (today) what still waits.
- ``GET /mind/looks?day=``: the reminder agent's look rounds that day.

A day is the house's; none is today.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import SelectedWorkspaceIdDep
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.mind_events import MindEventsTool, MindHeldTool, MindLooksTool, MindWakeUpsTool

mind_events_router = APIRouter()

DayQuery = Query(None, description="The house's day, YYYY-MM-DD (default: today)")


class FactOut(BaseModel):
    label: str
    value: str


class AiCallOut(BaseModel):
    """A part's AI calls: the model, the tokens and the cost (several calls added up)."""

    model: str
    tokens_in: int
    tokens_out: int
    cost: float
    calls: int = 1


class EventStepOut(BaseModel):
    """One part's work on an event: what it took in and gave out, how long (None: no time of its own), its AI call."""

    part: str
    at: str
    ms: int | None
    took_in: list[FactOut]
    gave_out: list[FactOut]
    ai: AiCallOut | None


class RuleCheckOut(BaseModel):
    rule: str
    label: str
    answer: str  # pass, next (nothing to say), wait or drop
    words: str


class GateJudgementOut(BaseModel):
    """One time the gate judged an event: every rule it read, in order, and its verdict (until when, for a wait)."""

    at: str
    verdict: str
    until: str
    story_id: str
    checks: list[RuleCheckOut]


class HubEventOut(BaseModel):
    """One event the hub received, as the Events page shows it (named as the frontend's type)."""

    id: str
    at: str
    kind: str
    kind_label: str
    about: str
    for_whom: str
    chosen_by: str
    pressing: str
    explicit: bool
    wants_wording: bool
    verdict: str  # passed, held or dropped
    rule: str
    words: str
    route: str  # turn, delivery, or "" when it went nowhere
    outcome: str
    story_id: str
    judgements: list[GateJudgementOut]
    steps: list[EventStepOut]


class MindEventsOut(BaseModel):
    day: str
    events: list[HubEventOut]


class HeldEventOut(HubEventOut):
    held_by: str
    held_words: str
    review_at: str


class MindHeldOut(BaseModel):
    held: list[HeldEventOut]


class WakeUpOut(BaseModel):
    id: str
    at: str
    due_at: str
    what: str
    part: str
    set_by: str
    repeats: str
    state: str  # ran or waiting
    outcome: str  # done or failed, for one that ran
    took_ms: int
    set_off: str
    story_id: str


class MindWakeUpsOut(BaseModel):
    day: str
    wake_ups: list[WakeUpOut]


class LookItemOut(BaseModel):
    reminder_id: int
    reminder: str
    read: list[str]
    outcome: str  # nothing_yet, check_in, changed, over, skipped, left_out or not_read
    did: str


class LookRoundOut(BaseModel):
    id: str
    at: str
    person: str
    took_ms: int
    ai: AiCallOut | None
    outcome: str
    story_id: str
    items: list[LookItemOut]


class MindLooksOut(BaseModel):
    day: str
    rounds: list[LookRoundOut]


def _workspace(workspace_id: str | None) -> Path:
    entry, _ = resolve_workspace(workspace_id)
    return Path(entry.path)


def _day(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def _events(workspace_id: str | None, day: date | None) -> MindEventsOut:
    result = MindEventsTool().execute(_day(day), workspace_path=_workspace(workspace_id))
    return MindEventsOut.model_validate(asdict(result))


def _held(workspace_id: str | None) -> MindHeldOut:
    return MindHeldOut.model_validate(asdict(MindHeldTool().execute(workspace_path=_workspace(workspace_id))))


def _wake_ups(workspace_id: str | None, day: date | None) -> MindWakeUpsOut:
    result = MindWakeUpsTool().execute(_day(day), workspace_path=_workspace(workspace_id))
    return MindWakeUpsOut.model_validate(asdict(result))


def _looks(workspace_id: str | None, day: date | None) -> MindLooksOut:
    result = MindLooksTool().execute(_day(day), workspace_path=_workspace(workspace_id))
    return MindLooksOut.model_validate(asdict(result))


@mind_events_router.get("/mind/events", response_model=MindEventsOut)
async def mind_events(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery) -> MindEventsOut:
    """The events the hub received on the house's day, newest first."""
    return await run_in_threadpool(_events, workspace_id, day)


@mind_events_router.get("/mind/held", response_model=MindHeldOut)
async def mind_held(workspace_id: SelectedWorkspaceIdDep) -> MindHeldOut:
    """What the permission gate holds now."""
    return await run_in_threadpool(_held, workspace_id)


@mind_events_router.get("/mind/wake-ups", response_model=MindWakeUpsOut)
async def mind_wake_ups(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery) -> MindWakeUpsOut:
    """The scheduler's wake-ups that ran on the house's day, and (today) what still waits."""
    return await run_in_threadpool(_wake_ups, workspace_id, day)


@mind_events_router.get("/mind/looks", response_model=MindLooksOut)
async def mind_looks(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery) -> MindLooksOut:
    """The reminder agent's look rounds on the house's day, newest first."""
    return await run_in_threadpool(_looks, workspace_id, day)
