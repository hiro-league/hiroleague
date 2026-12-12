"""The Events page's routes (Hiro Row 1 - Mind A): one day of what Hiro's parts did, for debugging them. Each route
calls its tool (``tools/mind_events.py``). Under ``/mind``: ``/events`` is the admin's live stream (``events.py``).

- ``GET /mind/events?day=YYYY-MM-DD[&to=YYYY-MM-DD]``: the events the hub received that day (or from it to ``to``).
- ``GET /mind/held``: what the gate holds now.
- ``GET /mind/looks?day=``: the reminder agent's look rounds that day.
- ``GET /mind/wakes?day=``: the time trigger's wakes that day (Hiro Row 1 - Mind B).
- ``GET /mind/extraction-runs?day=``: memory extraction's runs that day.
- ``PUT /mind/note``: the owner's note on a wake or a run.

A day is the house's; none is today. Every route that takes ``day`` also takes ``to``, a span's last day (at most 31
days in all), and answers both; a span that isn't one is refused with words (400).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import SelectedWorkspaceIdDep
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.mind_events import (
    MindEventsTool,
    MindExtractionRunsTool,
    MindHeldTool,
    MindLooksTool,
    MindNoteTool,
    MindWakesTool,
)

mind_events_router = APIRouter()

DayQuery = Query(None, description="The house's day, YYYY-MM-DD (default: today); a span's first day")
ToQuery = Query(None, description="A span's last day, YYYY-MM-DD (default: the day alone)")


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
    to: str
    events: list[HubEventOut]


class HeldEventOut(HubEventOut):
    held_by: str
    held_words: str
    review_at: str


class MindHeldOut(BaseModel):
    held: list[HeldEventOut]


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
    to: str
    rounds: list[LookRoundOut]


class OwnerNoteOut(BaseModel):
    verdict: str  # right, wrong, or "" for none yet
    words: str


class GroupFactsOut(BaseModel):
    group: str
    facts: list[str]


class StartOut(BaseModel):
    at: str
    words: str
    answered: bool
    intent: str = ""  # where Hiro was going with it ("" on a wake kept before it was shown)


class SaidOut(BaseModel):
    who: str
    at: str
    words: str


class WakeShownOut(BaseModel):
    """What the initiation turn was shown."""

    last_talked: str
    reaching_out: str = ""  # the character's own text on how it reaches out ("" for none)
    about: list[GroupFactsOut]
    mind: list[str]
    skills: list[str]
    starts: list[StartOut]
    recent: list[SaidOut]


class WakeDecisionOut(BaseModel):
    speak: bool
    skill: str = ""
    intent: str = ""
    why_now: str = ""
    silence_reason: str = ""


class MessageHeldOut(BaseModel):
    rule: str
    words: str
    until: str


class WakeMessageOut(BaseModel):
    """The message a wake wrote: when the gate held it at sending, and when it left ("" when it hasn't)."""

    text: str
    at: str
    held: MessageHeldOut | None
    sent_at: str
    event_id: str  # the event it became on this page, "" when none was kept


class WakeAnswerOut(BaseModel):
    text: str
    at: str


class WakeOut(BaseModel):
    """One wake of the time trigger, as the Initiation view shows it."""

    id: str
    record_id: int
    at: str
    person: str
    character: str
    every: str
    # held, not_run, quiet, failed, or for a wake that wrote a message: sent, message_held, held_sent, dropped, not_sent
    ended: str
    words: str
    gate: GateJudgementOut | None
    shown: WakeShownOut | None
    decision: WakeDecisionOut | None
    ai: AiCallOut | None
    took_ms: int
    message: WakeMessageOut | None
    answer: WakeAnswerOut | None
    story_id: str
    note: OwnerNoteOut


class MindWakesOut(BaseModel):
    day: str
    to: str
    wakes: list[WakeOut]


class EditDoneOut(BaseModel):
    kind: str
    where: str
    what: str
    before: str = ""
    why: str = ""


class RunGivenOut(BaseModel):
    about: list[GroupFactsOut] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)


class ExtractionRunOut(BaseModel):
    """One run of memory extraction, as the Initiation view shows it."""

    id: str
    record_id: int
    at: str
    person: str
    took_ms: int
    ai: AiCallOut | None
    outcome: str
    story_id: str
    exchanges: list[SaidOut]
    edits: list[EditDoneOut]
    given: RunGivenOut | None
    note: OwnerNoteOut


