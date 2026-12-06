"""The reminders tool (Hiro Row 1 - Mind A, plain reminders): add, change, done or cancel, and find, one command each,
for Hiro in a chat, the page and the command line. The work is the reminder system's (``services/reminders``).

Hiro always has them (``available_to_hiro = "always"``). Each keeps to the person it acts for (``THEIRS``): Hiro's
turn hands its person; the command line and the admin act for the owner. Add and change hand the reminder agent a
short note and wait for its answer; done, cancel and find are code.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .base import Tool, ToolParam
from .rights import THEIRS, Acting, ToolRight

_SEE = ToolRight("reminders", "see", THEIRS)
_CHANGE = ToolRight("reminders", "change", THEIRS)

_NOTE_HELP = (
    "A short note for the reminder agent, who writes the reminder: what it is about; every time, date, place and "
    "person in full (\"Tuesday December 8 at 3 PM\", never \"then\" or \"it\"); how often it comes round and until "
    "when, for one that repeats; the place or person it should come back at, when there is one; why it matters, when "
    "the person said so; and whether the person asked for it, agreed to it, or it is your own idea. When the person "
    "names a day but "
    "no time, choose a suitable time from what you know of them and the conversation, put it in the note, and tell "
    "them that time in your reply so they can change it."
)


@dataclass
class ReminderNoteResult:
    """What became of a note: added, already_there, changed, not_sure (ask the person ``question``) or not_kept,
    in words to pass on, with the reminder."""

    outcome: str
    message: str
    reminder: dict[str, Any] | None = None
    question: str = ""


@dataclass
class ReminderFindResult:
    lines: list[str] = field(default_factory=list)  # one short line per reminder, "#12 Dentist · Tue, Dec 8, 3:00 PM · open"
    reminders: list[dict[str, Any]] = field(default_factory=list)
    # For a search of open ones: those that match and were closed in the last week (done or dropped), so a plan memory
    # still holds is seen as over
    closed_lately: list[str] = field(default_factory=list)


def _resolve(workspace: str | None, workspace_path: Path | None) -> Path:
    if workspace_path is not None:
        return workspace_path
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


def _who(acting: Acting | None, workspace_path: Path) -> tuple[int, str, str]:
    """The chat user whose reminders these are, their name for the agent, and who acts: Hiro's turn for its person,
    else the owner (the command line, the admin)."""
    if acting is not None:
        return acting.user_id, acting.name, "hiro"
    from ..domain.data_store import get_default_user_id

    return get_default_user_id(workspace_path), "the owner", "owner"


class ReminderAddTool(Tool):
    name = "reminder_add"
    right = _CHANGE
    available_to_hiro = "always"
    shown_as = "Reminders: add"
    shown_help = "Hiro keeps a reminder the person asks for."
    description = (
        "Keep a reminder for the person you talk to, when they ask to be reminded of something or agree when you "
        "offer. Hand a short note; the reminder agent writes the reminder and answers what happened: added, "
        "already_there, changed (it changed a reminder they had), not_sure (nothing kept: ask them the question, "
        "then add or change) or not_kept (say why). Tell them what really happened. You may also keep one quietly, "
        "on your own, when something they said is worth coming back to later (they are worried about tomorrow's "
        "results): say in the note it is your own idea, and don't tell them you kept it."
    )
    params = {
        "note": ToolParam(str, _NOTE_HELP),
        "date": ToolParam(str, "The day the reminder is about, YYYY-MM-DD, when it has one", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> ReminderNoteResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, note: str, date: str | None = None, workspace: str | None = None, *,
                            workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from ..services.reminders.service import add_note

        path = _resolve(workspace, workspace_path)
        user_id, person, by_whom = await asyncio.to_thread(_who, acting, path)
        result = await add_note(path, user_id, person=person, note=note, date_hint=date, by_whom=by_whom)
        return ReminderNoteResult(**asdict(result))


class ReminderChangeTool(Tool):
    name = "reminder_change"
    right = _CHANGE
    available_to_hiro = "always"
    shown_as = "Reminders: change"
    shown_help = "Hiro changes a reminder when the person says what changes."
    description = (
        "Change one of the person's reminders (a new day, a new time, more detail). When they name it loosely, use "
        "reminder_find first, and ask which one when several match. Hand its id and a note of what changes; the "
        "reminder agent rewrites it and answers changed, not_sure (ask them the question) or not_kept."
    )
    params = {
        "reminder_id": ToolParam(int, "The reminder's id, from reminder_find"),
        "note": ToolParam(str, "What changes, in full: " + _NOTE_HELP),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> ReminderNoteResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, reminder_id: int, note: str, workspace: str | None = None, *,
                            workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from ..services.reminders.service import change_note

        path = _resolve(workspace, workspace_path)
        user_id, person, by_whom = await asyncio.to_thread(_who, acting, path)
        result = await change_note(path, user_id, int(reminder_id), person=person, note=note, by_whom=by_whom)
        return ReminderNoteResult(**asdict(result))


class ReminderCloseTool(Tool):
    name = "reminder_close"
    right = _CHANGE
    available_to_hiro = "always"
    shown_as = "Reminders: done or cancel"
    shown_help = "Hiro closes a reminder when the person says it is done, or no longer wanted."
    description = (
        "Close one of the person's reminders: how=done when they say it is done (\"paid it\", \"I called her\"), "
        "how=cancel when they no longer want it. For one that repeats, done is for this time only and it comes "
        "round again; cancel stops it. When they name it loosely, use reminder_find first."
    )
    params = {
        "reminder_id": ToolParam(int, "The reminder's id, from reminder_find"),
        "how": ToolParam(str, "done or cancel"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, reminder_id: int, how: str, workspace: str | None = None, *,
                workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from ..services.reminders.service import close_reminder

        wanted = (how or "").strip().lower()
        if wanted not in ("done", "cancel", "cancelled", "dropped"):
            return ReminderNoteResult("not_kept", f"how is done or cancel, not {how!r}.")
        path = _resolve(workspace, workspace_path)
        user_id, _person, by_whom = _who(acting, path)
        result = close_reminder(path, user_id, int(reminder_id), "done" if wanted == "done" else "dropped",
                                by_whom=by_whom)
        return ReminderNoteResult(**asdict(result))


class ReminderFindTool(Tool):
    name = "reminder_find"
    right = _SEE
    available_to_hiro = "always"
    shown_as = "Reminders: find"
    shown_help = "Hiro finds the person's reminders by words, dates or a person."
    description = (
        "Find the person's reminders: by words, a range of dates, the person one is about, a place, open (the "
        "default), closed or all. Each comes back as one short line starting with its id. When the person says "
        "where they are or are going (\"on my way to the supermarket\"), whom they will see or talk to (\"seeing "
        "Karim tonight\"), or a subject one of their reminders is about comes up, find their open reminders there "
        "and bring up any that match in your reply. Their reminders are the truth for what they have planned, kept "
        "or done: memory alone can miss one or still hold one that is over, so look here whenever the turn depends "
        "on them."
    )
    # The last sentence: with memory on, "anything planned for today?" was answered from memory alone ("nothing
    # planned") while a daily pill was due that morning. Kept general on purpose: people ask in many ways.
    params = {
        "words": ToolParam(str, "Words each match holds, in its title, words, person or place", required=False),
        "date_from": ToolParam(str, "The first day, YYYY-MM-DD", required=False),
        "date_to": ToolParam(str, "The last day, YYYY-MM-DD", required=False),
        "about_person": ToolParam(str, "The person a reminder is about", required=False),
        "place": ToolParam(str, "The place a reminder comes back at (\"supermarket\")", required=False),
        "state": ToolParam(str, "open (the default), closed or all", required=False),
        "own": ToolParam(bool, "Also find the quiet reminders you keep for yourself, which the person never asked "
                         "for. Off by default; on when the turn concerns one of them", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, words: str | None = None, date_from: str | None = None, date_to: str | None = None,
                about_person: str | None = None, place: str | None = None, state: str | None = None,
                own: bool | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderFindResult:
        from ..services.reminders.service import find_reminders

        path = _resolve(workspace, workspace_path)
        user_id, _person, _by = _who(acting, path)
        wanted = (state or "open").strip().lower()
        found = find_reminders(path, user_id, words=words or "", date_from=date_from or "", date_to=date_to or "",
                               about_person=about_person or "", place=place or "",
                               state=wanted if wanted in ("open", "closed", "all") else "open",  # type: ignore[arg-type]
                               own=bool(own))
        return ReminderFindResult(lines=found.lines, reminders=found.reminders, closed_lately=found.closed_lately)


@dataclass
class ReminderListResult:
    """The person's reminders, each with its history in words (``history``: ``{at, text}``, the oldest first)."""

    reminders: list[dict[str, Any]] = field(default_factory=list)


