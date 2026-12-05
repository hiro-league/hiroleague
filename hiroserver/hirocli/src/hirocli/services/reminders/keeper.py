"""The reminder keeper (Hiro Row 1 - Mind A): the reminder system's plain code, the part the scheduler wakes.

- **Its wake-ups follow the fields:** each person has one next-look wake-up, at the earliest next look of their open
  reminders Hiro follows up. It is written with the reminder, in the same transaction, by every change to a person's
  reminders (``domain/reminders.py``), and set again for everyone when the keeper starts.
- **A next look** (:meth:`ReminderKeeper.look`): when a person's wake-up arrives, the keeper takes their reminders
  whose look has arrived, and no others; the reminder agent reads them in one AI call; the keeper keeps what it
  decided for each (nothing yet, a check-in planned, the reminder rewritten, or closed), each as one write that checks
  again, so an edit the person made meanwhile wins. Its story is ``core.reminder_look``, a round, titled with how many
  it read and what it set.
- **When the agent fails,** nothing is lost: each reminder's look is set again for the next look moment.

No AI call is made here: the agent's is the only one, and only for reminders whose look has arrived. Sending a due
reminder or a check-in is the next phase's (the event hub, the gate, delivery).
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ...domain import reminders as store
from ...domain.reminders import Reminder, house_to_utc
from ...runtime import stories
from . import agent
from .agent import LookItem, ReminderAgentError

log = Logger.get("REMINDERS.KEEPER")

# How each outcome reads in the story's title: "3 reminders read: 1 rewritten, 1 check-in planned, 1 nothing yet"
_TITLE_WORDS = {"nothing_yet": "nothing yet", "check_in": "check-in planned", "changed": "rewritten", "over": "closed",
                "skipped": "changed meanwhile", "left_out": "looked again later"}


def person_name(workspace_path: Path, user_id: int) -> str:
    """A chat user's name as the agent is told it: their person's, else "the owner" (the seeded user)."""
    from ...domain.data_store import person_of_chat_user
    from ...domain.people import get_person

    person_id = person_of_chat_user(workspace_path, user_id)
    person = get_person(workspace_path, person_id) if person_id else None
    return person.name if person is not None else "the owner"


def _ahead(value: str, now: datetime, *, fallback: datetime | None) -> str:
    """A moment the agent wrote (the house's time, or UTC ISO), as UTC ISO; ``fallback`` when it is empty, can't be
    read, or isn't after now ("" when the fallback is None)."""
    if value:
        try:
            moment = parse_iso8601_utc(house_to_utc(value))
        except ValueError:
            log.warning("⚠️ Reminders: the reminder agent wrote a moment that isn't one — set by code", value=value)
        else:
            if moment > now:
                return utc_iso(moment)
    return utc_iso(fallback) if fallback is not None else ""


class ReminderKeeper:
    """The reminder system's part of the scheduler, for one workspace."""

    def __init__(self, workspace_path: Path) -> None:
        self._workspace_path = workspace_path

    async def prepare(self) -> None:
        """Every person's next-look wake-up set again from their reminders, before the scheduler runs."""
        try:
            planned = await asyncio.to_thread(store.plan_all_looks, self._workspace_path)
        except Exception:  # the server starts all the same: each change to a reminder sets its person's look again
            log.error("❌ Reminders: the next looks couldn't be planned at start", exc_info=True)
            return
        log.info(f"Reminders: next looks planned for {planned} person(s)", people=planned)

    async def wake(self, purpose: str) -> None:
        """The scheduler's call: ``purpose`` is what the wake-up is for."""
        user_id = store.user_of_look(purpose)
        if user_id is None:
            log.warning("⚠️ Reminders: a wake-up the keeper doesn't know — dropped", purpose=purpose)
            return
        await self.look(user_id)

    async def look(self, user_id: int, now: datetime | None = None) -> None:
        """A person's next look: the reminder agent reads their reminders whose look has arrived, and the keeper keeps
        what it decided. The person's wake-up is set again at the end, whatever happened."""
        path = self._workspace_path
        now = now or utc_now()
        try:
            due = await asyncio.to_thread(store.due_for_look, path, user_id, now)
            if due:
                await self._read_again(user_id, due, now)
        finally:
            await asyncio.to_thread(store.plan_look, path, user_id)

    async def _read_again(self, user_id: int, due: list[Reminder], now: datetime) -> None:
        path = self._workspace_path
        person = await asyncio.to_thread(person_name, path, user_id)
        with stories.started(stories.REMINDER_LOOK, "reminders.look", area="REMINDERS",
                             title=f"Reading {len(due)} reminder(s) for {person}", reminders=len(due)):
            read = [(r, await asyncio.to_thread(store.records, path, r.id)) for r in due]
            try:
                answer = await agent.look(path, person=person, reminders=read, now=now.astimezone())
            except ReminderAgentError:
                # Logged by the agent; each look moves to the next moment, so nothing is lost
                until = store.next_moment(now)
                await asyncio.to_thread(store.put_off_looks, path, due, until)
                story.retitle(f"{len(due)} reminder(s) not read for {person}: the reminder agent failed, read again "
                              f"{human_datetime(until)}")
                return
            counts = await asyncio.to_thread(self._keep, due, answer.reminders, now)
            said = ", ".join(f"{n} {_TITLE_WORDS[what]}" for what, n in counts.items())
            story.retitle(f"{len(due)} reminder(s) read for {person}: {said}")
            log.info(f"Reminders: {len(due)} reminder(s) read again for {person}: {said}", user_id=user_id,
                     **{f"outcome_{k}": v for k, v in counts.items()})

    def _keep(self, due: list[Reminder], items: list[LookItem], now: datetime) -> Counter[str]:
        """Keep what the agent decided for each reminder it was given (blocking: run off the loop). A reminder it
        left out is read again at the next moment; an item about a reminder it wasn't given is ignored."""
        path = self._workspace_path
        given = {r.id: r for r in due}
        by_id: dict[int, LookItem] = {}
        for item in items:
            if item.reminder_id in given:
                by_id[item.reminder_id] = item
            else:
                log.warning("⚠️ Reminders: the reminder agent answered about a reminder it wasn't given — ignored",
                            reminder_id=item.reminder_id)
        counts: Counter[str] = Counter()
        left_out = [r for r in due if r.id not in by_id]
        if left_out:
            log.warning(f"⚠️ Reminders: the reminder agent left {len(left_out)} reminder(s) out — read again at the "
                        "next moment", reminder_ids=[r.id for r in left_out])
            store.put_off_looks(path, left_out, store.next_moment(now))
            counts["left_out"] = len(left_out)
        for reminder_id, item in by_id.items():
            kept = self._keep_one(given[reminder_id], item, now)
            counts[item.outcome if kept is not None else "skipped"] += 1
        return counts

    def _keep_one(self, seen: Reminder, item: LookItem, now: datetime) -> Reminder | None:
        path = self._workspace_path
        soon = store.next_moment(now)
        if item.outcome == "nothing_yet":
            kept = store.apply_look(path, seen, "nothing_yet", next_look=_ahead(item.next_look, now, fallback=soon))
        elif item.outcome == "check_in":
            kept = store.apply_look(
                path, seen, "check_in", next_look=_ahead(item.next_look, now, fallback=None),
                check_in_at=_ahead(item.check_in_at, now, fallback=now), check_in_note=item.check_in_note or item.why,
            )
        elif item.outcome == "changed" and item.reminder is not None:
            fields = item.reminder.model_copy(update={"next_look": _ahead(item.reminder.next_look, now, fallback=None)})
            kept = store.apply_look(path, seen, "changed", fields=fields, why=item.why)
        elif item.outcome == "changed":
            log.warning("⚠️ Reminders: the reminder agent rewrote a reminder with nothing in it — read again at the next "
                        "moment", reminder_id=seen.id)
            store.put_off_looks(path, [seen], soon)
            return None
        else:
            kept = store.apply_look(path, seen, "over", closing=item.closing or "done", why=item.why)
        if kept is None:
            log.info(f"Reminders: \"{seen.title}\" changed while the reminder agent read it — the person's change kept",
                     reminder_id=seen.id, outcome=item.outcome)
        else:
            log.info(f"Reminders: \"{seen.title}\" read again: {_TITLE_WORDS[item.outcome]}", reminder_id=seen.id,
                     outcome=item.outcome, next_look=kept.next_look, check_in_at=kept.check_in_at)
        return kept
