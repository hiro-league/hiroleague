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
Dec 7, 2026) while the chat has it at once. The wait is the WhatsApp place's earliest time, kept on the notice's row,
so the outbox sends it then, across a restart too (Ground B, phase 10). A newer notice for the same part withdraws the
older one's waiting copy, and a part that is back before quiet hours end sends no copy of its own: neither is sent.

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
from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime, utc_now

from ..domain import mind_records, reply_delivery
from ..services.ai_ask.gate import noting_calls
from .event_hub import CHOSEN_BY_HOUSE, FAILED, NOT_SENT, SENT, Event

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
CONNECTION = "connection"  # a notice of a channel's connection: the channel, so one that is down gets no copy of it
STAMP = "stamp"  # a conversation Hiro starts (Mind B): the skill or none, the intent, why now, kept with the message
EXPRESSION = "expression"  # a conversation Hiro starts: the feeling its decision named (Hiro Row 1 - Body)
WRITTEN = "written"  # a conversation Hiro starts: the character wrote its words (a decision model may pick its feeling)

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


class Delivery:
    """The delivery route of one running core."""

    def __init__(self, ctx: ServerContext, emit_outbound: EmitOutbound) -> None:
        self._ctx = ctx
        self._emit = emit_outbound

    @property
    def _path(self) -> Path:
        return Path(self._ctx.workspace_path)

    async def deliver(self, event: Event) -> str:
        """Say one event through the one way to speak; answers sent, failed, or not sent (a notice of the house with no
        WhatsApp to go to now)."""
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
            stamp=carries.get(STAMP) if isinstance(carries.get(STAMP), dict) else None,
            expression=carries.get(EXPRESSION) if isinstance(carries.get(EXPRESSION), dict) else None,
            by_character=bool(carries.get(WRITTEN)),
        )
        waits = ""
        if house:
            # A notice of the house: its WhatsApp copy may wait for quiet hours to end (its place's earliest time)
            saying.code = str(carries.get(PART) or "")
            waits = await self._house_copy(event, saying)
        with noting_calls() as calls:
            try:
                spoken = await speak(self._ctx, saying, self._emit)
            except NotWorded:  # never: a reminder always has its plain words
                spoken = None
        if house and spoken is not None and not spoken.sent:
            # A notice of the house goes on WhatsApp only, and is never kept to go later: the pages show what is wrong
            ended = waits or f"Not sent on WhatsApp: {spoken.error or 'it is off here'}"
            log.info(f"Delivery: {saying.why.lower() or 'a notice'} — {ended[:1].lower()}{ended[1:]}",
                     sending_id=event.sending_id)
            await self._record(event, at, started, [("About", saying.about), ("To", spoken.name)],
                               [("Text", saying.words), ("Sent", ended)], None, ended)
            return NOT_SENT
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
        if spoken.whatsapp == reply_delivery.WAITING and not waits:
            waits = "Goes with its link's card" if spoken.waits_for_card else "Waits for WhatsApp to be back"
        log.info(f"⬆️ Delivery: {saying.why.lower() or 'a message'} sent to {spoken.name} — {' and '.join(reached)}",
                 sending_id=event.sending_id, worded=spoken.worded, chars=len(spoken.words), sent_to=reached)
        saved = ("In no chat: the pages show it as a warning" if house else
                 f"In {spoken.name}'s conversation, marked as started by Hiro" if spoken.kept else "Not kept in the conversation")
        gave_out = [("Text", spoken.words), ("Sent", places or "Nowhere yet"), ("Saved", saved)]
        outcome = f"Sent to {places}, {how}" if places else f"Kept, {how}"
        if waits:
            gave_out.append(("WhatsApp", waits))
            outcome += f"; {waits[0].lower()}{waits[1:]}"
        await self._record(event, at, started, took_in, gave_out, mind_records.ai_of(calls), outcome)
        if spoken.kept and not house and saying.conversation_id:
            await self._extraction_job(int(saying.conversation_id), event.sending_id)
        return SENT

    async def _extraction_job(self, conversation_id: int, message_id: str) -> None:
        """What Hiro said on his own (a start, a reminder) sets its conversation's memory extraction job, as a reply
        does: read once the conversation is quiet, so the days Hiro spoke of a thing are counted even when the person
        never answers (Mind B, phase 9). A failure is logged and never undoes the send."""
        from ..services.memory import extraction_jobs
        from .preferences_runtime import preferences_runtime_for

        path = self._path
        try:
            await asyncio.to_thread(extraction_jobs.after_turn, path, conversation_id,
                                    preferences_runtime_for(path).current.memory, message_id=message_id)
        except Exception:  # the message was sent; the person's next turn sets the job again
            log.error("❌ Delivery: the conversation's memory extraction job couldn't be set",
                      conversation=conversation_id, exc_info=True)

    async def _house_copy(self, event: Event, saying: Any) -> str:
        """A notice of the house: a newer notice for the same part withdraws the older one's waiting WhatsApp copy;
        that WhatsApp's own connection is down is never copied to it; a part back before quiet hours end sends no copy
        of its own; else, in quiet hours, its copy waits for them to end. Answers the words of that wait ("": the copy
        goes now)."""
        from .part_health import CAME_BACK, WENT_DOWN
        from .speak import PART_STATE

        part = saying.code
        withdrawn = await asyncio.to_thread(reply_delivery.withdraw, self._path, PART_STATE.name, part, "whatsapp")
        until = self._quiet_until()
        if withdrawn:
            log.info(f"Delivery: a newer notice for {part} — the waiting WhatsApp copy is withdrawn",
                     sending_id=event.sending_id, replaced=withdrawn)
        if event.carries.get(CONNECTION) == "whatsapp" and event.carries.get(TURN) == WENT_DOWN:
            # A copy on WhatsApp could only arrive once it is back, just before the notice that says so
            saying.whatsapp = False
            return "Not sent: WhatsApp's own connection is down"
        if withdrawn and until is not None and event.carries.get(TURN) == CAME_BACK:
            log.info(f"Delivery: {part} is back before quiet hours end — neither WhatsApp copy is sent",
                     sending_id=event.sending_id)
            saying.whatsapp = False
            return "Not sent: it came back before quiet hours ended, so no copy was needed"
        if until is None:
            return ""
        if event.loses_value_at is not None and until >= event.loses_value_at:
            log.info(f"Delivery: the notice for {part} is over before quiet hours end — no WhatsApp copy is sent",
                     sending_id=event.sending_id)
            saying.whatsapp = False
            return "Not sent: it is over before quiet hours end"
        saying.whatsapp_from = until
        log.info("Delivery: the notice's WhatsApp copy waits for quiet hours to end", sending_id=event.sending_id,
                 until=until.isoformat())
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

    async def _record(self, event: Event, at: datetime, started: float, took_in: list[tuple[str, str]],
                      gave_out: list[tuple[str, str]], ai: dict[str, Any] | None, outcome: str) -> None:
        """Delivery's step on the event's record, and how it ended, for the Events page (never fails)."""
        ms = int((time.perf_counter() - started) * 1000)
        step = mind_records.step(mind_records.DELIVERY, at, ms, took_in, gave_out, ai)
        await asyncio.to_thread(mind_records.safely, "a delivery", mind_records.add_step, self._path,
                                event.sending_id, step, outcome=outcome)
