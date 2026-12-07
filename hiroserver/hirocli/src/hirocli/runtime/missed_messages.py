"""Messages Hiro did not answer in time, and the one notice that tells the person (Michel, Dec 3, 2026).

A message is answered only while it is young: sent within ``chat.answer_window_min``. An older one, such as a WhatsApp
message held while the core was off, or one that waited past the window for Hiro to start, is kept in the history,
marked failed, and not run (no paid call). So is a message a stop cut off before its answer went out, found by the
sweep at the next start. Each conversation then gets one notice listing what was missed; the person sends again what
they still need. A conversation's misses that arrive together (WhatsApp hands its held messages over in a burst) make
one notice.

The notice is saved waiting on its channel (Ground B, phase 6: the start's sweep sent it when Hiro was ready, while
WhatsApp, starting beside it, often wasn't, and it was lost): its channel's send line hands it over when the channel
is connected, or takes it when the channel signs in, inside the answer window counted from when it was saved.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from hiro_channel_sdk.constants import CONTENT_TYPE_TEXT
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ..domain import reply_delivery
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, resolve_chat_channel_from_metadata
from ..domain.message_store import (
    COMPLETED,
    FAILED,
    PROCESSING,
    ROUTING_KEY,
    list_unfinished_inbound,
    patch_message_metadata,
    save_message,
)
from .comm_log import comm_peer_label

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("AGENT.MISSED")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

# A conversation's misses that arrive within this of each other make one notice
NOTICE_QUIET_S = 3.0
# How far back the start's sweep looks: a turn a stop cut off long ago (before this sweep existed) is history, not
# something to tell the person about now
SWEEP_LOOKBACK = timedelta(days=1)

MISSED = "missed"  # sent too long ago, or Hiro was not ready within the window
INTERRUPTED = "interrupted"  # a stop cut its turn off before the answer went out
_ERROR_WORDS = {
    MISSED: "Sent while Hiro was away; not answered.",
    INTERRUPTED: "Hiro stopped before answering it.",
}


def age_s(msg: UnifiedMessage, now: datetime | None = None) -> float:
    """Seconds since the message was sent (its routing time: WhatsApp's own send time, a device's arrival)."""
    return ((now or utc_now()) - msg.routing.timestamp).total_seconds()


def within_window(msg: UnifiedMessage, window_min: int, now: datetime | None = None) -> bool:
    """Whether the message is still young enough to be answered."""
    return age_s(msg, now) < window_min * 60


def notice_words(sent: list[datetime], now: datetime | None = None) -> str:
    """The one notice for a conversation's missed messages, with when they were sent (12-hour, with the day)."""
    first, last = min(sent), max(sent)
    if len(sent) == 1:
        return (
            f"I missed your message from {human_datetime(first, now)}, while I was away. "
            "Send it again if you still need it."
        )
    return (
        f"I missed {len(sent)} messages you sent between {human_datetime(first, now)} and "
        f"{human_datetime(last, now)}, while I was away. Send again what you still need."
    )


@dataclass
class _Group:
    """A conversation's misses waiting for their notice."""

    last: UnifiedMessage  # the notice answers the latest one (its routing says where a reply goes)
    sent: list[datetime] = field(default_factory=list)
    more: asyncio.Event = field(default_factory=asyncio.Event)  # another miss came: wait for quiet again


