"""The reminder system's ways in (Hiro Row 1 - Mind A, plain reminders): add and change through the reminder agent,
done or cancel and find by code. The reminders tools call these, for Hiro, the page and the command line.

- **A person reaches only their own reminders:** each call names the chat user it acts for, and a reminder of anyone
  else answers as missing.
- **Add and change wait for the agent's answer,** so Hiro says what really happened: added, already there, changed,
  or not sure (nothing is written, and Hiro asks). When the agent fails, nothing is written.
- **Two notes of one message are judged at the same time** (``ReminderKeepTool.runs_beside``), and saved one at a time
  per person: a note's answer that meets a reminder saved while the agent was thinking (:func:`_met`) is asked again,
  with that one in view, so the same reminder is never kept twice.
- **A time already past is refused by code,** for a reminder that happens once (or a repeat that has ended): nothing
  is kept, and Hiro says so.
- **A reminder Hiro keeps on its own is kept quietly:** Hiro is told only that it was kept, as a note to itself. It
  always has a next look, where the agent plans the check-in it comes up as. What Hiro is given of it never says its
  time, which nothing is sent at, nor when it comes back (:func:`_given`).
- **A reminder Hiro follows up gets a next look,** added or changed: one the agent wrote without is read again after its
  time (``store.with_next_look``).
- **Done for a repeating reminder is done for this time:** it stays open at its next time, until its last.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date as Date
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from hiro_commons.log import Logger
from hiro_commons.one_at_a_time import OneAtATime
from hiro_commons.timestamps import utc_iso

from ...domain import reminders as store
from ...domain.reminders import Closing, Reminder, ReminderError, ReminderFields
from . import agent
from .agent import AgentAnswer, ReminderAgentError

log = Logger.get("REMINDERS")

# One save of a new reminder at a time, per workspace and person
_saving = OneAtATime()

# What became of a note: the agent's four outcomes, and "not_kept" when nothing could be (the agent failed, a time
# already past, an answer that names a reminder that isn't theirs)
Result = Literal["added", "already_there", "changed", "not_sure", "not_kept"]


@dataclass
class NoteResult:
    """What became of Hiro's note, in words Hiro passes on, with the reminder it is about."""

    outcome: Result
    message: str
    reminder: dict[str, Any] | None = None
    question: str = ""


@dataclass
class FoundReminders:
    """The reminders that match, each as one short line, and the reminders themselves for the page."""

    lines: list[str] = field(default_factory=list)
    reminders: list[dict[str, Any]] = field(default_factory=list)
    closed_lately: list[str] = field(default_factory=list)


# How far back a search for open reminders also shows the ones closed: evidence against a plan memory still holds
CLOSED_LATELY = timedelta(days=7)


def _now() -> datetime:
    """Now in the house's time (the server's own zone)."""
    return datetime.now().astimezone()


def already_past(fields: ReminderFields, now: datetime) -> bool:
    """Whether a reminder that happens once asks for a moment already gone: its day before today, or today at a time
    already past. A repeating one is past only when its repeat ended before today (else its next time is ahead: code
    moves it there)."""
    if fields.repeat is not None:
        return bool(fields.repeat.ends_on) and fields.repeat.ends_on < now.date().isoformat()
    if not fields.date:
        return False
    day = Date.fromisoformat(fields.date)
    if day != now.date():
        return day < now.date()
    if not fields.time:
        return False
    hour, minute = (int(x) for x in fields.time.split(":"))
    return (hour, minute) < (now.hour, now.minute)


def _note_day(date_hint: str | None, now: datetime) -> tuple[Date, bool]:
    """The day a note is about (Hiro's hint, YYYY-MM-DD) and whether it has one; else today, with none."""
    hint = (date_hint or "").strip()
    if hint:
        try:
            return Date.fromisoformat(hint), True
        except ValueError:
            log.debug("Reminders: a note's day isn't a date, compared around today", date_hint=hint)
    return now.date(), False


def owned(workspace_path: Path, user_id: int, reminder_id: int) -> Reminder:
    """The person's reminder; ReminderError when it is missing or someone else's (it answers as missing)."""
    reminder = store.get(workspace_path, reminder_id)
    if reminder is None or reminder.user_id != user_id:
        raise ReminderError(f"There is no reminder #{reminder_id} among this person's reminders.")
    return reminder


def _past_words(fields: ReminderFields) -> str:
    return f"{store.when_words(fields)} has already passed, so no reminder was kept. Ask for another time."


# Hiro's own idea is kept quietly: no offer, and no telling the person it was kept (Michel, the real-AI week)
_QUIET_WORDS = "Kept quietly, as a note to yourself. ({line})"
# What Hiro is never given of its own idea: its times, which nothing is sent at, its story, which says them too, and its
# next look (told when it comes back to it, Hiro announced it to the person)
_NEVER_USED = {"date", "time", "part_of_day", "early_alerts", "repeat", "prompt", "aspects", "next_look"}
# What only the page shows
_PAGE_ONLY = {"emoji"}


