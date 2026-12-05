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

- **A reminder brought up** (:meth:`ReminderKeeper.bring_up`, phase 6): at its time, and at each early alert, code
  sends a due reminder to the event hub, with no AI; at a check-in the agent planned, a reminder check-in. Each passes
  the permission gate and goes to delivery; the keeper records what became of it at that moment (sent, held at the
  gate, not sent, a failed try), and its wake-ups move to the next moment. A send that fails is tried again after a
  wait that grows, :data:`MOST_TRIES` times, then recorded failed. Its story is ``core.reminder_due``, an event, titled
  with the reminder, the person and what became of it. A check-in the gate held is settled later, at its review: the
  hub tells :meth:`ReminderKeeper.settled`.

No AI call is made here: the agent's is the only one, and only for reminders whose look has arrived. Wording what is
brought up is delivery's, after the gate.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ...domain import reminders as store
from ...domain import wake_ups
from ...domain.reminders import KEEPER, Moment, Reminder, house_to_utc, stamp, when_words
from ...runtime import stories
from ...runtime.delivery import ABOUT, INSTRUCTION, TEXT, USER, WHY
from ...runtime.event_hub import (
    DROPPED,
    DUE_REMINDER,
    FAILED,
    HELD,
    REMINDER_CHECK_IN,
    SENT,
    Event,
    EventHub,
    EventKind,
)
from ...runtime.scheduler import retry_wait
from . import agent
from .agent import LookItem, ReminderAgentError

log = Logger.get("REMINDERS.KEEPER")

# How each outcome reads in the story's title: "3 reminders read: 1 rewritten, 1 check-in planned, 1 nothing yet"
_TITLE_WORDS = {"nothing_yet": "nothing yet", "check_in": "check-in planned", "changed": "rewritten", "over": "closed",
                "skipped": "changed meanwhile", "left_out": "looked again later"}


# A send that fails is tried this many times in all, then the moment is recorded failed
MOST_TRIES = 5
# What an event for a reminder carries beside delivery's: which reminder, and which of its moments (UTC, to the second)
REMINDER_ID = "reminder_id"
MOMENT = "moment"
# How each outcome reads in a story's title and a record
_BECAME = {SENT: "sent", HELD: "held", DROPPED: "not sent", FAILED: "not sent, the message failed"}
_RECORDED = {SENT: "sent", HELD: "held", DROPPED: "not_sent", FAILED: "failed"}


def before_words(minutes: int) -> str:
    """An early alert's lead in words: "1 day", "2 hours", "30 minutes", "1 hour 30 minutes"."""
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((days, "day"), (hours, "hour"), (mins, "minute"))
             if n]
    return " ".join(parts)


def person_of(workspace_path: Path, user_id: int) -> str:
    """The person a chat user is ("" for the seeded user before its owner talks: the owner)."""
    from ...domain.data_store import person_of_chat_user

    return person_of_chat_user(workspace_path, user_id)


def wording_on(workspace_path: Path) -> bool:
    """Whether what is brought up is worded by the character (``prefs.reminders.wording``)."""
    from ...runtime.preferences_runtime import preferences_runtime_for

    return preferences_runtime_for(workspace_path).current.reminders.wording


