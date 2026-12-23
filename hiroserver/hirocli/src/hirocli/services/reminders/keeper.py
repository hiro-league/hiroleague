"""The reminder keeper (Hiro Row 1 - Mind A): the reminder system's plain code, the part the scheduler wakes.

- **Its wake-ups follow the fields:** each person has one next-look wake-up, at the earliest next look of their open
  reminders Hiro follows up. It is written with the reminder, in the same transaction, by every change to a person's
  reminders (``domain/reminders.py``), and set again for everyone when the keeper starts.
- **A next look** (:meth:`ReminderKeeper.look`): when a person's wake-up arrives, the keeper takes their reminders
  whose look has arrived, and no others; the reminder agent reads them in one AI call, with what the person and Hiro
  said since they reached the person (``said_since.py``), given once for them all; the keeper keeps what it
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
  hub tells :meth:`ReminderKeeper.settled`; when the review lets it pass, its words are made again for that moment
  (:meth:`ReminderKeeper.said_now`). Hiro's own idea closes once its check-in was sent, or never will be.
- **A look and a check-in never cross:** no look reads a reminder whose check-in is on its way (planned, held or tried
  again); it waits until the check-in is over (``domain/reminders.py``).
- **Several at one moment** (phase 7): a person's reminders due at the same moment go to the hub as one event and
  reach them as one message, each with its own sending id inside it and each recorded; the check-ins planned for one
  moment go together the same way. One person's bringing up runs one at a time, so the wake-ups of one moment, which
  the scheduler starts side by side, send one message.

No AI call is made here: the agent's is the only one, and only for reminders whose look has arrived. Wording what is
brought up is delivery's, after the gate.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story, words
from hiro_commons.timestamps import dated_datetime, human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ...domain import mind_records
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
from ...runtime.scheduler import JobRun, retry_wait
from ..ai_ask.gate import noting_calls
from . import agent
from .agent import LOOK_READS, LookItem, ReminderAgentError
from .said_since import said_since

log = Logger.get("REMINDERS.KEEPER")

# How each outcome reads in the story's title: "3 reminders read: 1 rewritten, 1 check-in planned, 1 nothing yet"
_TITLE_WORDS = {"nothing_yet": "nothing yet", "check_in": "check-in planned", "changed": "rewritten", "over": "closed",
                "skipped": "changed meanwhile", "left_out": "looked again later"}


# A send that fails is tried this many times in all, then the moment is recorded failed
MOST_TRIES = 5
# What an event for reminders carries beside delivery's: each reminder in it and its moment (UTC, to the second),
# ``[{"reminder_id": 12, "moment": "2026-12-08T13:00:00Z"}]``
ITEMS = "reminders"
_STRENGTH = {"weak": 0, "medium": 1, "strong": 2}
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


def _strongest(items: list[Reminder]) -> str:
    return max((r.importance for r in items), key=lambda i: _STRENGTH.get(i, 1))


def _due_line(r: Reminder, moment: Moment) -> tuple[str, str]:
    """One reminder's plain words, and what the character is told about it."""
    when = when_words(r)
    if moment.alert_min:
        lead = before_words(moment.alert_min)
        return (f"{r.title}, in {lead} ({when})",
                f"{r.title} ({when}), which is in {lead}. Its notes: {r.prompt}")
    return f"{r.title} ({when})", f"{r.title} ({when}). Its notes: {r.prompt}"


def _clock_words(moment: datetime, now: datetime) -> str:
    """A moment as the character is told it: "2:04 AM", with its day when it isn't today ("Sun, Dec 6, 2:04 AM").
    Never "Today, 2:04 AM": the character copied that into its message."""
    local, today = moment.astimezone(), now.astimezone().date()
    clock = f"{local.strftime('%I').lstrip('0')}:{local:%M %p}"
    return clock if local.date() == today else f"{local:%a, %b} {local.day}, {clock}"


