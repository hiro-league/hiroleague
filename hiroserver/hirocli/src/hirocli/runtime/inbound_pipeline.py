"""InboundPipeline — validate → permission → dispatch by message_type.

The extension manager's chat handler lands here. ``receive()`` returns
immediately in all cases:

  - ``message`` → saves it, emits the immediate ``message.received`` ack, then
    hands it to the event hub as a person's message, which routes it to a conversation turn. One the database was
    too busy to take in or to save is answered "not kept yet": its channel hands it again.
  - ``request`` → dispatched to ``RequestHandler.handle`` in a background task;
    the returned response is enqueued by the task wrapper.
  - ``event``   → dispatched to ``EventHandler.handle`` in a background task.
  - unknown     → routing-error response is enqueued and the message is dropped.

The pipeline owns no message-flow state; once the message is kept, the agent
graph + outbound subscribers own all later work.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from hiro_channel_sdk import message_story
from hiro_channel_sdk.constants import (
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
    MESSAGE_TYPE_REQUEST,
    MESSAGE_TYPE_STREAM,
)
from hiro_channel_sdk.log_scope_fields import unified_message_log_scope
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger, log_scope
from hiro_commons.sqlite import busy

from ..domain.message_marks import REPLY_TO_KEY, answered_to
from ..domain.message_store import persist_inbound
from .chat_writer import PERSON_ID_METADATA_KEY, NotAllowed, conversation_for, stamp, writer_of
from . import never_ran
from .comm_log import LOG_IN, comm_extras, comm_kind, comm_peer_label
from .envelope_factory import EnvelopeFactory
from .event_hub import PERSON_MESSAGE, EventHub
from .missed_messages import within_window
from .request_handler import CALLER_DEVICE


def _about(msg: UnifiedMessage) -> str:
    """A message's first words, in quotes, for the Events page; what it holds when it has no words."""
    from ..domain.mind_records import first_words

    words = first_words(" ".join(str(c.body or "") for c in msg.content or [] if c.content_type == "text"))
    if words:
        return f'"{words}"'
    kinds = sorted({str(c.content_type) for c in msg.content or []})
    return f"A message with no words ({', '.join(kinds)})" if kinds else "A message with no words"

if TYPE_CHECKING:
    from .event_handler import EventHandler
    from .request_handler import RequestHandler
    from .server_context import ServerContext


log = Logger.get("INBOUND")


# What saving a message gives when a message with its id is kept already (_keep)
_ALREADY_KEPT = object()
# Messages saved at once, across every sender's lane (Ground B, phase 6): the lanes run side by side, and data.db has
# one writer at a time.
SAVING_AT_ONCE = 4
EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]


def _admit(workspace_path: Path, msg: UnifiedMessage, person_id: str | None) -> None:
    """Who wrote a chat ``message``, whether they may talk, and its conversation (Permissions phase 3): raises
    :class:`NotAllowed` before anything is kept or acknowledged. Requests and events pass: a device's requests are
    checked per method (request_methods.py)."""
    if msg.message_type != MESSAGE_TYPE_MESSAGE:
        return
    writer = writer_of(workspace_path, msg, person_id=person_id)
    conversation = conversation_for(workspace_path, msg, writer)
    stamp(msg, writer, conversation)
    _read_reply_to(workspace_path, msg, int(conversation.id))


def _read_reply_to(workspace_path: Path, msg: UnifiedMessage, conversation_id: int) -> None:
    """The message this one replies to, written on it as the conversation has it, over what its sender gave: nobody
    quotes a message of another conversation, or words nobody wrote in this one. One WhatsApp quotes that the
    conversation doesn't hold (from before Hiro) keeps WhatsApp's own copy of its words."""
    given = msg.routing.metadata.pop(REPLY_TO_KEY, None)
    if not given:
        return
    to = answered_to(workspace_path, conversation_id, given,
                     channel_words=msg.routing.channel != MANDATORY_CHANNEL_NAME)
    if to is None:
        log.info(f"{LOG_IN} The message it replies to isn't in the conversation — kept with no quote",
                 msg_id=msg.routing.id, channel=msg.routing.channel)
        return
    msg.routing.metadata[REPLY_TO_KEY] = to


def _hands_again(msg: UnifiedMessage) -> bool:
    """Whether the message's channel offers it again when its tick says "not kept": a channel that holds its messages
    does (WhatsApp). A phone takes any tick as delivered and sends again only a message that got none; the admin's and
    the command line's messages come on the phones' channel too."""
    return msg.routing.channel != MANDATORY_CHANNEL_NAME