def due_event(r: Reminder, moment: Moment, now: datetime, *, person: str, wording: bool) -> Event:
    """The due reminder (or early alert) one of a reminder's moments sends: the person chose its time, so it passes
    the gate when they asked for the reminder. The character is told when it was due and the time now, and judges
    whether a delay is worth saying; it loses its value at the reminder's time (an alert) or some hours after."""
    when = when_words(r)
    why = "Early alert" if moment.alert_min else "Due reminder"
    if moment.alert_min:
        lead = before_words(moment.alert_min)
        plain = f"Reminder: {r.title}, in {lead} ({when})"
        instruction = (f"Remind them of this reminder of theirs, which is in {lead}: {r.title} ({when}). "
                       f"What it is about, in full: {r.prompt}")
        loses_value_at = moment.at + timedelta(minutes=moment.alert_min)
    else:
        plain = f"Reminder: {r.title} ({when})"
        instruction = f"Remind them now of this reminder of theirs: {r.title} ({when}). What it is about, in full: " \
                      f"{r.prompt}"
        loses_value_at = moment.at + store.DUE_KEEPS_VALUE
    # No fixed rule for "late": whether the time between matters depends on the reminder, so the character judges it
    instruction += (f"\nThis was due to be sent {human_datetime(moment.at, now)}; it is now {human_datetime(now, now)}. "
                    "If the time between matters for this reminder, say so in your own way.")
    carries = {USER: r.user_id, REMINDER_ID: r.id, MOMENT: stamp(moment.at), TEXT: plain, INSTRUCTION: instruction,
               ABOUT: r.title, WHY: why}
    return DUE_REMINDER.event(for_person=person, sending_id=f"reminder:{r.id}:{stamp(moment.at)}", carries=carries,
                              pressing=r.importance, loses_value_at=loses_value_at, wording=wording and r.follow_up,
                              explicit=r.asked_by == "person")


