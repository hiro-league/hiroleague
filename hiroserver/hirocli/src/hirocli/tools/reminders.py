"""The reminders tools (Hiro Row 1 - Mind A): Hiro's two, keep (add, change, done or cancel) and find, and the page's
three, list, edit and mark. The work is the reminder system's (``services/reminders``).

Hiro always has its two (``available_to_hiro = "always"``). Each keeps to the person it acts for (``THEIRS``): Hiro's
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
    "names a day but no time, only a part of the day, or a stretch of time (\"Tuesday evening\", \"next week\"), "
    "choose a suitable day and time from what you know of them and the conversation, put it in the note, and when they "
    "asked for the reminder, say lightly in your reply that you chose it, so they can change it."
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
    else the call's caller (the admin's signed-in person, the owner at this machine). A fix (Ground B phase 11): a
    call with no turn read the owner's reminders whoever made it; one that names nobody is refused now."""
    if acting is not None:
        return acting.user_id, acting.name, "hiro"
    from ..domain.callers import chat_user_of

    user_id, name, owner = chat_user_of(workspace_path, "Reading or changing reminders")
    return user_id, name, "owner" if owner else "person"


class ReminderKeepTool(Tool):
    """Add, change, done and cancel in one tool: the four change one of the person's reminders and share the note and
    the id, so the model chooses once and reads the note's help once (Michel, Mind A review). Find stays its own tool:
    it only reads, takes other params, and needs only the "see" right."""

    name = "reminder_keep"
    right = _CHANGE
    available_to_hiro = "always"
    shown_as = "Reminders: keep"
    shown_help = "Hiro adds, changes, closes or cancels the person's reminders."
    description = (
        "Keep the person's reminders. action=add when they ask to be reminded of something; you may also add one on "
        "your own when something they said is worth coming back to later, and say so in the note: it is a note "
        "to yourself, kept quietly, and it comes back to you as a moment to ask them about it. "
        "action=change when one of theirs changes (a new day, a new time, more detail); action=done when they "
        "say it is done (for one that repeats, this time only); action=cancel when they no longer want it. Change, "
        "done and cancel take its id: when they name it loosely, find it first, and ask which one when several match. "
        "Add and change hand a note to the reminder agent, who writes the reminder. The answer says what happened: "
        "added, already_there, changed, not_sure (nothing kept: ask the person its question) or not_kept (and why). "
        "When it is something they asked for, tell them the result as the answer gives it: nothing kept is never said "
        "as set."
    )
    # Hiro forgot the tool when nothing named it ("took my pill" closed no reminder; Mind A review)
    in_instructions = (
        "Keep the person's reminders with reminder_keep whenever what they say asks for one, changes one, or says one "
        "is done or no longer wanted, however they put it."
    )
    params = {
        "action": ToolParam(str, "add, change, done or cancel"),
        "note": ToolParam(str, "For add and change: " + _NOTE_HELP, required=False),
        "reminder_id": ToolParam(int, "For change, done and cancel: the reminder's id", required=False),
        "date": ToolParam(str, "For add: the day the reminder is about, YYYY-MM-DD, when it has one", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def runs_beside(self, args: dict[str, Any]) -> bool:
        # Two reminders asked for in one message each waited for the reminder agent in turn, about 5 s each. Only add:
        # its save compares with what was saved meanwhile (``service.add_note``)
        return str(args.get("action") or "").strip().lower() == "add"

    def execute(self, **kwargs: Any) -> ReminderNoteResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, action: str, note: str | None = None, reminder_id: int | None = None,
                            date: str | None = None, workspace: str | None = None, *,
                            workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from ..services.reminders.service import add_note, change_note, close_reminder

        wanted = (action or "").strip().lower()
        if wanted not in ("add", "change", "done", "cancel"):
            return ReminderNoteResult("not_kept", f"action is add, change, done or cancel, not {action!r}.")
        if wanted in ("add", "change") and not (note or "").strip():
            return ReminderNoteResult("not_kept", f"{wanted} needs a note.")
        if wanted != "add" and reminder_id is None:
            return ReminderNoteResult("not_kept", f"{wanted} needs the reminder's id: find it first.")
        path = _resolve(workspace, workspace_path)
        user_id, person, by_whom = await asyncio.to_thread(_who, acting, path)
        if wanted == "add":
            result = await add_note(path, user_id, person=person, note=str(note), date_hint=date, by_whom=by_whom)
        elif wanted == "change":
            result = await change_note(path, user_id, int(reminder_id), person=person, note=str(note),  # type: ignore[arg-type]
                                       by_whom=by_whom)
        else:
            result = await asyncio.to_thread(close_reminder, path, user_id, int(reminder_id),  # type: ignore[arg-type]
                                             "done" if wanted == "done" else "dropped", by_whom=by_whom)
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
    in_instructions = "Look up the person's reminders with reminder_find whenever your answer depends on what they have planned."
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
    """The person's reminders, each with its history in words (``history``: ``{at, text}``) and each time it came round
    with what became of it (``times``: ``{at, all_day, state}``), the oldest first."""

    reminders: list[dict[str, Any]] = field(default_factory=list)


def _with_history(path: Path, reminder: Any) -> dict[str, Any]:
    from ..domain import reminders as store

    records = store.records(path, reminder.id)
    return {**reminder.model_dump(),
            "history": [{"at": r.created_at, "text": store.history_words(r)} for r in records],
            "times": [t.model_dump() for t in store.times(path, reminder, records)]}


class ReminderListTool(Tool):
    """The reminders page's list: every reminder of the person, open and closed, with its history; Hiro's own ideas only
    when asked for. Not one of Hiro's tools (Hiro finds with ``reminder_find``)."""

    name = "reminder_list"
    right = _SEE
    description = "List the person's reminders, open and closed, each with its words, fields, history and times"
    params = {
        "with_hiros": ToolParam(bool, "Hiro's own ideas too, which the person never asked for", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, with_hiros: bool = False, workspace: str | None = None, *, workspace_path: Path | None = None,
                acting: Acting | None = None) -> ReminderListResult:
        from ..domain import reminders as store

        path = _resolve(workspace, workspace_path)
        user_id, _person, _by = _who(acting, path)
        mine = [r for r in store.of_user(path, user_id) if with_hiros or r.asked_by == "person"]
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


class ReminderMarkTool(Tool):
    """The reminders page's ticks: what became of some of one reminder's times, with no AI."""

    name = "reminder_mark"
    right = _CHANGE
    description = "Say what became of one or more of a reminder's times: done, missed, or unmarked to take it back"
    params = {
        "reminder_id": ToolParam(int, "The reminder's id"),
        "times": ToolParam(list, "The times, each as reminder_list gives it (its at)"),
        "answer": ToolParam(str, "done, missed or unmarked"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, reminder_id: int, times: list[str], answer: str, workspace: str | None = None, *,
                workspace_path: Path | None = None, acting: Acting | None = None) -> ReminderNoteResult:
        from hiro_commons.timestamps import parse_iso8601_utc

        from ..domain import reminders as store
        from ..domain.reminders import ReminderError
        from ..services.reminders.service import owned

        path = _resolve(workspace, workspace_path)
        user_id, _person, _by = _who(acting, path)
        if answer not in ("done", "missed", "unmarked"):
            return ReminderNoteResult("not_kept", f"The answer is done, missed or unmarked, not {answer!r}.")
        try:
            moments = [parse_iso8601_utc(t) for t in times]
        except ValueError:
            return ReminderNoteResult("not_kept", "Not saved: one of the times can't be read.")
        try:
            owned(path, user_id, int(reminder_id))
            saved = store.mark(path, int(reminder_id), moments, answer, by_whom="page")  # type: ignore[arg-type]
        except ReminderError as exc:
            return ReminderNoteResult("not_kept", str(exc))
        return ReminderNoteResult("changed", f"Saved: {store.short_line(saved)}.", _with_history(path, saved))