def due_event(items: list[tuple[Reminder, Moment]], now: datetime, *, person: str, wording: bool) -> Event:
    """The due reminder (or early alert) of one or more of a person's reminders at one moment, as one event: the
    person chose its time, so it passes the gate when they asked for every reminder in it. The character is told when
    it was due and the time now, and judges whether a delay is worth saying. Each loses its value at the reminder's
    time (an alert) or when the reminder stops being worth saying (its ``stays_worth``); the event keeps its value
    while one of them does. Worded when every reminder in it is followed up (a plain one asks for its plain words)."""
    reminders = [r for r, _ in items]
    at = items[0][1].at
    lines = [_due_line(r, m) for r, m in items]
    alerts = [m.alert_min for _, m in items]
    if len(items) == 1:
        r, moment = items[0]
        why = "Early alert" if moment.alert_min else "Due reminder"
        plain = f"Reminder: {lines[0][0]}"
        instruction = f"Remind them now of this reminder of theirs: {lines[0][1]}"
    else:
        why = "Early alerts" if all(alerts) else "Due reminders" if not any(alerts) else "Reminders"
        plain = "Reminders: " + "; ".join(line for line, _ in lines)
        instruction = "Remind them now of these reminders of theirs, together in one message:\n" + \
            "\n".join(f"- {told}" for _, told in lines)
    # No fixed rule for "late": whether the time between matters depends on the reminder, so the character judges it
    instruction += (f"\nIt was due at {_clock_words(at, now)}; it is now {_clock_words(now, now)}. Say it is late "
                    "only if the time between matters for it.")
    loses_value_at = max(m.at + timedelta(minutes=m.alert_min) if m.alert_min else m.at + store.keeps_value(r)
                         for r, m in items)
    carries = {USER: reminders[0].user_id, ITEMS: [{"reminder_id": r.id, "moment": stamp(m.at)} for r, m in items],
               TEXT: plain, INSTRUCTION: instruction, ABOUT: ", ".join(r.title for r in reminders), WHY: why}
    return DUE_REMINDER.event(for_person=person, sending_id=store.sending_id("reminder", [r.id for r in reminders],
                                                                             stamp(at)),
                              carries=carries, pressing=_strongest(reminders), loses_value_at=loses_value_at,
                              wording=wording and all(r.follow_up for r in reminders),
                              explicit=all(r.asked_by == "person" for r in reminders))


def _check_in_told(items: list[Reminder], now: datetime, written: datetime | None) -> tuple[str, str]:
    """The plain words of a check-in, and what the character is told about it as it stands at ``now``: when what to ask
    was ``written``, and the time. A fix: a note written in the morning was said at 1 PM as "this morning"."""
    notes = [(r, r.check_in_note or f"How is it going with {r.title}?") for r in items]
    today = now.astimezone().date()
    if len(items) == 1:
        r, note = notes[0]
        told = (f"Check in with them about a reminder of theirs. What to ask or say: {note}\n"
                f"The reminder: {r.title} ({when_words(r, today)}). Its notes: {r.prompt}")
        plain = note
    else:
        told = "Check in with them about these, together in one message:\n" + "\n".join(
            f"- {note} (about: {r.title}, {when_words(r, today)}. Its notes: {r.prompt})" for r, note in notes)
        plain = " ".join(note for _, note in notes)
    if written is not None:
        told += (f"\nWhat to ask was written at {_clock_words(written, now)}; it is now {_clock_words(now, now)}: "
                 "say it as it stands now.")
    quiet = [r for r in items if r.asked_by != "person"]
    if quiet:
        told += ("\nThey did not ask to be reminded of "
                 + ", ".join(f'"{r.title}"' for r in quiet)
                 + ": you remembered it yourself. Never call it a reminder; just ask, as a friend would.")
    return plain, told


def check_in_event(items: list[Reminder], at: datetime, now: datetime, *, written: datetime | None, person: str,
                   wording: bool) -> Event:
    """The check-in (or check-ins, said together) the reminder agent planned for one moment: Hiro chose it, so it is
    held to the limits, unless every reminder in it was asked for and one is strong. A reminder Hiro kept on its own
    is never called a reminder: the person never asked for one. It loses its value a day after its moment."""
    plain, instruction = _check_in_told(items, now, written)
    carries = {USER: items[0].user_id, ITEMS: [{"reminder_id": r.id, "moment": stamp(at)} for r in items],
               TEXT: plain, INSTRUCTION: instruction, ABOUT: ", ".join(r.title for r in items),
               WHY: "Reminder check-in" if len(items) == 1 else "Reminder check-ins"}
    return REMINDER_CHECK_IN.event(for_person=person, sending_id=store.sending_id("check_in", [r.id for r in items],
                                                                                  stamp(at)),
                                   carries=carries, pressing=_strongest(items),
                                   loses_value_at=at + store.CHECK_IN_KEEPS_VALUE, wording=wording,
                                   explicit=all(r.asked_by == "person" for r in items))