class MissedMessages:
    """Marks messages missed and sends each conversation one notice. Owned by the AgentManager."""

    def __init__(self, ctx: "ServerContext", emit_outbound: EmitOutbound) -> None:
        self._ctx = ctx
        self._emit = emit_outbound
        self._groups: dict[str, _Group] = {}

    async def miss(self, msg: UnifiedMessage, inbound_pk: int | None, *, reason: str = MISSED,
                   agent: dict[str, Any] | None = None) -> None:
        """Mark the message's row failed (it is not run) and add it to its conversation's notice."""
        if inbound_pk is not None:
            # The row keeps what its turn had (a cut-off turn's tools, usage); its state says why it ended
            failed = {**(agent or {}), "status": FAILED, "current_step": None,
                      "error": {"code": reason, "message": _ERROR_WORDS[reason]}}
            await patch_message_metadata(self._ctx.workspace_path, inbound_pk, {"agent": failed})
        log.fineinfo(
            f"Message not answered ({reason}) — {comm_peer_label(msg, self._ctx)}",
            msg_id=msg.routing.id,
            age_s=round(age_s(msg)),
        )
        self._add(msg)

    def _add(self, msg: UnifiedMessage) -> None:
        key = str((msg.routing.metadata or {}).get(CHAT_CHANNEL_ID_METADATA_KEY) or msg.routing.sender_id)
        group = self._groups.get(key)
        if group is None:
            self._groups[key] = _Group(last=msg, sent=[msg.routing.timestamp])
            tasks.keep(self._notice_when_quiet(key), name=f"missed-notice-{key}")
            return
        group.sent.append(msg.routing.timestamp)
        if msg.routing.timestamp >= group.last.routing.timestamp:
            group.last = msg
        group.more.set()

    async def _notice_when_quiet(self, key: str) -> None:
        group = self._groups[key]
        while True:
            group.more.clear()
            try:
                await asyncio.wait_for(group.more.wait(), timeout=NOTICE_QUIET_S)
            except TimeoutError:
                break  # quiet: no more misses for this conversation
        self._groups.pop(key)
        try:
            await self._send_notice(group)
        except Exception as exc:
            # The rows are marked failed already: only the notice is lost
            log.error(
                f"❌ Missed-messages notice not sent — {comm_peer_label(group.last, self._ctx)}",
                missed=len(group.sent), error=str(exc), exc_info=True,
            )

    async def _send_notice(self, group: _Group) -> None:
        from .graph_event_subscriber import _build_reply_envelope

        words = notice_words(group.sent)
        reply = _build_reply_envelope(group.last, words, reply_id=f"reply-{uuid.uuid4()}")
        conversation = await asyncio.to_thread(
            resolve_chat_channel_from_metadata, self._ctx.workspace_path, group.last.routing.metadata,
        )
        # Kept in the conversation, so a device that reloads its history reads it too; not in Hiro's own history
        # (the missed messages never reached Hiro either)
        await save_message(
            self._ctx.workspace_path,
            external_id=reply.routing.id,
            channel_id=int(conversation.id),
            sender_type="agent",
            sender_id="server",
            content_type="text",
            body=words,
            # Waiting on its channel, and the message it answers, so its send line can send it again
            metadata={"notice": MISSED, "in_reply_to": group.last.routing.id,
                      **reply_delivery.waiting(group.last.routing.channel)},
        )
        await self._emit(reply)
        log.info(
            f"📭 Missed messages reported — {comm_peer_label(group.last, self._ctx)} · {len(group.sent)}",
            missed=len(group.sent),
            first_sent=utc_iso(min(group.sent)),
            last_sent=utc_iso(max(group.sent)),
        )

    async def sweep(self, started_at: datetime) -> None:
        """At start: the messages the last stop left unanswered are marked failed and reported, once. A turn whose
        answer had gone out (its memory step was cut off) is marked answered instead."""
        rows = await list_unfinished_inbound(
            self._ctx.workspace_path,
            since=utc_iso(started_at - SWEEP_LOOKBACK),
            before=utc_iso(started_at),
        )
        reported = answered = 0
        for row in rows:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            agent = metadata.get("agent") if isinstance(metadata.get("agent"), dict) else {}
            if agent.get("reply_id"):
                await patch_message_metadata(
                    self._ctx.workspace_path, int(row["id"]), {"agent": {**agent, "status": COMPLETED}},
                )
                answered += 1
                continue
            msg = _message_of(row)
            reason = INTERRUPTED if agent.get("status") == PROCESSING else MISSED
            if msg is None:
                # Kept before rows said where their answer goes: marked, with no one to tell
                await patch_message_metadata(self._ctx.workspace_path, int(row["id"]), {
                    "agent": {**agent, "status": FAILED, "current_step": None,
                              "error": {"code": reason, "message": _ERROR_WORDS[reason]}},
                })
                continue
            await self.miss(msg, int(row["id"]), reason=reason, agent=agent)
            reported += 1
        if rows:
            log.info(
                f"Messages the last stop left unanswered — {reported} reported, {answered} answered already",
                reported=reported, answered=answered, found=len(rows),
            )


def _message_of(row: dict[str, Any]) -> UnifiedMessage | None:
    """The inbound message a row was kept from, as far as a reply needs it: where it came from and its routing."""
    metadata = row.get("metadata")
    routing = metadata.get(ROUTING_KEY) if isinstance(metadata, dict) else None
    if not isinstance(routing, dict):
        return None
    sent = routing.get("sent_at") or row["created_at"]
    return UnifiedMessage(
        routing=MessageRouting(
            id=str(row["external_id"]),
            channel=str(routing.get("channel") or ""),
            direction="inbound",
            sender_id=str(routing.get("sender_id") or row["sender_id"]),
            timestamp=parse_iso8601_utc(str(sent)),
            metadata=dict(routing.get("metadata") or {}),
        ),
        content=[ContentItem(content_type=CONTENT_TYPE_TEXT, body=str(row.get("body") or ""))],
    )
