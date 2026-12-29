"""OutboundPipeline — one send line per channel, each with its own sender, that delivers messages to the OutboundSink.

The only writer of frames is ``enqueue()`` (used by the CommunicationManager façade and by AgentManager via
``comm_manager.enqueue_outbound``). Each channel has its own line and sender (Ground B, phase 6): a stuck WhatsApp
holds only WhatsApp's replies, never a phone's tick or reply. ``run()`` keeps the senders. A line holds at most
``LINE_LIMIT`` frames: past it a reply waits on its row and goes when the line has room again (its channel's outbox
then takes the waiting places); any other frame is dropped. Full and room again are each logged once.

Only a send line hands a person a message (Ground B, phase 10). A message the one way to speak saved has a place for
each way it goes out (``domain/reply_delivery.py``): the line takes a place (waiting → handed over), hands it over as
a call the channel answers, and writes what came of it (sent, unsure, refused, or waiting again with its next try). A
place past its trying time is expired instead, and one before its earliest time waits. A place of a kind that doesn't
wait ends refused when its channel can't take it now. Three things go out this way: a reply (its frame, built from the
message it answers), a copy in the device app's chat (a frame for each device of the person), and a WhatsApp copy to a
number (WhatsApp's send call). A reply comes as a frame on the line; the one way to speak hands its other places over
with :meth:`hand_place` and waits for the answer; the outbox (``runtime/outbox.py``) hands a channel's waiting places
over again with :meth:`resend_waiting`, oldest first, in the story ``core.outbox_round``. Every other frame (an event,
a tick, a voice note) is written to the socket as before.

Asymmetry note: inbound is callback-driven (``InboundPipeline.receive`` is
called directly by ExtensionManager), so it has no worker. Symmetrising the
inbound side with its own queue+worker is left for a future PR — see
``docs/communication-manager-refactor.md`` §8.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk import message_story
from hiro_channel_sdk.constants import (
    CONTENT_TYPE_LINK_CARD,
    MESSAGE_TYPE_MESSAGE,
    WHATSAPP_CALL_REACT,
    WHATSAPP_CALL_SEND,
    WHATSAPP_ERROR_NOT_CONNECTED,
)
from hiro_channel_sdk.log_scope_fields import unified_message_log_scope
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import switchboard, tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger, log_scope
from hiro_commons.logging_foundation import story
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_now

from ..domain import link_cards, reply_delivery
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, wire_chat_channel_id
from ..domain.reply_delivery import DeliveryRow
from ..domain.expression import EXPRESSION_KEY
from ..domain.said import SAID_KEY
from .comm_log import LOG_OUT, comm_extras, comm_kind, comm_peer_label
from .face_on_whatsapp import FaceOnWhatsApp
from .link_cards import LinkCards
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
class Handed:
    """What came of handing one place over: its state after the channel's first answer, and for a WhatsApp copy that
    didn't go, words for a person and WhatsApp's reason."""

    state: str
    error: str = ""
    reason: str = ""


def _what_came_of(outcomes: list[str]) -> str:
    """A place's state from its hand-overs' answers (one per device on the devices channel): sent when one took it;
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
        self.queue: asyncio.Queue[UnifiedMessage] = asyncio.Queue(maxsize=LINE_LIMIT)
        self.full = False
        self.dropped = 0