def person_name(workspace_path: Path, user_id: int) -> str:
    """A chat user's name as the agent is told it: their person's, else "the owner" (the seeded user)."""
    from ...domain.data_store import person_of_chat_user
    from ...domain.people import get_person

    person_id = person_of_chat_user(workspace_path, user_id)
    person = get_person(workspace_path, person_id) if person_id else None
    return person.name if person is not None else "the owner"


def _ahead(value: str, now: datetime, *, fallback: datetime | None) -> str:
    """A moment the agent wrote (the house's time, or UTC ISO), as UTC ISO; ``fallback`` when it is empty, can't be
    read, or isn't after ``now`` ("" when the fallback is None)."""
    if value:
        try:
            moment = parse_iso8601_utc(house_to_utc(value))
        except ValueError:
            log.warning("⚠️ Reminders: the reminder agent wrote a moment that isn't one — set by code", value=value)
        else:
            if moment > now:
                return utc_iso(moment)
    return utc_iso(fallback) if fallback is not None else ""


def _round_item(r: Reminder, outcome: str, did: str) -> dict[str, Any]:
    """What came of one reminder in a look round, as the Events page shows it."""
    return {"reminder_id": r.id, "reminder": r.title, "read": list(LOOK_READS), "outcome": outcome, "did": did}


def _did(item: LookItem, kept: Reminder | None, now: datetime) -> str:
    """What a look did to one reminder, in words for the Events page."""
    if kept is None:
        if item.outcome == "changed" and item.reminder is None:
            return "Rewritten with nothing in it: read again at the next moment"
        return "Changed by the person while the agent read it: their change kept"
    if item.outcome == "nothing_yet":
        return f"Next look {_dated_iso(kept.next_look)}" if kept.next_look else "No next look"
    if item.outcome == "check_in":
        return f"A check-in {_dated_iso(kept.check_in_at)}: \"{kept.check_in_note}\""
    if item.outcome == "changed":
        return f"Rewritten: \"{kept.title}\"" + (f" ({item.why})" if item.why else "")
    return f"Closed as {kept.status}" + (f": {item.why}" if item.why else "")


def _dated_iso(value: str) -> str:
    try:
        return dated_datetime(parse_iso8601_utc(value))
    except ValueError:  # a moment the store kept that isn't one: shown as it is
        return value