class MindExtractionRunsOut(BaseModel):
    day: str
    to: str
    runs: list[ExtractionRunOut]


class NoteIn(BaseModel):
    kind: str = Field(description="What the note is on: wake or run")
    record_id: int
    verdict: str = Field(description="right or wrong")
    words: str = Field(default="", max_length=500)


class NoteOut(BaseModel):
    kind: str
    record_id: int
    verdict: str
    words: str


def _workspace(workspace_id: str | None) -> Path:
    entry, _ = resolve_workspace(workspace_id)
    return Path(entry.path)


def _day(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def _span(tool: Any, workspace_id: str | None, day: date | None, to: date | None) -> dict[str, Any]:
    """A day-or-span tool's answer, with a span that isn't one refused in words."""
    try:
        return asdict(tool.execute(_day(day), workspace_path=_workspace(workspace_id), to=_day(to)))
    except ValueError as exc:  # parse_span's words: the last day before the first, or too many days
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _events(workspace_id: str | None, day: date | None, to: date | None) -> MindEventsOut:
    return MindEventsOut.model_validate(_span(MindEventsTool(), workspace_id, day, to))


def _held(workspace_id: str | None) -> MindHeldOut:
    return MindHeldOut.model_validate(asdict(MindHeldTool().execute(workspace_path=_workspace(workspace_id))))


def _looks(workspace_id: str | None, day: date | None, to: date | None) -> MindLooksOut:
    return MindLooksOut.model_validate(_span(MindLooksTool(), workspace_id, day, to))


@mind_events_router.get("/mind/events", response_model=MindEventsOut)
async def mind_events(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery,
                      to: date | None = ToQuery) -> MindEventsOut:
    """The events the hub received on the house's day (or span), newest first."""
    return await run_in_threadpool(_events, workspace_id, day, to)


@mind_events_router.get("/mind/held", response_model=MindHeldOut)
async def mind_held(workspace_id: SelectedWorkspaceIdDep) -> MindHeldOut:
    """What the permission gate holds now."""
    return await run_in_threadpool(_held, workspace_id)


@mind_events_router.get("/mind/looks", response_model=MindLooksOut)
async def mind_looks(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery,
                     to: date | None = ToQuery) -> MindLooksOut:
    """The reminder agent's look rounds on the house's day (or span), newest first."""
    return await run_in_threadpool(_looks, workspace_id, day, to)


def _wakes(workspace_id: str | None, day: date | None, to: date | None) -> MindWakesOut:
    return MindWakesOut.model_validate(_span(MindWakesTool(), workspace_id, day, to))


def _runs(workspace_id: str | None, day: date | None, to: date | None) -> MindExtractionRunsOut:
    return MindExtractionRunsOut.model_validate(_span(MindExtractionRunsTool(), workspace_id, day, to))


def _note(workspace_id: str | None, body: NoteIn) -> NoteOut:
    from hirocli.domain.mind_records import NoteError

    try:
        result = MindNoteTool().execute(body.kind, body.record_id, body.verdict, body.words,
                                        workspace_path=_workspace(workspace_id))
    except NoteError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return NoteOut.model_validate(asdict(result))


@mind_events_router.get("/mind/wakes", response_model=MindWakesOut)
async def mind_wakes(workspace_id: SelectedWorkspaceIdDep, day: date | None = DayQuery,
                     to: date | None = ToQuery) -> MindWakesOut:
    """The time trigger's wakes on the house's day (or span), newest first."""
    return await run_in_threadpool(_wakes, workspace_id, day, to)


@mind_events_router.get("/mind/extraction-runs", response_model=MindExtractionRunsOut)
async def mind_extraction_runs(workspace_id: SelectedWorkspaceIdDep,
                               day: date | None = DayQuery, to: date | None = ToQuery) -> MindExtractionRunsOut:
    """Memory extraction's runs on the house's day (or span), newest first."""
    return await run_in_threadpool(_runs, workspace_id, day, to)


@mind_events_router.put("/mind/note", response_model=NoteOut)
async def mind_note(workspace_id: SelectedWorkspaceIdDep, body: NoteIn) -> NoteOut:
    """The owner's note on a wake or a run: right or wrong, and a few words."""
    return await run_in_threadpool(_note, workspace_id, body)
