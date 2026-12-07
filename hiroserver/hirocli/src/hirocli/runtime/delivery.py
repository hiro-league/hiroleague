"""Delivery (Hiro Row 1 - Mind A, phase 6): the hub's route for what Hiro starts. It words a message, sends it and keeps
it in the person's conversation. It never decides whether to send: the permission gate did, before.

Given an event that passed the gate, it:

1. **Stops a second copy:** an event whose sending id is a message already kept in the conversation was sent: it
   answers sent again, with no send.
2. **Words it** in the character's voice when the event asks for it (one AI call, spent as :data:`USE_STARTED` for
   the person, which the gate's most-spent limit reads back). When the character can't write (no model, its limit
   used, the call failed), the plain words go instead, with a warning: a due reminder never waits on the AI.
3. **Sends it** to the core's chat always: kept in the person's General conversation, marked ``started_by_hiro``
   (the chat shows the mark; the gate counts these), and sent to their device app's chat. Kept in Hiro's own thread
   too, so the person's answer is a normal turn that sees what Hiro sent.
4. **Sends it on WhatsApp too** when the person chose to have reminders there (their card on the People page) and has
   a number. WhatsApp follows the place's switchboard: a test environment's fake WhatsApp only logs the send.

A notice of the house (a part went down or is back: ``part_notices.py``) goes the same way, with three differences
(Ground B, phase 6): it is not marked ``started_by_hiro`` (it never uses up the owner's limits), its WhatsApp copy goes
to the owner's number whatever their reminders choice, and that copy waits for quiet hours to end (Michel, Dec 7,
2026) while the chat has it at once. A part that is back before quiet hours end takes its waiting "down" copy with it:
neither is sent. A copy waiting for quiet hours is held by the running core only (a restart drops it; the chat kept
the notice).

It answers sent when the core's chat kept it, or WhatsApp took it; else failed. What it carries
(:data:`TEXT`, :data:`INSTRUCTION`, :data:`ABOUT`, :data:`WHY`, :data:`USER`) is set by the part that sends the event.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import WHATSAPP_CALL_SEND, WHATSAPP_ERROR_NOT_CONNECTED
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import switchboard, tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime, utc_now

from ..domain import mind_records, reply_delivery
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY
from ..services.ai_ask.gate import noting_calls, spending
from .event_hub import CHOSEN_BY_HOUSE, FAILED, SENT, Event
from .extension_manager import ChannelCallError
from .permission_gate import STARTED_KEY, USE_STARTED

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


def already_sent(workspace_path: Path, sending_id: str) -> bool:
    """Whether a message with this sending id is kept in a conversation already (blocking)."""
    from ..domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with sqlite3.connect(str(data_db_path(workspace_path))) as conn:
        return conn.execute("SELECT 1 FROM messages WHERE external_id = ?", (sending_id,)).fetchone() is not None


def _recipient(workspace_path: Path, person_id: str, *, house: bool = False) -> tuple[str, str]:
    """(what Hiro calls them, the WhatsApp number its reminders go to, "" for none): the person's, or the owner's for
    the seeded chat user (blocking). A person who chose not to have reminders on WhatsApp has none here. A notice of
    the house (``house``) goes to the number whatever that choice: a part that is down must reach the owner."""
    from ..domain.people import get_person, list_people
    from ..domain.talkers import owner_person

    person = get_person(workspace_path, person_id) if person_id else owner_person(list_people(workspace_path))
    if person is None:
        return "you", ""
    if not person.whatsapp_reminders and not house:
        return person.hiro_calls_them, ""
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
        """Word, send and keep one event; answers sent or failed."""
        from ..domain.conversation_channel import person_conversation

        path = self._path
        started, at = time.perf_counter(), utc_now()
        if await asyncio.to_thread(already_sent, path, event.sending_id):
            log.info("Delivery: already sent — not sent again", sending_id=event.sending_id)
            await self._record(event, at, started, [], [("Sent", "Already sent before: not sent again")], None,
                               "Already sent before: not sent again")
            return SENT
        carries = event.carries
        user_id = int(carries[USER])
        conversation = await asyncio.to_thread(person_conversation, path, user_id)
        house = event.chosen_by == CHOSEN_BY_HOUSE
        name, number = await asyncio.to_thread(_recipient, path, event.for_person, house=house)
        with noting_calls() as calls:
            words, worded = await self._words(event, int(conversation.id), name)
        reached: list[str] = []
        waits = ""
        if house:
            waits = self._house_copy(event, number, words, name)
            number = "" if waits else number
        copy = ""
        if number:
            copy = await self._whatsapp(number, words, name, event, house=house)
            if copy == reply_delivery.SENT:
                reached.append("whatsapp")
        # The core's chat always: the device app's chat gets it, and the conversation keeps it
        if await self._app(int(conversation.id), words, event):
            reached.append("app")
        # A reminder's WhatsApp copy keeps its delivery state on the row (Ground B, phase 6): one that couldn't go now
        # waits, and WhatsApp's send line sends it when WhatsApp is back. A notice of the house never waits as a row.
        states = reply_delivery.waiting("whatsapp", to=number) if copy and not house else {}
        if states and copy != reply_delivery.WAITING:
            states[reply_delivery.DELIVERY_KEY] = copy
        kept = await self._keep(event, int(conversation.id), words, reached, states)
        how = "in the character's words" if worded else "in plain words"
        took_in = [("About", str(carries.get(ABOUT) or "")), ("To", name),
                   ("Wording", "Asked of the character" if event.wants_wording else "None: plain words")]
        places = " and ".join(_PLACES.get(p, p) for p in reached)
        if copy == reply_delivery.WAITING and not house:
            waits = "Waits for WhatsApp to be back"
        if not kept and "whatsapp" not in reached:
            log.warning(f"⚠️ Delivery: not sent to {name} — the core's chat couldn't keep it",
                        sending_id=event.sending_id)
            await self._record(event, at, started, took_in, [("Text", words), ("Sent", places or "Nowhere")],
                               mind_records.ai_of(calls), "Not sent: the core's chat couldn't keep it")
            return FAILED
        log.info(f"⬆️ Delivery: {str(carries.get(WHY) or 'a message').lower()} sent to {name} — "
                 f"{' and '.join(reached)}", sending_id=event.sending_id, worded=worded, chars=len(words),
                 sent_to=reached)
        marked = "" if house else ", marked as started by Hiro"
        saved = f"In {name}'s conversation{marked}" if kept else "Not kept in the conversation"
        gave_out = [("Text", words), ("Sent", places), ("Saved", saved)]
        outcome = f"Sent to {places}, {how}"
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
        sent = await self._whatsapp(number, words, name, event) == reply_delivery.SENT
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

    async def _words(self, event: Event, conversation_id: int, name: str) -> tuple[str, bool]:
        """The words that go out, and whether the character wrote them."""
        plain = str(event.carries.get(TEXT) or "")
        instruction = str(event.carries.get(INSTRUCTION) or "")
        agent = self._ctx.agent_manager
        if not event.wants_wording or not instruction:
            return plain, False
        if agent is None:
            log.warning("⚠️ Delivery: Hiro isn't running, so the plain words go", sending_id=event.sending_id)
            return plain, False
        try:
            with spending(use=USE_STARTED, person_id=event.for_person, label=str(event.carries.get(WHY) or "")):
                written, _character = await agent.write_as_character(
                    conversation_id, _WRITE_AS.format(name=name, instruction=instruction))
        except Exception as exc:  # no model, its limit used, or the call failed: the message still goes, plainly
            log.warning("⚠️ Delivery: the character couldn't word it — the plain words go", error=str(exc),
                        sending_id=event.sending_id)
            return plain, False
        return written, True

    async def _whatsapp(self, number: str, words: str, name: str, event: Event, *, house: bool = False) -> str:
        """The WhatsApp copy: sent; waiting (WhatsApp isn't running or connected now: it goes when it is back);
        unsure (it may have arrived: never sent again); or "" (not sent here: the switchboard has WhatsApp off)."""
        mode = switchboard.mode("whatsapp")
        if mode == switchboard.FAKE:
            # A test environment's stand-in: the send is only logged
            log.info(f"Delivery: WhatsApp is a stand-in here — the message to {name} is only logged",
                     sending_id=event.sending_id, chars=len(words))
            return reply_delivery.SENT
        if mode != switchboard.REAL:
            log.warning(f"⚠️ Delivery: not sent on WhatsApp — WhatsApp is {mode} here", sending_id=event.sending_id)
            return ""
        channels = self._ctx.extension_manager
        try:
            if channels is None:
                raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
            from .whatsapp_for_extensions import SEND_TIMEOUT_S, WHATSAPP_CHANNEL

            await channels.call_channel(WHATSAPP_CHANNEL, WHATSAPP_CALL_SEND, {"to": number, "text": words},
                                        timeout=SEND_TIMEOUT_S)
        except ChannelCallError as exc:
            if exc.reason in ("not_running", WHATSAPP_ERROR_NOT_CONNECTED):
                if house:
                    # Said as it is: a notice of the house never waits as a row (its "back" notice follows), and the
                    # line said "waits" for a copy that was never sent (live check, Dec 7, 2026)
                    log.info(f"Delivery: the WhatsApp copy to {name} isn't sent — WhatsApp isn't connected now, and "
                             "a notice of the house isn't kept to send later", error=exc.reason,
                             sending_id=event.sending_id)
                else:
                    log.info(f"Delivery: the WhatsApp copy to {name} waits — WhatsApp isn't connected now",
                             error=exc.reason, sending_id=event.sending_id)
                return reply_delivery.WAITING
            # A send that timed out or failed in WhatsApp may have arrived: never sent again
            log.warning(f"⚠️ Delivery: not sent on WhatsApp to {name} — not sent again, since it may have arrived",
                        error=str(exc), sending_id=event.sending_id)
            return reply_delivery.UNSURE
        return reply_delivery.SENT

    async def _app(self, conversation_id: int, words: str, event: Event) -> bool:
        """The chat of the device app: a frame for the conversation's person (the outbound queue finds their
        devices; one that isn't on reads it from its history)."""
        frame = UnifiedMessage(
            routing=MessageRouting(id=event.sending_id, channel=MANDATORY_CHANNEL_NAME, direction="outbound",
                                   sender_id="server", metadata={CHAT_CHANNEL_ID_METADATA_KEY: str(conversation_id),
                                                                 **self._marked(event)}),
            content=[ContentItem(content_type="text", body=words)],
        )
        try:
            await self._emit(frame)
        except Exception as exc:  # the queue refused it: the app's chat isn't reached
            log.warning("⚠️ Delivery: not sent to the device app", error=str(exc), sending_id=event.sending_id)
            return False
        return True

    @staticmethod
    def _marked(event: Event) -> dict[str, Any]:
        """The conversation's mark, as metadata: why Hiro started it, and what about. A notice of the house has none:
        Hiro didn't start it, and the gate never counts it against the limits."""
        if event.chosen_by == CHOSEN_BY_HOUSE:
            return {}
        return {STARTED_KEY: {"kind": event.kind, "why": str(event.carries.get(WHY) or ""),
                              "about": str(event.carries.get(ABOUT) or "")}}

    async def _keep(self, event: Event, conversation_id: int, words: str, reached: list[str],
                    states: dict[str, Any] | None = None) -> bool:
        """Kept in the conversation (the core's chat) and in Hiro's thread; answers whether the conversation kept it.
        Hiro's thread is best effort."""
        from ..domain.conversation_channel import notify_conversation_channel_changed, update_last_message_at
        from ..domain.message_store import save_message

        path = self._path
        try:
            await save_message(path, external_id=event.sending_id, channel_id=conversation_id, sender_type="agent",
                               sender_id="server", content_type="text", body=words,
                               metadata={**self._marked(event), "sent_to": reached, **(states or {})})
            await asyncio.to_thread(update_last_message_at, path, conversation_id)
            await asyncio.to_thread(notify_conversation_channel_changed, path, conversation_id)
        except Exception:
            log.error("❌ Delivery: not kept in the conversation", sending_id=event.sending_id, exc_info=True)
            return False
        agent = self._ctx.agent_manager
        if agent is not None:
            # Not awaited: it waits for a turn the conversation may be in
            tasks.keep(self._add_to_thread(agent, conversation_id, words, event.sending_id),
                       name=f"started-to-thread-{conversation_id}")
        return True

    @staticmethod
    async def _add_to_thread(agent: Any, conversation_id: int, words: str, sending_id: str) -> None:
        try:
            await agent.add_sent_message(conversation_id, words)
        except Exception:
            log.error("❌ Delivery: sent, but not added to Hiro's thread", sending_id=sending_id, exc_info=True)