class ReminderKeeper:
    """The reminder system's part of the scheduler, for one workspace."""

    def __init__(self, workspace_path: Path, hub: EventHub | None = None) -> None:
        self._workspace_path = workspace_path
        self._hub = hub
        # One person's bringing up runs one at a time (the scheduler starts the wake-ups of one moment side by side)
        self._turns: dict[int, asyncio.Lock] = {}
        if hub is not None:
            for kind in (DUE_REMINDER, REMINDER_CHECK_IN):
                hub.on_settled(kind.name, self.settled)
            hub.say_again(REMINDER_CHECK_IN.name, self.said_now)

    async def _off(self) -> bool:
        """Whether the owner switched reminders off: then nothing is sent and no next look runs."""
        from ...runtime.preferences_runtime import switched_off

        return await asyncio.to_thread(switched_off, self._workspace_path, "reminders")

    async def prepare(self) -> None:
        """Every person's next-look wake-up, and every reminder's sending wake-ups, set again from the reminders,
        before the scheduler runs. Nothing while reminders are switched off."""
        if await self._off():
            log.info("Reminders: switched off — no wake-ups planned")
            return
        try:
            planned = await asyncio.to_thread(store.plan_all_looks, self._workspace_path)
            sendings = await asyncio.to_thread(store.plan_all_sendings, self._workspace_path)
        except Exception:  # the server starts all the same: each change to a reminder sets its wake-ups again
            log.error("❌ Reminders: the wake-ups couldn't be planned at start", exc_info=True)
            return
        log.info(f"Reminders: next looks planned for {planned} person(s), {sendings} moment(s) to bring up",
                 people=planned, sendings=sendings)

    async def features_changed(self, _workspace_path: Path, _changes: dict[str, Any]) -> None:
        """The owner's feature switches changed (the preference reactor): reminders switched back on plan their
        wake-ups again from now; switched off, the wake-ups that come do nothing."""
        await self.prepare()

    async def run_job(self, run: JobRun) -> None:
        """The runner's call for one of the keeper's jobs (a look, a due reminder, a check-in), by its key."""
        await self.wake(run.purpose)

    async def wake(self, purpose: str) -> None:
        """The scheduler's call: ``purpose`` is what the wake-up is for. Nothing while reminders are switched off."""
        if await self._off():
            log.info("Reminders: switched off — a wake-up passed with nothing sent or read", purpose=purpose)
            return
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

    def _turn(self, user_id: int) -> asyncio.Lock:
        return self._turns.setdefault(user_id, asyncio.Lock())

    async def _put_off(self, purpose: str, now: datetime) -> bool:
        """Whether this wake-up was set again for later while it waited for its turn (a failed send of the message it
        was part of): then it has nothing to do now."""
        planned = await asyncio.to_thread(wake_ups.get, self._workspace_path, KEEPER, purpose)
        return planned is not None and planned.at > now

    async def bring_up(self, reminder_id: int, now: datetime | None = None) -> None:
        """A reminder's moment has come (its time, or an early alert): its due reminder goes to the hub, with every
        other reminder of the person due at that same moment, as one event."""
        path = self._workspace_path
        now = now or utc_now()
        started = time.perf_counter()
        owner = await asyncio.to_thread(store.owner_of, path, reminder_id)
        if owner is None:  # deleted meanwhile
            await asyncio.to_thread(store.plan_sendings, path, reminder_id)
            return
        async with self._turn(owner):
            found = await asyncio.to_thread(store.due_now, path, reminder_id, now)
            if found is None:  # changed, closed or sent meanwhile: its wake-ups follow what it is now
                await asyncio.to_thread(store.plan_sendings, path, reminder_id)
                return
            if await self._put_off(store.due_purpose(reminder_id), now):
                return
            r, moment = found
            together = await asyncio.to_thread(store.due_with, path, r.user_id, moment.at, now)
            items = [(r, moment), *((o, m) for o, m in together if o.id != r.id)]
            person = await asyncio.to_thread(person_of, path, r.user_id)
            event = due_event(items, now, person=person, wording=await asyncio.to_thread(wording_on, path))
            await self._send([(o, m.at) for o, m in items], event, store.due_purpose, DUE_REMINDER,
                             came=(now, started))

    async def check_in(self, reminder_id: int, now: datetime | None = None) -> None:
        """A check-in the reminder agent planned has come: it goes to the hub, with the person's other check-ins of
        that moment, where the limits hold it."""
        path = self._workspace_path
        now = now or utc_now()
        started = time.perf_counter()
        owner = await asyncio.to_thread(store.owner_of, path, reminder_id)
        if owner is None:
            await asyncio.to_thread(store.plan_sendings, path, reminder_id)
            return
        async with self._turn(owner):
            found = await asyncio.to_thread(store.check_in_now, path, reminder_id, now)
            if found is None:
                await asyncio.to_thread(store.plan_sendings, path, reminder_id)
                return
            if await self._put_off(store.check_in_purpose(reminder_id), now):
                return
            r, at = found
            together = await asyncio.to_thread(store.check_ins_with, path, r.user_id, at, now)
            items = [r, *(o for o in together if o.id != r.id)]
            person = await asyncio.to_thread(person_of, path, r.user_id)
            written = await asyncio.to_thread(store.check_in_written, path, [o.id for o in items], at)
            event = check_in_event(items, at, now, written=written, person=person,
                                   wording=await asyncio.to_thread(wording_on, path))
            await self._send([(o, at) for o in items], event, store.check_in_purpose, REMINDER_CHECK_IN,
                             came=(now, started))

    @staticmethod
    def _step(items: list[tuple[Reminder, datetime]], event: Event, kind: EventKind, now: datetime,
              started: float) -> dict[str, Any]:
        """The reminder system's step on the event's record, for the Events page: what it brought up, and as what."""
        titles = "; ".join(r.title for r, _ in items)
        return mind_records.step(
            mind_records.REMINDERS, now, int((time.perf_counter() - started) * 1000),
            [("Reminders" if len(items) > 1 else "Reminder", titles), ("Its moment", dated_datetime(items[0][1])),
             ("Hiro follows up", "On" if all(r.follow_up for r, _ in items) else "Off")],
            [("Event", f"{kind.shown}, {'to be worded' if event.wants_wording else 'in plain words'}")],
        )

    async def _send(self, items: list[tuple[Reminder, datetime]], event: Event, purpose: Callable[[int], str],
                    kind: EventKind, *, came: tuple[datetime, float] | None = None) -> None:
        """Hand one event to the hub in its own named story, and record for each reminder in it what became of it.
        ``came``: when the keeper started on it (the moment, and its clock), for the reminder system's step."""
        path = self._workspace_path
        first = items[0][0]
        if self._hub is None:
            log.warning("⚠️ Reminders: nothing can be brought up — the hub isn't running", reminder_id=first.id)
            return
        name = await asyncio.to_thread(person_name, path, first.user_id)
        why = str(event.carries[WHY])
        # A reminder's title is the family's words: in the story's title only while the owner keeps them (Ground B, phase 4)
        titles = (", ".join(r.title for r, _ in items) if words.kept()
                  else f"{len(items)} reminder" + ("s" if len(items) > 1 else ""))
        if len(items) > 1:
            log.info(f"Reminders: {len(items)} reminders at one moment for {name} — one message",
                     reminder_ids=[r.id for r, _ in items], event_kind=kind.name)
        with stories.started(stories.REMINDER_DUE, "reminders.due", area="REMINDERS",
                             title=f"{why}: {titles} for {name}", reminder_id=first.id, event_kind=kind.name,
                             reminders=len(items)):
            before = [self._step(items, event, kind, *came)] if came else []
            outcome = await self._hub.receive(event, before=before)
            if outcome.what != FAILED:
                for r, moment in items:
                    await asyncio.to_thread(store.record_sending, path, r.id, _RECORDED.get(outcome.what, "sent"),
                                            moment, outcome.words if outcome.what != SENT else "")
                story.retitle(f"{why}: {titles} for {name}: {_BECAME.get(outcome.what, outcome.what)}"
                              + (f", {outcome.words}" if outcome.what in (HELD, DROPPED) else ""))
                return
            tries = 0
            for r, moment in items:
                tries = max(tries, await asyncio.to_thread(store.record_sending, path, r.id, store.TRIED, moment,
                                                           "the message didn't reach any place"))
            if tries >= MOST_TRIES:
                for r, moment in items:
                    await asyncio.to_thread(store.record_sending, path, r.id, "failed", moment, f"tried {tries} times")
                log.warning(f"⚠️ Reminders: \"{titles}\" not sent after {tries} tries — recorded failed",
                            reminder_id=first.id, tries=tries, sending_id=event.sending_id)
                story.retitle(f"{why}: {titles} for {name}: failed after {tries} tries")
                return
            again = utc_now() + retry_wait(tries)
            for r, _ in items:  # each one's wake-up, so none sends the message again before then
                await asyncio.to_thread(wake_ups.set_job, path, KEEPER, purpose(r.id), again)
            log.warning(f"⚠️ Reminders: \"{titles}\" not sent — tried again {human_datetime(again)}",
                        reminder_id=first.id, tries=tries, sending_id=event.sending_id)
            story.retitle(f"{why}: {titles} for {name}: not sent, tried again {human_datetime(again)}")

    async def settled(self, event: Event, what: str, words: str) -> None:
        """The hub's call for an event the gate held, once a review settled it: sent, failed or dropped, recorded for
        each reminder in it."""
        for item in event.carries[ITEMS]:
            await asyncio.to_thread(store.record_sending, self._workspace_path, int(item["reminder_id"]),
                                    _RECORDED.get(what, "sent"), parse_iso8601_utc(str(item["moment"])),
                                    words if what != SENT else "")

    async def said_now(self, event: Event) -> Event:
        """The hub's call for a check-in the gate held, when a review lets it pass: what the character is told, as it
        stands now. A fix: one held overnight still said "Today" of the day before. As it was held when its reminders
        are gone."""
        path = self._workspace_path
        at = parse_iso8601_utc(str(event.carries[ITEMS][0]["moment"]))
        found = [await asyncio.to_thread(store.get, path, int(i["reminder_id"])) for i in event.carries[ITEMS]]
        items = [r for r in found
                 if r is not None and r.check_in_at and stamp(parse_iso8601_utc(r.check_in_at)) == stamp(at)]
        if not items:
            return event
        written = await asyncio.to_thread(store.check_in_written, path, [r.id for r in items], at)
        plain, told = _check_in_told(items, utc_now(), written)
        return replace(event, carries={**event.carries, TEXT: plain, INSTRUCTION: told})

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
        started = time.perf_counter()
        with stories.started(stories.REMINDER_LOOK, "reminders.look", area="REMINDERS",
                             title=f"Reading {len(due)} reminder(s) for {person}", reminders=len(due)):
            read = [(r, await asyncio.to_thread(store.records, path, r.id)) for r in due]
            said = await asyncio.to_thread(said_since, path, user_id, read, person=person)
            try:
                with noting_calls() as calls:
                    answer = await agent.look(path, person=person, reminders=read, now=now.astimezone(),
                                              said=said)
            except ReminderAgentError as exc:
                # Logged by the agent; each look moves to the next moment, so nothing is lost
                until = store.next_moment(now)
                await asyncio.to_thread(store.put_off_looks, path, due, until)
                story.retitle(f"{len(due)} reminder(s) not read for {person}: the reminder agent failed, read again "
                              f"{human_datetime(until)}")
                did = f"Not read: {exc.words} Read again {dated_datetime(until)}"
                await self._record_round(now, person, started, calls, "failed",
                                         [_round_item(r, "not_read", did) for r in due])
                return
            counts, done = await asyncio.to_thread(self._keep, due, answer.reminders, now)
            became = ", ".join(f"{n} {_TITLE_WORDS[what]}" for what, n in counts.items())
            story.retitle(f"{len(due)} reminder(s) read for {person}: {became}")
            log.info(f"Reminders: {len(due)} reminder(s) read again for {person}: {became}", user_id=user_id,
                     **{f"outcome_{k}": v for k, v in counts.items()})
            await self._record_round(now, person, started, calls, became, done)

    async def _record_round(self, now: datetime, person: str, started: float, calls: list[Any], outcome: str,
                            items: list[dict[str, Any]]) -> None:
        """Keep the round for the Events page (never fails: a failed write is one warning)."""
        await asyncio.to_thread(
            mind_records.safely, "a look round", mind_records.look_round, self._workspace_path, at=now, person=person,
            took_ms=int((time.perf_counter() - started) * 1000), ai=mind_records.ai_of(calls), outcome=outcome,
            story_id=story.current_id() or "", items=items,
        )

    def _keep(self, due: list[Reminder], items: list[LookItem],
              now: datetime) -> tuple[Counter[str], list[dict[str, Any]]]:
        """Keep what the agent decided for each reminder it was given (blocking: run off the loop). A reminder it
        left out is read again at the next moment; an item about a reminder it wasn't given is ignored. Answers the
        count of each outcome, and what came of each reminder, for the Events page."""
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
        done: list[dict[str, Any]] = []
        left_out = [r for r in due if r.id not in by_id]
        if left_out:
            log.warning(f"⚠️ Reminders: the reminder agent left {len(left_out)} reminder(s) out — read again at the "
                        "next moment", reminder_ids=[r.id for r in left_out])
            soon = store.next_moment(now)
            store.put_off_looks(path, left_out, soon)
            counts["left_out"] = len(left_out)
            done += [_round_item(r, "left_out", f"Left out by the agent: read again {dated_datetime(soon)}")
                     for r in left_out]
        for reminder_id, item in by_id.items():
            kept = self._keep_one(given[reminder_id], item, now)
            counts[item.outcome if kept is not None else "skipped"] += 1
            done.append(_round_item(given[reminder_id], item.outcome if kept is not None else "skipped",
                                    _did(item, kept, now)))
        return counts, done

    def _keep_one(self, seen: Reminder, item: LookItem, now: datetime) -> Reminder | None:
        path = self._workspace_path
        soon = store.next_moment(now)
        if item.outcome == "nothing_yet":
            kept = store.apply_look(path, seen, "nothing_yet", next_look=_ahead(item.next_look, now, fallback=soon))
        elif item.outcome == "check_in":
            at = _ahead(item.check_in_at, now, fallback=now)
            asked_at = parse_iso8601_utc(at)
            # The next look comes after the check-in. A fix: both came at one moment, and the look planned the same
            # question again. With no next look from the agent, one the person asked for is read again after its
            # check-in, and Hiro's own idea closes with it (``store.record_sending``)
            after = store.next_moment(asked_at) if item.next_look or seen.asked_by == "person" else None
            kept = store.apply_look(path, seen, "check_in", next_look=_ahead(item.next_look, asked_at, fallback=after),
                                    check_in_at=at, check_in_note=item.check_in_note or item.why)
        elif item.outcome == "changed" and item.reminder is not None:
            # Every outcome gives its next look in the item; one written inside the reminder still counts
            moment = item.next_look or item.reminder.next_look
            fields = item.reminder.model_copy(update={"next_look": _ahead(moment, now, fallback=None)})
            fields = store.with_next_look(path, fields, now)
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
