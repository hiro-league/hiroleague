"""The reminders page's routes (Hiro Row 1 - Mind A, plain reminders): the signed-in person's own reminders, listed,
edited and marked done. Each route calls its tool (``tools/reminders.py``), held to the person: a person reaches only their own
reminders, the owner too (their chat user's, as their conversations).
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.reminders import ReminderEditTool, ReminderListTool, ReminderMarkTool, ReminderNoteResult
from hirocli.tools.rights import Acting

reminders_router = APIRouter()


class ReminderHistoryOut(BaseModel):
    at: str
    text: str


class ReminderTimeOut(BaseModel):
    at: str
    all_day: bool
    state: str


class ReminderRepeatOut(BaseModel):
    every: int
    unit: str
    weekdays: list[str]
    month_day: int | None
    month_weekday: str
    times_per_week: int | None
    counted_from: str
    starts: str
    ends_on: str
    ends_after: int | None
    skip: list[str]


class ReminderAspectsOut(BaseModel):
    how_early: str
    done: str
    time_does: str
    importance: str
    asked: str


class ReminderOut(BaseModel):
    """One reminder as the page shows it: its words, fields, status, history and times (named as the frontend's
    type)."""

    id: int
    title: str
    emoji: str
    prompt: str
    about_person: str
    place: str
    date: str
    time: str
    part_of_day: str
    deadline: str
    early_alerts: list[int]
    repeat: ReminderRepeatOut | None
    importance: str
    # The page saves the whole reminder back: a field missing here comes back empty from a save and wipes the stored
    # one (aspects and stays_worth did), so every field the store keeps is here but those test_reminders_route names.
    stays_worth: int
    aspects: ReminderAspectsOut
    status: str
    asked_by: str
    follow_up: bool
    next_look: str
    words_behind: bool
    created_at: str
    updated_at: str
    closed_at: str
    history: list[ReminderHistoryOut]
    times: list[ReminderTimeOut]


class RemindersOut(BaseModel):
    reminders: list[ReminderOut]


class ReminderEditIn(BaseModel):
    """The page's save: the reminder's words and fields, and its status."""

    reminder: dict[str, Any] = Field(description="Its words and fields, as the list gives them")
    status: str


class ReminderMarkIn(BaseModel):
    """What became of some of a reminder's times."""

    times: list[str] = Field(description="The times, each as the list gives it")
    answer: str = Field(description="done, missed, or unmarked to take it back")


def _workspace(workspace_id: str | None) -> Path:
    entry, _ = resolve_workspace(workspace_id)
    return Path(entry.path)


def _acting(request: Request, workspace_path: Path) -> Acting:
    """The signed-in person, as the reminders tools act for them: their chat user and their roles."""
    from hirocli.domain.data_store import chat_user_id
    from hirocli.domain.talkers import is_owner
    from hirocli.tools.rights import acting_for

    person = request.state.admin_person
    owner = is_owner(person)
    user_id = chat_user_id(workspace_path, person.person_id, owner=owner)
    return acting_for(workspace_path, person_id=person.person_id, name=person.name, user_id=user_id, owner=owner)


def _list(workspace_id: str | None, request: Request) -> RemindersOut:
    path = _workspace(workspace_id)
    # Hiro's own ideas come too, each saying so (asked_by): the page shows them behind their own filter
    result = ReminderListTool().execute(with_hiros=True, workspace_path=path, acting=_acting(request, path))
    return RemindersOut.model_validate(asdict(result))


def _edit(workspace_id: str | None, request: Request, reminder_id: int, body: ReminderEditIn) -> Any:
    path = _workspace(workspace_id)
    return ReminderEditTool().execute(reminder_id, body.reminder, body.status, workspace_path=path,
                                      acting=_acting(request, path))


def _mark(workspace_id: str | None, request: Request, reminder_id: int, body: ReminderMarkIn) -> Any:
    path = _workspace(workspace_id)
    return ReminderMarkTool().execute(reminder_id, body.times, body.answer, workspace_path=path,
                                      acting=_acting(request, path))


def _saved(result: ReminderNoteResult) -> Any:
    """The reminder as saved, or why it wasn't, in words."""
    if result.outcome != "changed" or result.reminder is None:
        return api_failure(result.message, 404 if "doesn't exist" in result.message or "no reminder" in result.message
                           else 400)
    return result.reminder


@reminders_router.get("/reminders", response_model=RemindersOut)
async def list_reminders(workspace_id: WorkspaceIdDep, request: Request) -> RemindersOut:
    """The signed-in person's reminders, open and closed, with each one's history."""
    return await run_in_threadpool(_list, workspace_id, request)


@reminders_router.put("/reminders/{reminder_id}", response_model=ReminderOut)
async def edit_reminder(reminder_id: int, body: ReminderEditIn, workspace_id: WorkspaceIdDep,
                        request: Request) -> Any:
    """Save the person's own edit of one of their reminders; 400 with words when it can't be saved."""
    return _saved(await run_in_threadpool(_edit, workspace_id, request, reminder_id, body))


@reminders_router.post("/reminders/{reminder_id}/times", response_model=ReminderOut)
async def mark_reminder(reminder_id: int, body: ReminderMarkIn, workspace_id: WorkspaceIdDep,
                        request: Request) -> Any:
    """Say what became of some of one reminder's times; answers it as saved, 400 with words when it can't be."""
    return _saved(await run_in_threadpool(_mark, workspace_id, request, reminder_id, body))
