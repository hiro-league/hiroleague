"""Delivery (Hiro Row 1 - Mind A, phase 6): the hub's route for what Hiro starts. It words a message, sends it and keeps
it in the person's conversation. It never decides whether to send: the permission gate did, before.

Given an event that passed the gate, it:

1. **Stops a second copy:** an event whose sending id is a message already kept in the conversation was sent: it
   answers sent again, with no send.
2. **Words it** in the character's voice when the event asks for it (one AI call, spent as :data:`USE_STARTED` for
   the person, which the gate's most-spent limit reads back). When the character can't write (no model, its limit
   used, the call failed), the plain words go instead, with a warning: a due reminder never waits on the AI.
3. **Sends it** where the setting says (``prefs.delivery.send_to``): WhatsApp, the chat of the device app, or both.
   WhatsApp follows the place's switchboard: a test environment's fake WhatsApp only logs the send.
4. **Keeps it** in the person's General conversation, marked ``started_by_hiro`` (the chat shows the mark; the gate
   counts these), and in Hiro's own thread, so the person's answer is a normal turn that sees what Hiro sent.

It answers sent when at least one place took the message, else failed (nothing kept). What it carries
(:data:`TEXT`, :data:`INSTRUCTION`, :data:`ABOUT`, :data:`WHY`, :data:`USER`) is set by the part that sends the event.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import WHATSAPP_CALL_SEND
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import switchboard, tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger

from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY
from ..services.ai_ask.gate import spending
from .event_hub import FAILED, SENT, Event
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

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

_WRITE_AS = (
    "Write a short message to {name}, started by you (they did not just write to you). {instruction}\n\n"
    "Keep every fact and add none. Reply with the message only."
)


def already_sent(workspace_path: Path, sending_id: str) -> bool:
    """Whether a message with this sending id is kept in a conversation already (blocking)."""
    from ..domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with sqlite3.connect(str(data_db_path(workspace_path))) as conn:
        return conn.execute("SELECT 1 FROM messages WHERE external_id = ?", (sending_id,)).fetchone() is not None


def _recipient(workspace_path: Path, person_id: str) -> tuple[str, str]:
    """(what Hiro calls them, their WhatsApp number): the person's, or the owner's for the seeded chat user (blocking)."""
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

    @property
    def _path(self) -> Path:
        return Path(self._ctx.workspace_path)

    async def deliver(self, event: Event) -> str:
        """Word, send and keep one event; answers sent or failed."""
        from ..domain.conversation_channel import person_conversation
        from .preferences_runtime import preferences_runtime_for

        path = self._path
        if await asyncio.to_thread(already_sent, path, event.sending_id):
            log.info("Delivery: already sent — not sent again", sending_id=event.sending_id)
            return SENT
        carries = event.carries
        user_id = int(carries[USER])
        conversation = await asyncio.to_thread(person_conversation, path, user_id)
        name, number = await asyncio.to_thread(_recipient, path, event.for_person)
        words, worded = await self._words(event, int(conversation.id), name)
        send_to = preferences_runtime_for(path).current.delivery.send_to
        reached: list[str] = []
        if send_to in ("both", "whatsapp") and await self._whatsapp(number, words, name, event):
            reached.append("whatsapp")
        if send_to in ("both", "app") and await self._app(int(conversation.id), words, event):
            reached.append("app")
        if not reached:
            log.warning(f"⚠️ Delivery: not sent to {name} — no place took it", sending_id=event.sending_id,
                        send_to=send_to)
            return FAILED
        await self._keep(event, int(conversation.id), words, reached)
        log.info(f"⬆️ Delivery: {str(carries.get(WHY) or 'a message').lower()} sent to {name} — "
                 f"{' and '.join(reached)}", sending_id=event.sending_id, worded=worded, chars=len(words),
                 sent_to=reached)
        return SENT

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

    async def _whatsapp(self, number: str, words: str, name: str, event: Event) -> bool:
        if not number:
            log.warning(f"⚠️ Delivery: not sent on WhatsApp — {name} has no WhatsApp number",
                        sending_id=event.sending_id)
            return False
        mode = switchboard.mode("whatsapp")
        if mode == switchboard.FAKE:
            # A test environment's stand-in: the send is only logged
            log.info(f"Delivery: WhatsApp is a stand-in here — the message to {name} is only logged",
                     sending_id=event.sending_id, chars=len(words))
            return True
        if mode != switchboard.REAL:
            log.warning(f"⚠️ Delivery: not sent on WhatsApp — WhatsApp is {mode} here", sending_id=event.sending_id)
            return False
        channels = self._ctx.extension_manager
        try:
            if channels is None:
                raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
            from .whatsapp_for_extensions import SEND_TIMEOUT_S, WHATSAPP_CHANNEL

            await channels.call_channel(WHATSAPP_CHANNEL, WHATSAPP_CALL_SEND, {"to": number, "text": words},
                                        timeout=SEND_TIMEOUT_S)
        except ChannelCallError as exc:
            reason = "WhatsApp isn't running in HiroLeague" if exc.reason == "not_running" else str(exc)
            log.warning(f"⚠️ Delivery: not sent on WhatsApp to {name}", error=reason, sending_id=event.sending_id)
            return False
        return True

    async def _app(self, conversation_id: int, words: str, event: Event) -> bool:
        """The chat of the device app: a frame for the conversation's person (the outbound queue finds their
        devices; one that isn't on reads it from its history)."""
        frame = UnifiedMessage(
            routing=MessageRouting(id=event.sending_id, channel=MANDATORY_CHANNEL_NAME, direction="outbound",
                                   sender_id="server", metadata={CHAT_CHANNEL_ID_METADATA_KEY: str(conversation_id),
                                                                 STARTED_KEY: self._mark(event)}),
            content=[ContentItem(content_type="text", body=words)],
        )
        try:
            await self._emit(frame)
        except Exception as exc:  # the queue refused it: the app's chat isn't reached
            log.warning("⚠️ Delivery: not sent to the device app", error=str(exc), sending_id=event.sending_id)
            return False
        return True

    @staticmethod
    def _mark(event: Event) -> dict[str, Any]:
        """What the conversation's mark says: why Hiro started it, and what about."""
        return {"kind": event.kind, "why": str(event.carries.get(WHY) or ""),
                "about": str(event.carries.get(ABOUT) or "")}

    async def _keep(self, event: Event, conversation_id: int, words: str, reached: list[str]) -> None:
        """Kept in the conversation and in Hiro's thread. Best effort: the message went out, so a failure here is
        logged, never reported as a failed send."""
        from ..domain.conversation_channel import notify_conversation_channel_changed, update_last_message_at
        from ..domain.message_store import save_message

        path = self._path
        try:
            await save_message(path, external_id=event.sending_id, channel_id=conversation_id, sender_type="agent",
                               sender_id="server", content_type="text", body=words,
                               metadata={STARTED_KEY: self._mark(event), "sent_to": reached})
            await asyncio.to_thread(update_last_message_at, path, conversation_id)
            await asyncio.to_thread(notify_conversation_channel_changed, path, conversation_id)
        except Exception:
            log.error("❌ Delivery: sent, but not kept in the conversation", sending_id=event.sending_id,
                      exc_info=True)
            return
        agent = self._ctx.agent_manager
        if agent is not None:
            # Not awaited: it waits for a turn the conversation may be in
            tasks.keep(self._add_to_thread(agent, conversation_id, words, event.sending_id),
                       name=f"started-to-thread-{conversation_id}")

    @staticmethod
    async def _add_to_thread(agent: Any, conversation_id: int, words: str, sending_id: str) -> None:
        try:
            await agent.add_sent_message(conversation_id, words)
        except Exception:
            log.error("❌ Delivery: sent, but not added to Hiro's thread", sending_id=sending_id, exc_info=True)