class InboundPipeline:
    """Routes inbound UnifiedMessages by ``message_type``."""

    def __init__(
        self,
        ctx: "ServerContext",
        hub: EventHub,
        emit_outbound: EmitOutbound,
        request_handler: "RequestHandler | None" = None,
        event_handler: "EventHandler | None" = None,
    ) -> None:
        self._ctx = ctx
        self._hub = hub
        self._emit = emit_outbound
        self._request_handler = request_handler
        self._event_handler = event_handler
        self._saving = asyncio.Semaphore(SAVING_AT_ONCE)

    def _routing_tag(self, msg: UnifiedMessage) -> str:
        return f"{comm_peer_label(msg, self._ctx)} · {comm_kind(msg)}"

    async def receive(
        self,
        data: dict[str, Any],
        *,
        person_id: str | None = None,
    ) -> bool:
        """Validate the raw dict, check who wrote it, and dispatch by type. Answers whether it was taken in: False for
        one dropped, refused or answered "not kept yet", so an in-process sender never says "sent" for it.

        A chat ``message`` is in the database when this returns, so an in-process sender's next read sees it.
        ``person_id`` is the writer an in-process sender hands in (the admin's signed-in person; "" for the owner,
        the command line's).
        """
        try:
            msg = UnifiedMessage.model_validate(data)
        except Exception as exc:
            log.warning(f"⚠️ {LOG_IN} Dropping malformed message", error=str(exc))
            return False

        try:
            # Off the loop: it reads the family list and the conversations, and may make a person's first one
            await asyncio.to_thread(_admit, self._ctx.workspace_path, msg, person_id)
        except NotAllowed as exc:
            # A stranger, or someone who may not talk: nothing is kept, acknowledged or answered
            log.info(
                f"{LOG_IN} Message dropped — {exc.reason} · {self._routing_tag(msg)}",
                **comm_extras(msg, channel=msg.routing.channel),
            )
            return False
        except Exception as exc:
            if busy(exc):
                # A busy database passes: the message is never dropped for it. It was, with no tick, so WhatsApp held
                # it until its next sign-in and the admin was told "sent" (the lab's Windows 11, December 10, 2026).
                again = "its channel hands it again" if _hands_again(msg) else "its sender sends it again"
                log.warning(
                    f"⚠️ {LOG_IN} The database was busy past its wait — the message isn't kept yet, {again}"
                    f" · {self._routing_tag(msg)}",
                    **comm_extras(msg, channel=msg.routing.channel, error=str(exc)),
                )
                await self._not_kept_yet(msg)
                return False
            # Without a writer and a conversation the message can't be threaded or kept
            log.error(
                f"❌ {LOG_IN} Could not tell who wrote the message — dropping",
                **comm_extras(msg, channel=msg.routing.channel, error=str(exc)),
                exc_info=True,
            )
            return False

        (
            _dev, _mid, _meth, _pv, _tc, _tsc,
        ) = unified_message_log_scope(msg, direction="inbound")
        with log_scope(
            device_id=_dev, msg_id=_mid, method=_meth,
            text_preview=_pv, traffic_class=_tc, traffic_subclass=_tsc,
        ):
            return await self._dispatch(msg)

    async def _not_kept_yet(self, msg: UnifiedMessage) -> None:
        """The tick that says a chat message isn't kept, as its sender's full lane answers
        (``extension_manager._not_kept_yet``): a channel that holds its messages hands it again. A phone gets none."""
        if _hands_again(msg):
            await self._emit(EnvelopeFactory.ack_event(msg, answering=False, kept=False))

    async def _dispatch(self, msg: UnifiedMessage) -> bool:
        match msg.message_type:
            case _ if msg.message_type == MESSAGE_TYPE_MESSAGE:
                # Kept first, then the tick: the tick meant "delivered" while the row was written only at the turn's
                # ingest, so a turn that failed or a restart in between lost a message the device showed delivered
                # (the architecture review of December 1, 2026). The tick still comes before the graph starts.
                async with self._saving:
                    inbound_pk = await self._keep(msg)
                if inbound_pk is None and _hands_again(msg):
                    # Its channel hands it again, and that copy is kept and answered. This one was answered too: two
                    # turns for one message, two replies and two paid turns (found on December 10, 2026).
                    await self._not_kept_yet(msg)
                    return False
                # The tick says whether Hiro will answer (one sent too long ago is kept and reported as missed) and
                # whether the message is kept (Ground B, phase 6: WhatsApp offers one not kept again)
                answering = within_window(msg, self._answer_window_min())
                await self._emit(EnvelopeFactory.ack_event(msg, answering=answering, kept=inbound_pk is not None))
                log.fineinfo(
                    f"{LOG_IN} message acked — {self._routing_tag(msg)}",
                    **comm_extras(msg, channel=msg.routing.channel),
                )
                if inbound_pk is _ALREADY_KEPT:
                    return True  # its tick again (the sender wasn't sure it arrived), never a second turn
                # Hiro Row 1 - Mind A, phase 3: the message reaches its turn through the event hub, as every event will.
                # The hand-over is a hop of the message's own story: a message the admin or the command line wrote
                # comes in no story, and the hub's line would have started one of its own.
                try:
                    with message_story.hop("hub.route", msg.routing.metadata, msg.routing.id, area="HUB",
                                           level=logging.DEBUG, line=False):
                        await self._hub.receive(PERSON_MESSAGE.event(
                            for_person=str(msg.routing.metadata.get(PERSON_ID_METADATA_KEY) or ""),
                            sending_id=msg.routing.id,
                            carries={"message": msg, "inbound_pk": inbound_pk, "about": _about(msg)},
                        ))
                except Exception:
                    # Ground B, phase 6: an error in the hub after the tick left the person in silence
                    log.error(f"❌ {LOG_IN} The message couldn't reach its turn — the person is told",
                              **comm_extras(msg), exc_info=True)
                    row = inbound_pk if isinstance(inbound_pk, int) else None
                    await never_ran.answer(self._ctx, self._emit, msg, row, never_ran.TURN_FAILED)
                return True

            case _ if msg.message_type == MESSAGE_TYPE_REQUEST:
                await self._dispatch_request(msg)

            case _ if msg.message_type == MESSAGE_TYPE_STREAM:
                log.info(
                    f"{LOG_IN} stream frame ignored (download-only) — {self._routing_tag(msg)}",
                    **comm_extras(msg),
                )

            case _ if msg.message_type == MESSAGE_TYPE_EVENT:
                await self._dispatch_event(msg)

            case _:
                log.warning(
                    f"⚠️ {LOG_IN} Unknown message_type, dropping — {self._routing_tag(msg)}",
                    **comm_extras(msg, message_type=msg.message_type),
                )
                await self._emit(
                    EnvelopeFactory.routing_error_response(
                        msg, f"Unknown message_type: {msg.message_type}",
                    )
                )
                return False
        return True

    def _answer_window_min(self) -> int:
        prefs_runtime = getattr(self._ctx, "preferences", None)
        if prefs_runtime is not None:
            return int(prefs_runtime.current.chat.answer_window_min)
        from ..domain.preferences import load_preferences

        return int(load_preferences(self._ctx.workspace_path).chat.answer_window_min)

    async def _keep(self, msg: UnifiedMessage) -> int | None | object:
        """Save a chat message and its voice files: its row's id; ``_ALREADY_KEPT`` when a message with its id is kept
        already; None when it could not be saved. A message that could not be saved is answered once: its channel
        hands it again and that copy is answered, or, from a phone (which doesn't), it is answered now."""
        comes = "its channel hands it again" if _hands_again(msg) else "answering it anyway"
        try:
            return await persist_inbound(self._ctx.workspace_path, msg)
        except sqlite3.IntegrityError as exc:
            if "external_id" not in str(exc):
                log.error(
                    f"❌ {LOG_IN} Could not save the message — {comes} · {self._routing_tag(msg)}",
                    **comm_extras(msg, channel=msg.routing.channel, error=str(exc)),
                    exc_info=True,
                )
                return None
            # The same id again: a device resends a message it isn't sure arrived, and WhatsApp may hand one over
            # twice after a reconnect. The first copy is kept and answered; this one only gets its tick (it was
            # answered a second time, a second paid turn).
            log.info(
                f"{LOG_IN} Message already kept (same id) — its tick again, no second answer · {self._routing_tag(msg)}",
                **comm_extras(msg, channel=msg.routing.channel),
            )
            return _ALREADY_KEPT
        except Exception as exc:
            log.error(
                f"❌ {LOG_IN} Could not save the message — {comes} · {self._routing_tag(msg)}",
                **comm_extras(msg, channel=msg.routing.channel, error=str(exc)),
                exc_info=True,
            )
            return None

    async def _dispatch_request(self, msg: UnifiedMessage) -> None:
        if self._request_handler is None:
            log.warning(
                f"⚠️ {LOG_IN} No RequestHandler, dropping — {self._routing_tag(msg)}",
                **comm_extras(msg),
            )
            return

        tasks.keep(
            self._safe_handle_request(msg),
            name=f"request-{msg.routing.id}",
        )

    async def _safe_handle_request(self, msg: UnifiedMessage) -> None:
        try:
            # A request through a channel is a phone's (the devices plugin): named here, never by default
            response = await self._request_handler.handle(msg, emit_outbound=self._emit, caller=CALLER_DEVICE)
            if response is not None:
                await self._emit(response)
        except Exception as exc:
            log.error(
                f"❌ {LOG_IN} RequestHandler failed — {self._routing_tag(msg)}",
                **comm_extras(msg, error=str(exc)),
                exc_info=True,
            )

    async def _dispatch_event(self, msg: UnifiedMessage) -> None:
        if self._event_handler is None:
            log.info(
                f"{LOG_IN} Event dropped (no EventHandler) — {self._routing_tag(msg)}",
                event_type=msg.event.type if msg.event else None,
            )
            return

        tasks.keep(
            self._safe_handle_event(msg),
            name=f"event-{msg.routing.id}",
        )

    async def _safe_handle_event(self, msg: UnifiedMessage) -> None:
        try:
            await self._event_handler.handle(msg)
        except Exception as exc:
            log.error(
                f"❌ {LOG_IN} EventHandler failed — {self._routing_tag(msg)}",
                **comm_extras(msg, error=str(exc)),
                exc_info=True,
            )