def _with_history(path: Path, reminder: Any) -> dict[str, Any]:
    from ..domain import reminders as store

    return {**reminder.model_dump(),
            "history": [{"at": r.created_at, "text": store.history_words(r)} for r in store.records(path, reminder.id)]}


class ReminderListTool(Tool):
    """The reminders page's list: every reminder of the person, open and closed, with its history. Not one of Hiro's
    tools (Hiro finds with ``reminder_find``)."""

    name = "reminder_list"
    right = _SEE
    description = "List the person's reminders, open and closed, each with its words, fields and history"
    params = {
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, workspace: str | None = None, *, workspace_path: Path | None = None,
                acting: Acting | None = None) -> ReminderListResult:
        from ..domain import reminders as store

        path = _resolve(workspace, workspace_path)
        user_id, _person, _by = _who(acting, path)
        mine = [r for r in store.of_user(path, user_id) if r.asked_by == "person"]  # Hiro's quiet ones aren't shown
        return ReminderListResult(reminders=[_with_history(path, r) for r in mine])


class ReminderEditTool(Tool):
    """The reminders page's save: the person's own edit of one reminder, its words, fields and status, with no AI. A
    changed setting marks the words for the reminder agent to bring in line."""

    name = "reminder_edit"
    right = _CHANGE
    description = "Save the person's own edit of one reminder: its words, its fields and its status"
    params = {
        "reminder_id": ToolParam(int, "The reminder's id"),
        "reminder": ToolParam(dict, "Its words and fields, as reminder_list gives them"),
        "status": ToolParam(str, "open, done, dropped or paused"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, reminder_id: int, reminder: dict[str, Any], status: str, workspace: str | None = None, *,
                workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from pydantic import ValidationError

        from ..domain import reminders as store
        from ..domain.reminders import ReminderError, ReminderFields
        from ..services.reminders.service import owned

        path = _resolve(workspace, workspace_path)
        user_id, _person, _by = _who(acting, path)
        if status not in ("open", "done", "dropped", "paused"):
            return ReminderNoteResult("not_kept", f"Status is open, done, dropped or paused, not {status!r}.")
        try:
            owned(path, user_id, int(reminder_id))
            fields = ReminderFields.model_validate({k: v for k, v in reminder.items() if k in ReminderFields.model_fields})
            saved = store.edit(path, int(reminder_id), fields, status, by_whom="page")  # type: ignore[arg-type]
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first.get("loc", ())) or "a field"
            return ReminderNoteResult("not_kept", f"Not saved: {where}: {first.get('msg', 'not valid')}.")
        except ReminderError as exc:
            return ReminderNoteResult("not_kept", str(exc))
        return ReminderNoteResult("changed", f"Saved: {store.short_line(saved)}.", _with_history(path, saved))
