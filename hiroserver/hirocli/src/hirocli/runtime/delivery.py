"""Delivery (Hiro Row 1 - Mind A, phase 6): the hub's route for what Hiro starts. It never decides whether to send:
the permission gate did, before. It says the event through the one way to speak (``speak.py``, Ground B phase 8), as
the kind its event kind declares (``EventKind.says``): a due reminder or an early alert, a reminder check-in, a part's
state. The one way stops a second copy, words it in the character's voice when the event asks for it (a due reminder
never waits on the AI: the plain words go when the character can't write), keeps it in the person's General
conversation marked with its kind (the gate counts the kinds Hiro started), sends it to their device app's chat, and on
WhatsApp when the person chose to have reminders there. Each of Hiro's turns reads its history from the chat, so the
person's answer is a normal turn that sees what Hiro sent.

A notice of the house (a part went down or is back: ``part_notices.py``) goes the same way, with three differences
(Ground B, phase 6): its kind is never counted as started by Hiro (it never uses up the owner's limits), its WhatsApp
copy goes to the owner's number whatever their reminders choice, and that copy waits for quiet hours to end (Michel,
Dec 7, 2026) while the chat has it at once. A part that is back before quiet hours end takes its waiting "down" copy
with it: neither is sent. A copy waiting for quiet hours is held by the running core only (a restart drops it; the chat
kept the notice).

It answers sent when the core's chat kept it, or WhatsApp took it; else failed. What it carries
(:data:`TEXT`, :data:`INSTRUCTION`, :data:`ABOUT`, :data:`WHY`, :data:`USER`) is set by the part that sends the event.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime, utc_now

from ..domain import mind_records, reply_delivery
from ..services.ai_ask.gate import noting_calls
from .event_hub import CHOSEN_BY_HOUSE, FAILED, SENT, Event

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("DELIVERY")

# What an event for delivery carries
USER = "user_id"  # the person's chat user: their conversation
TEXT = "text"  # the plain words, sent when there is no wording
INSTRUCTION = "instruction"  # what the character is asked to write, when the event wants wording
ABOUT = "about"  # what it is about, for the conversation's mark ("Dentist")
WHY = "why"  # why Hiro started it, for the mark ("Due reminder", "Early alert", "Reminder check-in")
PART = "part"  # a notice of the house: the part it is about ("devices"), so a newer notice replaces a waiting copy
TURN = "turn"  # a notice of the house: the part's turn, down or back

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

# Where a message reached, as the Events page says it
_PLACES = {"whatsapp": "WhatsApp", "app": "the app"}

_WRITE_AS = (
    "Write a short message to {name}, started by you (they did not just write to you). {instruction}\n\n"
    # Seen with real AI: told the reminder's notes, the character recited them (how long it stays worth saying, what
    # done looks like) in a long list. The notes are for understanding; the message says what matters, briefly.
    "Say it the way a friend would, in a sentence or two for each thing. A reminder's notes are there for you to "
    "understand it: never repeat what they say about timing, what done looks like or how important it is. Add no "
    "fact. Reply with the message only."
)


def _says(event: Event) -> str:
    """The kind of message an event says (its kind's declaration)."""
    from .event_hub import KINDS

    kind = next((k for k in KINDS if k.name == event.kind), None)
    if kind is None or not kind.says:
        raise ValueError(f"Delivery: an event of kind {event.kind!r} says nothing")
    return kind.says


def _conversation_of(workspace_path: Path, user_id: Any) -> int | None:
    """The person's General conversation, by the chat user the event carries (blocking); None: the one way finds it."""
    from ..domain.conversation_channel import person_conversation

    return int(person_conversation(workspace_path, int(user_id)).id) if user_id not in (None, "") else None


def _owner_number(workspace_path: Path, person_id: str) -> tuple[str, str]:
    """(what Hiro calls them, their WhatsApp number): a notice of the house goes to the number whatever their
    reminders choice (blocking)."""
    from ..domain.people import get_person, list_people
    from ..domain.talkers import owner_person

    person = get_person(workspace_path, person_id) if person_id else owner_person(list_people(workspace_path))
    if person is None:
        return "you", ""
    return person.hiro_calls_them, "".join(ch for ch in (person.whatsapp or "") if ch.isdigit())


class Delivery:
    """The delivery route of one running core."""

    def __init__(self, ctx: ServerContext, emit_outbound: EmitOutbound) -> None:
        self._ctx = ctx
        self._emit = emit_outbound
        # A notice of the house's WhatsApp copy that waits for quiet hours to end, by the part it is about
        self._quiet_copies: dict[str, tuple[Event, asyncio.Task[None]]] = {}

    @property
    def _path(self) -> Path:
        return Path(self._ctx.workspace_path)

    async def deliver(self, event: Event) -> str:
        """Say one event through the one way to speak; answers sent or failed."""
        from .speak import NotWorded, Saying, speak

        path = self._path
        started, at = time.perf_counter(), utc_now()
        carries = event.carries
        house = event.chosen_by == CHOSEN_BY_HOUSE
        saying = Saying(
            kind=_says(event), for_person=event.for_person, words=str(carries.get(TEXT) or ""),
            instruction=str(carries.get(INSTRUCTION) or "") if event.wants_wording else "",
            sending_id=event.sending_id, about=str(carries.get(ABOUT) or ""), why=str(carries.get(WHY) or ""),
            conversation_id=await asyncio.to_thread(_conversation_of, path, carries.get(USER)),
        )
        waits = ""
        if house:
            # A notice of the house: its WhatsApp copy may wait for quiet hours to end (held here, not by the row)
            name, number = await asyncio.to_thread(_owner_number, path, event.for_person)
            waits = self._house_copy(event, number, saying.words, name)
            saying.whatsapp = not waits
        with noting_calls() as calls:
            try:
                spoken = await speak(self._ctx, saying, self._emit)
            except NotWorded:  # never: a reminder always has its plain words
                spoken = None
        if spoken is None or (not spoken.already and not spoken.kept and "whatsapp" not in spoken.sent_to):
            name = spoken.name if spoken else ""
            log.warning(f"⚠️ Delivery: not sent to {name or 'them'} — the core's chat couldn't keep it",
                        sending_id=event.sending_id)
            await self._record(event, at, started, [], [("Sent", "Nowhere")], mind_records.ai_of(calls),
                               "Not sent: the core's chat couldn't keep it")
            return FAILED
        if spoken.already:
            await self._record(event, at, started, [], [("Sent", "Already sent before: not sent again")], None,
                               "Already sent before: not sent again")
            return SENT
        reached = spoken.sent_to
        how = "in the character's words" if spoken.worded else "in plain words"
        took_in = [("About", saying.about), ("To", spoken.name),
                   ("Wording", "Asked of the character" if event.wants_wording else "None: plain words")]
        places = " and ".join(_PLACES.get(p, p) for p in reached)
        if spoken.whatsapp == reply_delivery.WAITING:
            waits = "Waits for WhatsApp to be back"
        log.info(f"⬆️ Delivery: {saying.why.lower() or 'a message'} sent to {spoken.name} — {' and '.join(reached)}",
                 sending_id=event.sending_id, worded=spoken.worded, chars=len(spoken.words), sent_to=reached)
        marked = "" if house else ", marked as started by Hiro"
        saved = f"In {spoken.name}'s conversation{marked}" if spoken.kept else "Not kept in the conversation"
        gave_out = [("Text", spoken.words), ("Sent", places or "Nowhere yet"), ("Saved", saved)]
        outcome = f"Sent to {places}, {how}" if places else f"Kept, {how}"
        if waits:
            gave_out.append(("WhatsApp", waits))
            outcome += f"; {waits[0].lower()}{waits[1:]}"
        await self._record(event, at, started, took_in, gave_out, mind_records.ai_of(calls), outcome)
        return SENT

    def _house_copy(self, event: Event, number: str, words: str, name: str) -> str:
        """A notice of the house: when quiet hours are on, its WhatsApp copy waits for them to end, and the words of
        that wait are answered (""; the copy goes now). A newer notice for the same part replaces a waiting copy, and
        a part back before the end takes its waiting "down" copy with it: neither is sent."""
        from .part_health import CAME_BACK

        part = str(event.carries.get(PART) or "")
        until = self._quiet_until()
        waiting = self._quiet_copies.pop(part, None)
        if waiting is not None:
            waiting[1].cancel()
            if until is not None and event.carries.get(TURN) == CAME_BACK:
                log.info(f"Delivery: {part} is back before quiet hours end — neither WhatsApp copy is sent",
                         sending_id=event.sending_id, replaced=waiting[0].sending_id)
                return "Not sent: it came back before quiet hours ended, so no copy was needed"
        if not number or until is None:
            return ""
        task = tasks.keep(self._copy_after_quiet(event, number, words, name, until), name=f"quiet-copy-{part}")
        self._quiet_copies[part] = (event, task)
        log.info(f"Delivery: the notice's WhatsApp copy to {name} waits for quiet hours to end",
                 sending_id=event.sending_id, until=until.isoformat())
        return f"Waits for quiet hours to end, {human_datetime(until, utc_now())}"

    def _quiet_until(self) -> datetime | None:
        """When quiet hours end, when they are on now; None outside them, or when the limits can't be read (logged:
        the copy then goes at once)."""
        from .permission_gate import limits_of, quiet_until

        try:
            limits = limits_of(self._path)()
        except Exception as exc:
            log.warning("⚠️ Delivery: quiet hours couldn't be read — the WhatsApp copy goes now", error=str(exc))
            return None
        return quiet_until(utc_now(), limits.quiet_from, limits.quiet_to)

    async def _copy_after_quiet(self, event: Event, number: str, words: str, name: str, until: datetime) -> None:
        """Send a notice's WhatsApp copy once quiet hours end (unless the server stops first, or a newer notice
        replaced it: the task is cancelled)."""
        wait_s = max(0.0, (until - utc_now()).total_seconds())
        try:
            await asyncio.wait_for(self._ctx.stop_event.wait(), timeout=wait_s)
            return  # the server stops: the chat kept the notice
        except TimeoutError:
            pass
        part = str(event.carries.get(PART) or "")
        if self._quiet_copies.get(part, (None,))[0] is event:
            self._quiet_copies.pop(part, None)
        from .speak import send_whatsapp

        sent = (await send_whatsapp(self._ctx, number, words, name, event.sending_id,
                                    why="a notice after quiet hours"))[0] == reply_delivery.SENT
        log.info(f"Delivery: the notice's WhatsApp copy to {name} after quiet hours — {'sent' if sent else 'not sent'}",
                 sending_id=event.sending_id)
        await asyncio.to_thread(
            mind_records.safely, "a delivery", mind_records.add_step, self._path, event.sending_id,
            mind_records.step(mind_records.DELIVERY, utc_now(), None, [],
                              [("WhatsApp", "Sent after quiet hours" if sent else "Not sent after quiet hours")]),
            outcome="Its WhatsApp copy sent after quiet hours" if sent else "Its WhatsApp copy failed after quiet hours")

    async def _record(self, event: Event, at: datetime, started: float, took_in: list[tuple[str, str]],
                      gave_out: list[tuple[str, str]], ai: dict[str, Any] | None, outcome: str) -> None:
        """Delivery's step on the event's record, and how it ended, for the Events page (never fails)."""
        ms = int((time.perf_counter() - started) * 1000)
        step = mind_records.step(mind_records.DELIVERY, at, ms, took_in, gave_out, ai)
        await asyncio.to_thread(mind_records.safely, "a delivery", mind_records.add_step, self._path,
                                event.sending_id, step, outcome=outcome)