class OutboundPipeline:
    """One send line per channel, each drained in order by its own sender to the OutboundSink."""

    def __init__(self, ctx: ServerContext, sink: OutboundSink) -> None:
        self._ctx = ctx
        self._sink = sink
        self._lines: dict[str, _Line] = {}
        self._new_line = asyncio.Event()
        # Hiro's face after a WhatsApp message that carries a strong feeling (Hiro Row 1 - Body, phase 8)
        self._face = FaceOnWhatsApp(ctx, self._call_whatsapp)
        # The card of a message's link, and the WhatsApp messages that wait for theirs (Hiro Harness, "The web")
        self.cards = LinkCards(ctx, self.enqueue, self.hand_place)

    def _line(self, channel: str) -> _Line:
        """The channel's send line; its first frame makes it, and ``run`` starts its sender."""
        line = self._lines.get(channel)
        if line is None:
            line = self._lines[channel] = _Line(channel)
            self._new_line.set()
        return line

    def _put(self, line: _Line, job: UnifiedMessage) -> bool:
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

    def feeling_awaited(self, sending_id: str) -> None:
        """This WhatsApp message goes before its feeling is picked: its face waits for it."""
        self._face.awaits(sending_id)

    def feeling_picked(self, sending_id: str, expression: Mapping[str, Any] | None) -> None:
        """The feeling of a message that went, or goes, without it (None for none)."""
        self._face.picked(sending_id, expression)

    async def run(self) -> None:
        """Keep one sender per channel, started with the channel's first frame; stopping this stops them all. A
        single sender for every channel let a stuck WhatsApp hold every reply, tick and reminder for up to its send
        limit (Ground B, phase 6)."""
        started: set[str] = set()
        self._face.start()
        try:
            async with asyncio.TaskGroup() as senders:
                while True:
                    for line in list(self._lines.values()):
                        if line.channel not in started:
                            started.add(line.channel)
                            senders.create_task(self._send_line(line), name=f"send-line-{line.channel}")
                    await self._new_line.wait()
                    self._new_line.clear()
        finally:
            await self._face.stop()
            await self.cards.stop()

    async def _send_line(self, line: _Line) -> None:
        """Drain one channel's line in order. One message that fails is logged and the next goes on: a failed send
        once ended the core's one sender for every channel, until a restart (Michel, Dec 3, 2026)."""
        while True:
            job = await line.queue.get()
            try:
                await self._dispatch(job)
            except Exception as exc:
                log.error(f"❌ {LOG_OUT} Not sent — the message failed; the next goes on",
                          **comm_extras(job, error=str(exc)), exc_info=True)
            finally:
                line.queue.task_done()
                self._room_again(line)

    def _room_again(self, line: _Line) -> None:
        """A full line with half its room free again: its channel's outbox takes the waiting replies now."""
        if not line.full or line.queue.qsize() > LINE_LIMIT // 2:
            return
        line.full = False
        log.info(f"{LOG_OUT} The ({line.channel}) send line has room again — its waiting replies go",
                 channel=line.channel, dropped=line.dropped)
        line.dropped = 0
        tasks.keep(self._wake(line.channel, utc_now()), name=f"outbox-wake-{line.channel}")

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
                self.cards.on_its_line(msg.routing.id)
                await self._hand_over(row, msg, targets)
                return
            if msg.event is not None and msg.event.ref_id:
                await self.cards.go_before_its_voice(msg.event.ref_id, msg.routing.channel)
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

    # -- a message's places ----------------------------------------------------------------------------------------

    async def _row_of(self, msg: UnifiedMessage) -> DeliveryRow | None:
        """The place on this frame's channel of the message it is the reply of; None for any other frame."""
        if msg.message_type != MESSAGE_TYPE_MESSAGE or not msg.routing.id:
            return None
        row = await asyncio.to_thread(reply_delivery.by_external_id, self._ctx.workspace_path, msg.routing.id,
                                      msg.routing.channel)
        if row is None:
            return None
        if row.state != reply_delivery.WAITING:
            log.info(f"{LOG_OUT} Not handed over again — the reply is {row.state}", **comm_extras(msg))
            return _SKIP
        return row

    async def _wake(self, channel: str, at: Any) -> None:
        """The channel's outbox looks again at ``at`` (a place waits again, or a full line has room)."""
        from . import outbox

        await asyncio.to_thread(outbox.wake, self._ctx.workspace_path, channel, at)

    async def _take(self, row: DeliveryRow) -> str | None:
        """Take a waiting place before handing it over: answers its state when it doesn't go now (expired past its
        trying time, waiting before its earliest time or while its channel is away, "" when another took it first);
        None once it is taken (handed over)."""
        path, now = self._ctx.workspace_path, utc_now()
        if now >= row.until:
            if await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, reply_delivery.EXPIRED,
                                       from_state=reply_delivery.WAITING):
                log.warning(f"⚠️ {LOG_OUT} Expired — a message waited past its trying time; not sent",
                            channel=row.channel, msg_id=row.external_id, saved_at=row.created_at)
            return reply_delivery.EXPIRED
        if row.earliest is not None and now < row.earliest:
            await self._wake(row.channel, row.earliest)
            return reply_delivery.WAITING
        await self.cards.go_before(row)
        if not self._ready(row):
            log.info(f"{LOG_OUT} Waits — the ({row.channel}) channel isn't connected; it goes when it signs in",
                     channel=row.channel, msg_id=row.external_id)
            return await self._not_now(row, reply_delivery.WAITING)
        if not await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, reply_delivery.HANDED_OVER,
                                       from_state=reply_delivery.WAITING):
            return ""  # another way took it first
        return None

    def _ready(self, row: DeliveryRow) -> bool:
        if row.to and switchboard.mode("whatsapp") == switchboard.FAKE:
            return True  # a test environment's stand-in only logs it
        return self._sink.channel_connected(row.channel)

    async def _not_now(self, row: DeliveryRow, state: str) -> str:
        """A place that didn't go now: waiting again with its next try (its channel's outbox tries it then), or refused
        when its kind doesn't wait. Answers its state."""
        path = self._ctx.workspace_path
        froms = (reply_delivery.WAITING, reply_delivery.HANDED_OVER)
        if state != reply_delivery.WAITING:
            await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, state, from_state=froms)
            return state
        if not row.waits:
            await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, reply_delivery.REFUSED,
                                    from_state=froms)
            return reply_delivery.REFUSED  # this kind ends not sent: its asker hears so now
        from .scheduler import retry_wait

        next_try = utc_now() + retry_wait(row.failures + 1)
        await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, reply_delivery.WAITING,
                                from_state=froms, next_try=next_try)
        await self._wake(row.channel, next_try)
        return reply_delivery.WAITING

    async def _went(self, row: DeliveryRow) -> str:
        path = self._ctx.workspace_path
        await asyncio.to_thread(reply_delivery.move, path, row.id, row.channel, reply_delivery.SENT)
        await asyncio.to_thread(reply_delivery.add_place, path, row.id,
                                "app" if row.channel == MANDATORY_CHANNEL_NAME and not row.in_reply_to else row.channel)
        return reply_delivery.SENT

    async def _hand_over(self, row: DeliveryRow, msg: UnifiedMessage, targets: list[str] | None) -> str:
        """Take a place, hand its frame over (once per device on the devices channel), and write what came of it.
        Answers the place's state afterwards."""
        if row is _SKIP:
            return ""
        state = await self._take(row)
        if state is not None:
            return state
        msg = await self._with_card(row, msg)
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
        if state == reply_delivery.SENT:
            from .whatsapp_for_extensions import WHATSAPP_CHANNEL

            if row.channel == WHATSAPP_CHANNEL:
                # A reply goes to the chat it answers, which its frame names (the plugin's own reply target)
                chat = msg.routing.recipient_id or str(msg.routing.metadata.get("wa_chat_jid") or "")
                if chat:
                    self._face.after_sent(chat, row.expression, row.external_id)
            return await self._went(row)
        if state == reply_delivery.WAITING and not frames:
            log.info(f"{LOG_OUT} Waits — no device of the person is connected", **comm_extras(msg))
        elif state == reply_delivery.WAITING and NOT_CONNECTED not in outcomes:
            log.info(f"{LOG_OUT} Waits — the ({row.channel}) channel couldn't send it now", **comm_extras(msg))
        return await self._not_now(row, state)

    async def _with_card(self, row: DeliveryRow, msg: UnifiedMessage) -> UnifiedMessage:
        """The frame with the card its message has by now: on WhatsApp the one its place waited for, picture and all;
        for a device that was away, the one made meanwhile, whose picture it fetches."""
        path = self._ctx.workspace_path
        if row.channel == MANDATORY_CHANNEL_NAME:
            piece = await self._card_of(row, link_cards.content_of, path, row.id, row.external_id)
        else:
            inside = await self._card_of(row, link_cards.with_picture, path, row.id)
            piece = {"content_type": CONTENT_TYPE_LINK_CARD, "body": inside["url"], "metadata": inside} if inside else None
        if piece is None:
            return msg
        return msg.model_copy(update={"content": [*msg.content, ContentItem(**piece)]})

    async def _card_of(self, row: DeliveryRow, read: Callable[..., dict[str, Any] | None],
                       *what: Any) -> dict[str, Any] | None:
        try:
            return await asyncio.to_thread(read, *what)
        except Exception:  # the message is handed over already: it goes without its card, and never stays there; logged
            log.error(f"❌ {LOG_OUT} A link's card couldn't be read — its message goes without it",
                      msg_id=row.external_id, exc_info=True)
            return None

    async def hand_place(self, row_id: int, channel: str, *,
                         media: Mapping[str, Any] | None = None) -> Handed:
        """Hand one place of a saved message over now and answer what came of it (the one way to speak waits for each
        place's first answer). ``media`` is a WhatsApp copy's picture or voice note."""
        row = await asyncio.to_thread(reply_delivery.place_of, self._ctx.workspace_path, row_id, channel)
        if row is None:
            raise ValueError(f"Message {row_id} has no place on {channel!r}")
        if row.state != reply_delivery.WAITING:
            return Handed(row.state)
        return await self._hand(row, media=media)

    async def _hand(self, row: DeliveryRow, *, media: Mapping[str, Any] | None = None) -> Handed:
        """One place, by what it is: a WhatsApp copy to a number, a reply, or a copy in the device app's chat."""
        if row.to:
            return await self._hand_copy(row, media)
        if row.in_reply_to:
            answered = await asyncio.to_thread(_answered, self._ctx.workspace_path, row.in_reply_to)
            if answered is None:
                await asyncio.to_thread(reply_delivery.move, self._ctx.workspace_path, row.id, row.channel,
                                        reply_delivery.EXPIRED, from_state=reply_delivery.WAITING)
                log.warning(f"⚠️ {LOG_OUT} A waiting reply names no message it answers: not sent", row_id=row.id)
                return Handed(reply_delivery.EXPIRED)
            from .graph_event_subscriber import _build_reply_envelope

            msg = _build_reply_envelope(answered, row.words, row.external_id, row.expression, row.reply_to)
        else:
            msg = _app_frame(row.external_id, row.channel_id, row.words, row.said, row.expression)
        return Handed(await self._hand_over(row, msg, await _device_targets(self._ctx, msg)))

    async def _hand_copy(self, row: DeliveryRow, media: Mapping[str, Any] | None) -> Handed:
        """A WhatsApp copy to a number: WhatsApp's send call, answered once WhatsApp took it."""
        state = await self._take(row)
        if state in (reply_delivery.WAITING, reply_delivery.REFUSED) and not self._ready(row):
            return Handed(state, "WhatsApp isn't running in HiroLeague", "not_running")  # its asker hears why
        if state is not None:
            return Handed(state)
        if not media:  # a picture or a voice note carries no card
            card = await self._card_of(row, link_cards.with_picture, self._ctx.workspace_path, row.id)
            media = {"card": card} if card is not None else None
        handed = await self._call_whatsapp(row.to, row.words, row.external_id, media)
        if handed.state == reply_delivery.SENT:
            self._face.after_sent(row.to, row.expression, row.external_id)
            return Handed(await self._went(row))
        return Handed(await self._not_now(row, handed.state), handed.error, handed.reason)

    async def send_once(self, channel: str, *, sending_id: str, words: str, to: str = "",
                        conversation_id: int | None = None, said: Mapping[str, Any] | None = None,
                        media: Mapping[str, Any] | None = None,
                        expression: Mapping[str, Any] | None = None) -> Handed:
        """A message with no row to keep its state (a number nobody in the family list has, or one whose keep
        failed): handed over once, never again."""
        if to:
            return await self._call_whatsapp(to, words, sending_id, media)
        if conversation_id is None:
            return Handed(reply_delivery.REFUSED, "It names no conversation")
        msg = _app_frame(sending_id, conversation_id, words, said or {}, expression)
        targets = await _device_targets(self._ctx, msg)
        outcomes = []
        for device_id in targets or []:
            frame = msg.model_dump(mode="json")
            frame["routing"]["recipient_id"] = device_id
            outcomes.append(await self._sink.hand_over(channel, frame))
        return Handed(_what_came_of(outcomes))

    async def _call_whatsapp(self, to: str, words: str, sending_id: str,
                             media: Mapping[str, Any] | None) -> Handed:
        """One WhatsApp send: sent, waiting (WhatsApp isn't running or connected now) or unsure (it may have arrived:
        never sent again), with words for a person when it wasn't sent. A test environment's stand-in only logs it."""
        from .extension_manager import ChannelCallError
        from .whatsapp_for_extensions import SEND_TIMEOUT_S, WHATSAPP_CHANNEL

        sent_media = {k: v for k, v in (media or {}).items() if k != "transcript"}
        kind = ("picture" if "image_b64" in sent_media else "voice" if "voice_b64" in sent_media
                else "text with a link's card" if "card" in sent_media else "text")
        if switchboard.mode("whatsapp") == switchboard.FAKE:
            log.info(f"{LOG_OUT} WhatsApp is a stand-in here — the message is only logged", sending_id=sending_id,
                     chars=len(words), kind=kind)
            return Handed(reply_delivery.SENT)
        call = getattr(self._sink, "call_channel", None)
        try:
            if call is None:
                raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
            await call(WHATSAPP_CHANNEL, WHATSAPP_CALL_SEND, {"to": to, "text": words, "message_id": sending_id, **sent_media},
                       timeout=SEND_TIMEOUT_S)
        except ChannelCallError as exc:
            reason = "WhatsApp isn't running in HiroLeague" if exc.reason == "not_running" else str(exc)
            if exc.reason in ("not_running", WHATSAPP_ERROR_NOT_CONNECTED):
                log.info(f"{LOG_OUT} A WhatsApp copy isn't sent now — WhatsApp isn't connected", error=exc.reason,
                         sending_id=sending_id)
                return Handed(reply_delivery.WAITING, reason, exc.reason)
            # A send that timed out or failed in WhatsApp may have arrived: never sent again
            log.warning(f"⚠️ {LOG_OUT} A WhatsApp copy not sent — not sent again, since it may have arrived",
                        error=str(exc), sending_id=sending_id)
            return Handed(reply_delivery.UNSURE, reason, exc.reason)
        log.info(f"{LOG_OUT} Sent on WhatsApp", sending_id=sending_id, chars=len(words), kind=kind)
        return Handed(reply_delivery.SENT)

    async def react(self, to: str, message_id: str, emoji: str) -> bool:
        """Hiro's emoji on a person's WhatsApp message (``message_id``, as the core names it); whether it went. One that
        doesn't is said here and never tried again: by then the talk has moved on. A test environment's stand-in only
        logs it."""
        from .extension_manager import ChannelCallError
        from .whatsapp_for_extensions import SEND_TIMEOUT_S, WHATSAPP_CHANNEL

        mode = switchboard.mode("whatsapp")
        if mode != switchboard.REAL:
            log.info(f"{LOG_OUT} WhatsApp is {mode} here — Hiro's emoji is only logged", msg_id=message_id, emoji=emoji)
            return mode == switchboard.FAKE
        call = getattr(self._sink, "call_channel", None)
        try:
            if call is None:
                raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
            await call(WHATSAPP_CHANNEL, WHATSAPP_CALL_REACT, {"to": to, "message_id": message_id, "emoji": emoji},
                       timeout=SEND_TIMEOUT_S)
        except ChannelCallError as exc:
            log.warning(f"⚠️ {LOG_OUT} Hiro's emoji isn't on WhatsApp — it shows in the chat only", error=str(exc),
                        reason=exc.reason, msg_id=message_id)
            return False
        log.info(f"{LOG_OUT} Hiro's emoji went on WhatsApp", msg_id=message_id, emoji=emoji)
        return True

    async def resend_waiting(self, channel: str) -> int:
        """The outbox's round: hand over the channel's waiting places that are due, oldest first, as a story of its
        own when any are due. Answers how many still wait."""
        from . import stories

        path = self._ctx.workspace_path
        rows = await asyncio.to_thread(reply_delivery.waiting_on, path, channel, due_by=utc_now())
        if not rows:
            return 0
        with stories.started(stories.OUTBOX_ROUND, "server.resend", area="OUTBOUND", own=True,
                             title=f"{len(rows)} messages waiting for {channel}", channel=channel, waiting=len(rows)):
            came: dict[str, int] = {}
            for row in rows:
                try:
                    state = (await self._hand(row)).state
                except Exception:  # one place that fails never stops the others
                    log.error(f"❌ {LOG_OUT} A waiting message couldn't be sent again", channel=channel,
                              row_id=row.id, exc_info=True)
                    continue
                came[state or "taken already"] = came.get(state or "taken already", 0) + 1
            sent = came.get(reply_delivery.SENT, 0)
            rest = ", ".join(f"{n} {state.replace('_', ' ')}" for state, n in sorted(came.items())
                             if state != reply_delivery.SENT)
            title = f"{sent} messages sent again on {channel}" + (f", {rest}" if rest else "")
            story.retitle(title)
            log.info(f"{LOG_OUT} {title} — {len(rows)} were due", channel=channel, sent=sent, due=len(rows))
        return came.get(reply_delivery.WAITING, 0)

    async def _send(self, msg: UnifiedMessage, frame: dict) -> None:
        """One frame to the sink: a frame that fails is logged, and its message's other frames still go."""
        try:
            await self._sink.send_to_channel(msg.routing.channel, frame)
        except Exception as exc:
            log.error(f"❌ {LOG_OUT} Not sent — a frame failed", **comm_extras(msg, error=str(exc)), exc_info=True)


def _app_frame(sending_id: str, conversation_id: int, words: str, said: Mapping[str, Any],
               expression: Mapping[str, Any] | None = None) -> UnifiedMessage:
    """A message for the device app's chat: a frame for the conversation's person (the line finds their devices),
    with the feeling it carries when it has one (Hiro Row 1 - Body)."""
    metadata: dict[str, Any] = {CHAT_CHANNEL_ID_METADATA_KEY: wire_chat_channel_id(conversation_id),
                                SAID_KEY: dict(said)}
    if expression:
        metadata[EXPRESSION_KEY] = dict(expression)
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_MESSAGE,
        routing=MessageRouting(id=sending_id, channel=MANDATORY_CHANNEL_NAME, direction="outbound", sender_id="server",
                               metadata=metadata),
        content=[ContentItem(content_type="text", body=words)],
    )