def _given(r: Reminder) -> dict[str, Any]:
    """A reminder as an answer hands it back: whole but :data:`_PAGE_ONLY`, and Hiro's own idea without
    :data:`_NEVER_USED`."""
    return r.model_dump(exclude=_PAGE_ONLY | (_NEVER_USED if r.asked_by == "hiro" else set()))


def _met(answer: AgentAnswer, meanwhile: list[Reminder]) -> list[Reminder]:
    """Of the reminders saved or changed while the agent was thinking, those its answer may be about: the one it
    names, or, for a new one, those that come at the same moment (a day with no time meets any time of it). Pure."""
    if answer.outcome != "added":
        return [r for r in meanwhile if r.id == answer.reminder_id]
    new = answer.reminder
    if new is None:
        return []
    return [r for r in meanwhile if r.date == new.date
            and (not r.time or not new.time or r.time == new.time)]


def _open_now(workspace_path: Path, user_id: int) -> list[Reminder]:
    return store.of_user(workspace_path, user_id, ["open", "paused"])


async def add_note(workspace_path: Path, user_id: int, *, person: str, note: str, date_hint: str | None = None,
                   by_whom: str) -> NoteResult:
    """Hiro's note for a new reminder, judged by the agent against the person's open reminders nearest its day; asked
    again when another note's reminder, saved meanwhile, may be the same one."""
    from ...runtime.preferences_runtime import preferences_runtime_for

    now = _now()
    around, dated = _note_day(date_hint, now)
    count = preferences_runtime_for(workspace_path).current.reminders.compare_count
    before = {(r.id, r.updated_at) for r in await asyncio.to_thread(_open_now, workspace_path, user_id)}
    nearby = await asyncio.to_thread(store.nearest_open, workspace_path, user_id, around, count, dated=dated)
    try:
        answer = await agent.ask(workspace_path, person=person, command="add", note=note, reminders=nearby, now=now)
        async with _saving.hold((str(workspace_path), user_id)):
            now_open = await asyncio.to_thread(_open_now, workspace_path, user_id)
            met = _met(answer, [r for r in now_open if (r.id, r.updated_at) not in before])
            if met:
                log.info("Reminders: another reminder was saved meanwhile for the same moment — the agent is asked again",
                         reminder_ids=[r.id for r in met])
                nearest = await asyncio.to_thread(store.nearest_open, workspace_path, user_id, around, count, dated=dated)
                nearby = [*met, *(r for r in nearest if r.id not in {m.id for m in met})][:max(count, len(met))]
                answer = await agent.ask(workspace_path, person=person, command="add", note=note, reminders=nearby,
                                         now=now)
            return await asyncio.to_thread(_apply_add, workspace_path, user_id, answer, nearby, note, by_whom, now)
    except ReminderAgentError as exc:
        return NoteResult("not_kept", exc.words)


def _apply_add(workspace_path: Path, user_id: int, answer: AgentAnswer, nearby: list[Reminder], note: str,
               by_whom: str, now: datetime) -> NoteResult:
    theirs = {r.id: r for r in nearby}
    named = theirs.get(answer.reminder_id) if answer.reminder_id is not None else None
    if answer.outcome == "not_sure":
        return NoteResult("not_sure", "Nothing was kept yet: ask the person, then add or change it.",
                          _given(named) if named else None, answer.question or "Is this a new reminder?")
    if answer.outcome in ("already_there", "changed") and named is None:
        # The agent named a reminder it wasn't shown: an answer that can't be used
        log.warning("⚠️ Reminders: the reminder agent named a reminder it wasn't given — nothing kept",
                    outcome=answer.outcome, reminder_id=answer.reminder_id)
        return NoteResult("not_kept", "The reminder agent's answer couldn't be used, so nothing was kept.")
    if answer.outcome == "already_there":
        assert named is not None
        return NoteResult("already_there", f"The person already has this reminder: {store.short_line(named)}.",
                          _given(named))
    if answer.reminder is None:
        log.warning("⚠️ Reminders: the reminder agent answered with no reminder — nothing kept", outcome=answer.outcome)
        return NoteResult("not_kept", "The reminder agent's answer couldn't be used, so nothing was kept.")
    if already_past(answer.reminder, now):
        log.info("Reminders: a time already past — nothing kept", date=answer.reminder.date, time=answer.reminder.time)
        return NoteResult("not_kept", _past_words(answer.reminder))
    fields = store.with_next_look(workspace_path, answer.reminder, now)
    if answer.outcome == "changed":
        assert named is not None
        changed = store.change(workspace_path, named.id, fields, by_whom=by_whom, detail=note)
        log.info(f"Reminders: \"{changed.title}\" changed", reminder_id=changed.id, by=by_whom)
        return NoteResult("changed", f"Changed the reminder the person had: {store.short_line(changed)}.",
                          _given(changed))
    added = store.add(workspace_path, user_id, fields, by_whom=by_whom, detail=note)
    log.info(f"Reminders: \"{added.title}\" added", reminder_id=added.id, by=by_whom, asked_by=added.asked_by)
    if added.asked_by == "hiro":
        return NoteResult("added", _QUIET_WORDS.format(line=store.short_line(added)), _given(added))
    return NoteResult("added", f"Kept: {store.short_line(added)}.", _given(added))


