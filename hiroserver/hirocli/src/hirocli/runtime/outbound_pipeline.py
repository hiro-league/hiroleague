"""OutboundPipeline — one send line per channel, each with its own sender, that delivers messages to the OutboundSink.

The only writer is ``enqueue()`` (used by the CommunicationManager façade and by AgentManager via
``comm_manager.enqueue_outbound``). Each channel has its own line and sender (Ground B, phase 6): a stuck WhatsApp
holds only WhatsApp's replies, never a phone's tick or reply. ``run()`` keeps the senders. A line holds at most
``LINE_LIMIT`` jobs: past it a reply waits on its row and goes when the line has room again (the line then takes its
channel's waiting rows); any other frame is dropped. Full and room again are each logged once.

A reply with a delivery state on its row (Ground B, phase 6: ``domain/reply_delivery.py``) goes out only through here:
the line takes its row (waiting → handed over), hands it over as a call the plugin answers, and writes what came of
it (sent, unsure, refused, or waiting again). A row older than the answer window is expired instead. When a channel is
ready to send (signed in, or its outside service back), :meth:`take_waiting` puts a job on the same queue that takes
the channel's waiting rows, oldest first: a live reply and a waiting one take the same way out, so none is handed over
twice. That round is the story ``core.replies_sent_again`` ("3 replies sent again on WhatsApp"); none when nothing
waits. Every other frame (an event, a tick, a voice note) is written to the socket as before.

Asymmetry note: inbound is callback-driven (``InboundPipeline.receive`` is
called directly by ExtensionManager), so it has no worker. Symmetrising the
inbound side with its own queue+worker is left for a future PR — see
``docs/communication-manager-refactor.md`` §8.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk import message_story
from hiro_channel_sdk.constants import MESSAGE_TYPE_MESSAGE, WHATSAPP_CALL_SEND
from hiro_channel_sdk.log_scope_fields import unified_message_log_scope
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger, log_scope
from hiro_commons.logging_foundation import story
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_now

from ..domain import reply_delivery
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY
from ..domain.reply_delivery import DeliveryRow
from .comm_log import LOG_OUT, comm_extras, comm_kind, comm_peer_label
from .outbound_sink import NOT_CONNECTED, REFUSED, TAKEN, UNSURE

if TYPE_CHECKING:
    from .outbound_sink import OutboundSink
    from .server_context import ServerContext

log = Logger.get("OUTBOUND")

# A frame whose row was handed over already: neither handed over again nor written to the socket
_SKIP: Any = object()

# The jobs one channel's send line holds. Past it a reply waits on its row; the line takes it when it has room again,
# which is when half the line is free.
LINE_LIMIT = 200


def _answered(workspace_path: Any, external_id: str) -> UnifiedMessage | None:
    """The message a reply answers, as far as its reply's frame needs it (blocking); None when it isn't kept."""
    from ..domain.data_store import data_db_path, ensure_data_db
    from .missed_messages import _message_of

    if not external_id:
        return None
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM messages WHERE external_id = ? AND sender_type = 'user' ORDER BY id DESC "
                           "LIMIT 1", (external_id,)).fetchone()
    if row is None:
        return None
    values = dict(row)
    values["metadata"] = json.loads(values.get("metadata") or "{}")
    return _message_of(values)


async def _device_targets(ctx: ServerContext, msg: UnifiedMessage) -> list[str] | None:
    """The devices a frame for the devices channel goes to (Permissions phase 3), or None to send it as it is.

    A frame that names its device goes there. One that names none would reach every device through the gateway, so it
    goes to the connected devices of its conversation's person instead, and to no device when it names no
    conversation.
    """
    if msg.routing.channel != MANDATORY_CHANNEL_NAME or msg.routing.recipient_id:
        return None
    conversation = (msg.routing.metadata or {}).get(CHAT_CHANNEL_ID_METADATA_KEY)
    if not conversation:
        log.warning(f"⚠️ {LOG_OUT} Not sent — a frame for every device names no conversation", **comm_extras(msg))
        return []
    return await asyncio.to_thread(ctx.device_targeting.for_conversation, conversation)


@dataclass(frozen=True)
class TakeWaiting:
    """A job on a send line: take the channel's waiting replies (it is ready to send)."""

    channel: str