def check_in_event(r: Reminder, at: datetime, *, person: str, wording: bool) -> Event:
    """The check-in the reminder agent planned: Hiro chose its moment, so it is held to the limits (unless the
    reminder's importance is strong and the person asked for it). It loses its value a day after its moment."""
    note = r.check_in_note or f"How is it going with {r.title}?"
    instruction = (f"Check in with them about a reminder of theirs. What to ask or say: {note}\n"
                   f"The reminder: {r.title} ({when_words(r)}). In full: {r.prompt}")
    carries = {USER: r.user_id, REMINDER_ID: r.id, MOMENT: stamp(at), TEXT: note, INSTRUCTION: instruction,
               ABOUT: r.title, WHY: "Reminder check-in"}
    return REMINDER_CHECK_IN.event(for_person=person, sending_id=f"check_in:{r.id}:{stamp(at)}", carries=carries,
                                   pressing=r.importance, loses_value_at=at + store.CHECK_IN_KEEPS_VALUE,
                                   wording=wording, explicit=r.asked_by == "person")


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

    def __init__(self, workspace_path: Path, hub: EventHub | None = None) -> None:
        self._workspace_path = workspace_path
        self._hub = hub
        if hub is not None:
            for kind in (DUE_REMINDER, REMINDER_CHECK_IN):
                hub.on_settled(kind.name, self.settled)

    async def prepare(self) -> None:
        """Every person's next-look wake-up, and every reminder's sending wake-ups, set again from the reminders,
        before the scheduler runs."""
        try:
            planned = await asyncio.to_thread(store.plan_all_looks, self._workspace_path)
            sendings = await asyncio.to_thread(store.plan_all_sendings, self._workspace_path)
        except Exception:  # the server starts all the same: each change to a reminder sets its wake-ups again
            log.error("❌ Reminders: the wake-ups couldn't be planned at start", exc_info=True)
            return
        log.info(f"Reminders: next looks planned for {planned} person(s), {sendings} moment(s) to bring up",
                 people=planned, sendings=sendings)

    async def wake(self, purpose: str) -> None:
        """The scheduler's call: ``purpose`` is what the wake-up is for."""
        user_id = store.user_of_look(purpose)
        if user_id is not None:
            await self.look(user_id)
            return
        sending = store.sending_of(purpose)
        if sending is None:
            log.warning("⚠️ Reminders: a wake-up the keeper doesn't know — dropped", purpose=purpose)
            return
        what, reminder_id = sending
        await (self.bring_up(reminder_id) if what == "due" else self.check_in(reminder_id))

    # -- bringing a reminder up -------------------------------------------------------------------------------------

    async def bring_up(self, reminder_id: int, now: datetime | None = None) -> None:
        """A reminder's moment has come (its time, or an early alert): its due reminder goes to the hub."""
        path = self._workspace_path
        now = now or utc_now()
        found = await asyncio.to_thread(store.due_now, path, reminder_id, now)
        if found is None:  # changed, closed or sent meanwhile: its wake-ups follow what it is now
            await asyncio.to_thread(store.plan_sendings, path, reminder_id)
            return
        r, moment = found
        person = await asyncio.to_thread(person_of, path, r.user_id)
        event = due_event(r, moment, now, person=person, wording=await asyncio.to_thread(wording_on, path))
        await self._send(r, event, moment.at, store.due_purpose(r.id), DUE_REMINDER)

    async def check_in(self, reminder_id: int, now: datetime | None = None) -> None:
        """A check-in the reminder agent planned has come: it goes to the hub, where the limits hold it."""
        path = self._workspace_path
        now = now or utc_now()
        found = await asyncio.to_thread(store.check_in_now, path, reminder_id, now)
        if found is None:
            await asyncio.to_thread(store.plan_sendings, path, reminder_id)
            return
        r, at = found
        person = await asyncio.to_thread(person_of, path, r.user_id)
        event = check_in_event(r, at, person=person, wording=await asyncio.to_thread(wording_on, path))
        await self._send(r, event, at, store.check_in_purpose(r.id), REMINDER_CHECK_IN)

    async def _send(self, r: Reminder, event: Event, moment: datetime, purpose: str, kind: EventKind) -> None:
        """Hand one event to the hub in its own named story, and record what became of it."""
        path = self._workspace_path
        if self._hub is None:
            log.warning("⚠️ Reminders: nothing can be brought up — the hub isn't running", reminder_id=r.id)
            return
        name = await asyncio.to_thread(person_name, path, r.user_id)
        why = str(event.carries[WHY])
        with stories.started(stories.REMINDER_DUE, "reminders.due", area="REMINDERS",
                             title=f"{why}: {r.title} for {name}", reminder_id=r.id, event_kind=kind.name):
            outcome = await self._hub.receive(event)
            if outcome.what != FAILED:
                await asyncio.to_thread(store.record_sending, path, r.id, _RECORDED.get(outcome.what, "sent"),
                                        moment, outcome.words if outcome.what != SENT else "")
                story.retitle(f"{why}: {r.title} for {name}: {_BECAME.get(outcome.what, outcome.what)}"
                              + (f", {outcome.words}" if outcome.what in (HELD, DROPPED) else ""))
                return
            tries = await asyncio.to_thread(store.record_sending, path, r.id, store.TRIED, moment,
                                            "the message didn't reach any place")
            if tries >= MOST_TRIES:
                await asyncio.to_thread(store.record_sending, path, r.id, "failed", moment,
                                        f"tried {tries} times")
                log.warning(f"⚠️ Reminders: \"{r.title}\" not sent after {tries} tries — recorded failed",
                            reminder_id=r.id, tries=tries, sending_id=event.sending_id)
                story.retitle(f"{why}: {r.title} for {name}: failed after {tries} tries")
                return
            again = utc_now() + retry_wait(tries)
            await asyncio.to_thread(wake_ups.set_wake_up, path, KEEPER, purpose, again)
            log.warning(f"⚠️ Reminders: \"{r.title}\" not sent — tried again {human_datetime(again)}",
                        reminder_id=r.id, tries=tries, sending_id=event.sending_id)
            story.retitle(f"{why}: {r.title} for {name}: not sent, tried again {human_datetime(again)}")

    async def settled(self, event: Event, what: str, words: str) -> None:
        """The hub's call for an event the gate held, once a review settled it: sent, failed or dropped."""
        reminder_id = int(event.carries[REMINDER_ID])
        moment = parse_iso8601_utc(str(event.carries[MOMENT]))
        await asyncio.to_thread(store.record_sending, self._workspace_path, reminder_id,
                                _RECORDED.get(what, "sent"), moment, words if what != SENT else "")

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