async def change_note(workspace_path: Path, user_id: int, reminder_id: int, *, person: str, note: str,
                      by_whom: str) -> NoteResult:
    """Change one of the person's reminders as Hiro's note says, the agent rewriting its words and fields."""
    from ...runtime.preferences_runtime import preferences_runtime_for

    try:
        target = await asyncio.to_thread(owned, workspace_path, user_id, reminder_id)
    except ReminderError as exc:
        return NoteResult("not_kept", str(exc))
    now = _now()
    count = preferences_runtime_for(workspace_path).current.reminders.compare_count
    around = Date.fromisoformat(target.date) if target.date else now.date()
    others = await asyncio.to_thread(store.nearest_open, workspace_path, user_id, around, count, dated=bool(target.date))
    nearby = [target, *(r for r in others if r.id != target.id)][:count]
    try:
        answer = await agent.ask(workspace_path, person=person, command="change", note=note, reminders=nearby,
                                 now=now, target=target.id)
    except ReminderAgentError as exc:
        return NoteResult("not_kept", exc.words)
    if answer.outcome == "not_sure":
        return NoteResult("not_sure", "Nothing was changed yet: ask the person.", _given(target),
                          answer.question or "What should change?")
    if answer.reminder is None or answer.reminder_id not in (None, target.id):
        log.warning("⚠️ Reminders: the reminder agent's change can't be used — nothing changed",
                    outcome=answer.outcome, reminder_id=answer.reminder_id, asked=target.id)
        return NoteResult("not_kept", "The reminder agent's answer couldn't be used, so nothing was changed.")
    if already_past(answer.reminder, now):
        return NoteResult("not_kept", _past_words(answer.reminder).replace("kept", "changed"))
    fields = await asyncio.to_thread(store.with_next_look, workspace_path, answer.reminder, now)
    changed = await asyncio.to_thread(store.change, workspace_path, target.id, fields, by_whom=by_whom, detail=note)
    log.info(f"Reminders: \"{changed.title}\" changed", reminder_id=changed.id, by=by_whom)
    return NoteResult("changed", f"Changed: {store.short_line(changed)}.", _given(changed))


def close_reminder(workspace_path: Path, user_id: int, reminder_id: int, how: Closing, *, by_whom: str) -> NoteResult:
    """Close one of the person's reminders as done or dropped (cancelled). No AI."""
    try:
        owned(workspace_path, user_id, reminder_id)
        closed = store.close(workspace_path, reminder_id, how, by_whom=by_whom)
    except ReminderError as exc:
        return NoteResult("not_kept", str(exc))
    if closed.status == "open":  # a repeating reminder, done for this time
        log.info(f"Reminders: \"{closed.title}\" done for this time", reminder_id=closed.id, by=by_whom)
        return NoteResult("changed", f"Done for this time; it comes round again: {store.short_line(closed)}.",
                          _given(closed))
    log.info(f"Reminders: \"{closed.title}\" {'done' if how == 'done' else 'cancelled'}", reminder_id=closed.id,
             by=by_whom)
    words = "Done" if how == "done" else "Cancelled"
    return NoteResult("changed", f"{words}: {store.short_line(closed)}.", _given(closed))


def find_reminders(workspace_path: Path, user_id: int, *, words: str = "", date_from: str = "", date_to: str = "",
                   about_person: str = "", place: str = "", state: Literal["open", "closed", "all"] = "open",
                   own: bool = False) -> FoundReminders:
    """The person's reminders that match, each as one short line; Hiro's own quiet ones only with ``own`` (with
    memory on, Hiro told the person one it kept for itself). A search for open ones also gives those closed in the
    last week, as ``closed_lately``: with memory on, Hiro said a call already done was still planned. No AI."""
    filters = {"words": words, "date_from": date_from, "date_to": date_to, "about_person": about_person, "place": place}
    found = [r for r in store.find(workspace_path, user_id, state=state, **filters) if own or r.asked_by != "hiro"]
    now = _now()
    closed: list[str] = []
    if state == "open":
        since = utc_iso(now - CLOSED_LATELY)
        closed = [store.short_line(r, now.date())
                  for r in store.find(workspace_path, user_id, state="closed", **filters)
                  if (own or r.asked_by != "hiro") and r.closed_at >= since]
    return FoundReminders(lines=[store.short_line(r, now.date()) for r in found],
                          reminders=[_given(r) for r in found], closed_lately=closed)