def _what_came_of(outcomes: list[str]) -> str:
    """A reply's state from its hand-overs' answers (one per device on the devices channel): sent when one took it;
    unsure when one may have; refused when every one refused it for good; else waiting again (nothing took it, the
    channel closed, or no device to hand it to)."""
    if TAKEN in outcomes:
        return reply_delivery.SENT
    if UNSURE in outcomes:
        return reply_delivery.UNSURE
    if outcomes and all(o == REFUSED for o in outcomes):
        return reply_delivery.REFUSED
    return reply_delivery.WAITING


class _Line:
    """One channel's send line: its jobs in order, and whether it is full (frames dropped since)."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.queue: asyncio.Queue[UnifiedMessage | TakeWaiting] = asyncio.Queue(maxsize=LINE_LIMIT)
        self.full = False
        self.dropped = 0


class OutboundPipeline:
    """One send line per channel, each drained in order by its own sender to the OutboundSink."""

    def __init__(self, ctx: ServerContext, sink: OutboundSink) -> None:
        self._ctx = ctx
        self._sink = sink
        self._lines: dict[str, _Line] = {}
        self._new_line = asyncio.Event()

    def _line(self, channel: str) -> _Line:
        """The channel's send line; its first frame makes it, and ``run`` starts its sender."""
        line = self._lines.get(channel)
        if line is None:
            line = self._lines[channel] = _Line(channel)
            self._new_line.set()
        return line

    def _put(self, line: _Line, job: UnifiedMessage | TakeWaiting) -> bool:
        """The job on its line; False when the line is full (said once, until it has room again)."""
        try:
            line.queue.put_nowait(job)
            return True
        except asyncio.QueueFull:
            line.dropped += 1
            if not line.full:
                line.full = True
                log.warning(f"⚠️ {LOG_OUT} The ({line.channel}) send line is full — replies wait on their rows, other "
                            "frames are dropped, until it has room", channel=line.channel, limit=LINE_LIMIT)
            return False

    def take_waiting(self, channel: str) -> None:
        """The channel is ready to send: its waiting replies go, through the line, after what is queued already. A
        full line takes them when it has room again."""
        self._put(self._line(channel), TakeWaiting(channel))

    async def join(self) -> None:
        """Until every line has sent what it holds (tests, and a stop that drains)."""
        seen = -1
        while seen != len(self._lines):
            seen = len(self._lines)
            for line in list(self._lines.values()):
                await line.queue.join()

    def _routing_tag(self, msg: UnifiedMessage) -> str:
        return f"{comm_peer_label(msg, self._ctx)} · {comm_kind(msg)}"

    async def enqueue(self, msg: UnifiedMessage) -> None:
        """Place a message on the outbound queue. Returns once enqueued."""
        (
            _out_device_id,
            _out_msg_id,
            _out_method,
            _out_text_preview,
            _out_traffic_class,
            _out_traffic_subclass,
        ) = unified_message_log_scope(msg, direction="outbound")
        with log_scope(
            device_id=_out_device_id,
            msg_id=_out_msg_id,
            method=_out_method,
            text_preview=_out_text_preview,
            traffic_class=_out_traffic_class,
            traffic_subclass=_out_traffic_subclass,
        ):
            # The queue breaks the story's context: the message carries the step that queued it (the agent's run, the
            # server's receive), and sending it is a step under that one.
            story.inject(msg.routing.metadata)
            if not self._put(self._line(msg.routing.channel), msg):
                return  # a reply waits on its row; the line takes it when it has room
            # Per-hop queue visibility is verbose; higher layers (e.g. Sent on
            # the channel) retain INFO for message-flow milestones. Use
            # fineinfo so default INFO logs stay readable.
            log.fineinfo(
                f"{LOG_OUT} Queued — {self._routing_tag(msg)}",
                **comm_extras(
                    msg,
                    channel=msg.routing.channel,
                    items=len(msg.content),
                ),
            )

    async def run(self) -> None:
        """Keep one sender per channel, started with the channel's first frame; stopping this stops them all. A
        single sender for every channel let a stuck WhatsApp hold every reply, tick and reminder for up to its send
        limit (Ground B, phase 6)."""
        started: set[str] = set()
        async with asyncio.TaskGroup() as senders:
            while True:
                for line in list(self._lines.values()):
                    if line.channel not in started:
                        started.add(line.channel)
                        senders.create_task(self._send_line(line), name=f"send-line-{line.channel}")
                await self._new_line.wait()
                self._new_line.clear()

    async def _send_line(self, line: _Line) -> None:
        """Drain one channel's line in order. One message that fails is logged and the next goes on: a failed send
        once ended the core's one sender for every channel, until a restart (Michel, Dec 3, 2026)."""
        while True:
            job = await line.queue.get()
            try:
                if isinstance(job, TakeWaiting):
                    await self._take_waiting(job.channel)
                else:
                    await self._dispatch(job)
            except Exception as exc:
                if isinstance(job, TakeWaiting):
                    log.error(f"❌ {LOG_OUT} The replies waiting for ({job.channel}) couldn't be taken; the next "
                              "sign-in tries again", channel=job.channel, error=str(exc), exc_info=True)
                else:
                    log.error(f"❌ {LOG_OUT} Not sent — the message failed; the next goes on",
                              **comm_extras(job, error=str(exc)), exc_info=True)
            finally:
                line.queue.task_done()
                self._room_again(line)

    def _room_again(self, line: _Line) -> None:
        """A full line with half its room free again takes its channel's waiting replies."""
        if not line.full or line.queue.qsize() > LINE_LIMIT // 2:
            return
        line.full = False
        log.info(f"{LOG_OUT} The ({line.channel}) send line has room again — its waiting replies go",
                 channel=line.channel, dropped=line.dropped)
        line.dropped = 0
        line.queue.put_nowait(TakeWaiting(line.channel))

    async def _dispatch(self, msg: UnifiedMessage) -> None:
        """Send one message to its channel: as it is, or one frame per device of its conversation's person."""
        # Re-open scope here: the queue hop breaks the asyncio task context.
        # Outbound direction: device_id is the recipient.
        # Events with ref_id (transcript, voiced) carry the original msg_id.
        (
            _out_device_id,
            _out_msg_id,
            _out_method,
            _out_text_preview,
            _out_traffic_class,
            _out_traffic_subclass,
        ) = unified_message_log_scope(msg, direction="outbound")
        with message_story.hop("server.send", msg.routing.metadata, _out_msg_id, area="OUTBOUND"), log_scope(
            device_id=_out_device_id,
            msg_id=_out_msg_id,
            method=_out_method,
            text_preview=_out_text_preview,
            traffic_class=_out_traffic_class,
            traffic_subclass=_out_traffic_subclass,
        ):
            try:
                targets = await _device_targets(self._ctx, msg)
            except Exception as exc:
                # One frame whose devices can't be read never stops the queue; it goes to no device
                log.error(f"❌ {LOG_OUT} Not sent — its devices couldn't be read", **comm_extras(msg, error=str(exc)),
                          exc_info=True)
                return

            row = await self._row_of(msg)
            if row is not None:
                await self._hand_over(row, msg, targets)
                return
            # See ``enqueue`` — same rationale: avoid duplicate INFO per hop.
            log.fineinfo(
                f"{LOG_OUT} Dispatching — {self._routing_tag(msg)}",
                **comm_extras(
                    msg,
                    channel=msg.routing.channel,
                    items=len(msg.content),
                ),
            )
            if targets is None:
                await self._send(msg, msg.model_dump(mode="json"))
                return
            # One frame per device of the conversation's person
            for device_id in targets:
                if device_id == msg.routing.sender_id:
                    continue  # a device's own message, mirrored: it has it already
                frame = msg.model_dump(mode="json")
                frame["routing"]["recipient_id"] = device_id
                await self._send(msg, frame)

    # -- a reply with a delivery state ------------------------------------------------------------------------------

    async def _row_of(self, msg: UnifiedMessage) -> DeliveryRow | None:
        """The waiting row a frame is the reply of, on this channel; None for any other frame."""
        if msg.message_type != MESSAGE_TYPE_MESSAGE or not msg.routing.id:
            return None
        row = await asyncio.to_thread(reply_delivery.by_external_id, self._ctx.workspace_path, msg.routing.id)
        if row is None or row.channel != msg.routing.channel:
            return None  # a reminder's app copy is not its WhatsApp copy's hand-over
        if row.state != reply_delivery.WAITING:
            log.info(f"{LOG_OUT} Not handed over again — the reply is {row.state}", **comm_extras(msg))
            return _SKIP
        return row

    def _answer_window(self) -> timedelta:
        prefs_runtime = getattr(self._ctx, "preferences", None)
        if prefs_runtime is not None:
            return timedelta(minutes=int(prefs_runtime.current.chat.answer_window_min))
        from ..domain.preferences import load_preferences

        return timedelta(minutes=int(load_preferences(self._ctx.workspace_path).chat.answer_window_min))

    async def _hand_over(self, row: DeliveryRow, msg: UnifiedMessage, targets: list[str] | None) -> str:
        """Take the row, hand its frame over (once per device on the devices channel), and write what came of it.
        Answers the row's state afterwards."""
        path = self._ctx.workspace_path
        if row is _SKIP:
            return ""
        if utc_now() - parse_iso8601_utc(row.created_at) > self._answer_window():
            if await asyncio.to_thread(reply_delivery.move, path, row.id, reply_delivery.EXPIRED,
                                       from_state=reply_delivery.WAITING):
                log.warning(f"⚠️ {LOG_OUT} Expired — the reply waited past the answer window; not sent",
                            **comm_extras(msg, saved_at=row.created_at))
            return reply_delivery.EXPIRED
        if not self._sink.channel_connected(row.channel):
            log.info(f"{LOG_OUT} Waits — the ({row.channel}) channel isn't connected; it goes when it signs in",
                     **comm_extras(msg))
            return reply_delivery.WAITING
        if not await asyncio.to_thread(reply_delivery.move, path, row.id, reply_delivery.HANDED_OVER,
                                       from_state=reply_delivery.WAITING):
            return ""  # another way took it first
        frames: list[dict[str, Any]] = []
        if targets is None:
            frames.append(msg.model_dump(mode="json"))
        for device_id in targets or []:
            if device_id == msg.routing.sender_id:
                continue
            frame = msg.model_dump(mode="json")
            frame["routing"]["recipient_id"] = device_id
            frames.append(frame)
        outcomes = [await self._sink.hand_over(row.channel, frame) for frame in frames]
        state = _what_came_of(outcomes)
        await asyncio.to_thread(reply_delivery.move, path, row.id, state)
        if state == reply_delivery.WAITING and not frames:
            log.info(f"{LOG_OUT} Waits — no device of the person is connected", **comm_extras(msg))
        elif state == reply_delivery.WAITING and NOT_CONNECTED not in outcomes:
            log.info(f"{LOG_OUT} Waits — the ({row.channel}) channel couldn't send it now", **comm_extras(msg))
        return state

    async def _take_waiting(self, channel: str) -> None:
        """The channel is ready: hand over its waiting replies, oldest first. A story of its own when any wait."""
        from . import stories

        rows = await asyncio.to_thread(reply_delivery.waiting_on, self._ctx.workspace_path, channel)
        if not rows:
            return
        with stories.started(stories.REPLIES_SENT_AGAIN, "server.resend", area="OUTBOUND", own=True,
                             title=f"{len(rows)} replies waiting for {channel}", channel=channel, waiting=len(rows)):
            sent = 0
            for row in rows:
                try:
                    state = await self._resend(row)
                except Exception:  # one reply that fails never stops the others
                    log.error(f"❌ {LOG_OUT} A waiting reply couldn't be sent again", channel=channel,
                              row_id=row.id, exc_info=True)
                    continue
                sent += state == reply_delivery.SENT
            title = f"{sent} replies sent again on {channel}" if sent else f"No reply sent again on {channel}"
            story.retitle(title)
            log.info(f"{LOG_OUT} {title} — {len(rows)} waited", channel=channel, sent=sent, waited=len(rows))

    async def _resend(self, row: DeliveryRow) -> str:
        """One waiting reply again: its frame built from the message it answers, or a WhatsApp copy to a number."""
        if row.to:
            return await self._resend_copy(row)
        answered = await asyncio.to_thread(_answered, self._ctx.workspace_path, row.in_reply_to)
        if answered is None:
            await asyncio.to_thread(reply_delivery.move, self._ctx.workspace_path, row.id, reply_delivery.EXPIRED,
                                    from_state=reply_delivery.WAITING)
            log.warning(f"⚠️ {LOG_OUT} A waiting reply names no message it answers: not sent", row_id=row.id)
            return reply_delivery.EXPIRED
        from .graph_event_subscriber import _build_reply_envelope

        msg = _build_reply_envelope(answered, row.body, row.external_id)
        targets = await _device_targets(self._ctx, msg)
        return await self._hand_over(row, msg, targets)

    async def _resend_copy(self, row: DeliveryRow) -> str:
        """A reminder's WhatsApp copy to a number: the channel's send call, answered once WhatsApp took it."""
        path = self._ctx.workspace_path
        if utc_now() - parse_iso8601_utc(row.created_at) > self._answer_window():
            await asyncio.to_thread(reply_delivery.move, path, row.id, reply_delivery.EXPIRED,
                                    from_state=reply_delivery.WAITING)
            return reply_delivery.EXPIRED
        call = getattr(self._sink, "call_channel", None)
        if call is None or not self._sink.channel_connected(row.channel):
            return reply_delivery.WAITING
        if not await asyncio.to_thread(reply_delivery.move, path, row.id, reply_delivery.HANDED_OVER,
                                       from_state=reply_delivery.WAITING):
            return ""
        from .extension_manager import ChannelCallError

        try:
            await call(row.channel, WHATSAPP_CALL_SEND, {"to": row.to, "text": row.body},
                       timeout=self._ctx_send_limit())
        except ChannelCallError as exc:
            state = reply_delivery.UNSURE if exc.reason in ("timeout", "internal_error") else reply_delivery.WAITING
            await asyncio.to_thread(reply_delivery.move, path, row.id, state)
            log.warning(f"⚠️ {LOG_OUT} A reminder's WhatsApp copy not sent again — it is {state}", row_id=row.id,
                        error=exc.reason)
            return state
        await asyncio.to_thread(reply_delivery.move, path, row.id, reply_delivery.SENT)
        await asyncio.to_thread(reply_delivery.add_place, path, row.id, "whatsapp")
        return reply_delivery.SENT

    def _ctx_send_limit(self) -> float:
        prefs_runtime = getattr(self._ctx, "preferences", None)
        return float(prefs_runtime.current.channels.send_time_limit_s) if prefs_runtime is not None else 30.0

    async def _send(self, msg: UnifiedMessage, frame: dict) -> None:
        """One frame to the sink: a frame that fails is logged, and its message's other frames still go."""
        try:
            await self._sink.send_to_channel(msg.routing.channel, frame)
        except Exception as exc:
            log.error(f"❌ {LOG_OUT} Not sent — a frame failed", **comm_extras(msg, error=str(exc)), exc_info=True)
