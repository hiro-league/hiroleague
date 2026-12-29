"""EnvelopeFactory — central place to build server-originated UnifiedMessages.

Removes hand-rolled ``MessageRouting(direction="outbound", sender_id="server", …)``
boilerplate from every site that emits a reply, ack, or event. All envelopes
preserve the originating message's channel + metadata so the channel plugin
can route them back to the right device/conversation.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from hiro_channel_sdk.constants import (
    CONTENT_TYPE_FILE,
    CONTENT_TYPE_JSON,
    EVENT_DATA_ANSWERING,
    EVENT_DATA_KEPT,
    EVENT_DATA_EMOJIS,
    EVENT_TYPE_MESSAGE_CONTENT_ADDED,
    EVENT_TYPE_MESSAGE_EMOJIS,
    EVENT_TYPE_MESSAGE_RECEIVED,
    EVENT_TYPE_RESOURCE_CHANGED,
    EVENT_TYPE_MESSAGE_TRANSCRIBED,
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
    MESSAGE_TYPE_RESPONSE,
    MESSAGE_TYPE_STREAM,
)
from hiro_channel_sdk.log_scope_fields import (
    METADATA_LOG_RPC_METHOD,
    METADATA_LOG_TEXT_PREVIEW,
    METADATA_LOG_TRAFFIC_CLASS,
    METADATA_LOG_TRAFFIC_SUBCLASS,
    TRAFFIC_CLASS_OUTBOUND_BROADCAST,
    TRAFFIC_CLASS_OUTBOUND_LIFECYCLE,
    TRAFFIC_CLASS_OUTBOUND_RESPONSE,
    TRAFFIC_CLASS_STREAM_CHUNK,
    log_preview_snippet,
    message_text_preview_from_content,
)
from hiro_channel_sdk.models import (
    ContentItem,
    EventPayload,
    MessageRouting,
    UnifiedMessage,
)
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME

from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, wire_chat_channel_id


_SERVER_SENDER_ID = "server"


def _merge_rpc_method_into_metadata(origin: UnifiedMessage, base_meta: dict[str, Any]) -> dict[str, Any]:
    """Copy ``base_meta`` and set ``METADATA_LOG_RPC_METHOD`` from JSON-RPC body when present."""
    out = dict(base_meta)
    for item in origin.content:
        if item.content_type == CONTENT_TYPE_JSON:
            try:
                req_body = json.loads(item.body)
                meth = req_body.get("method")
                if isinstance(meth, str) and meth.strip():
                    out[METADATA_LOG_RPC_METHOD] = meth.strip()
            except (json.JSONDecodeError, AttributeError, TypeError):
                pass
            break
    return out


def _outbound_routing(origin: UnifiedMessage) -> MessageRouting:
    """Build outbound routing that mirrors an inbound message back to its sender."""
    return MessageRouting(
        channel=origin.routing.channel,
        direction="outbound",
        sender_id=_SERVER_SENDER_ID,
        recipient_id=origin.routing.sender_id,
        metadata=origin.routing.metadata,
    )


def _direct_outbound_routing(
    *,
    channel: str,
    recipient_id: str,
    metadata: dict[str, Any] | None = None,
) -> MessageRouting:
    """Build outbound routing when there is no originating inbound message."""
    return MessageRouting(
        channel=channel,
        direction="outbound",
        sender_id=_SERVER_SENDER_ID,
        recipient_id=recipient_id,
        metadata=dict(metadata or {}),
    )


class EnvelopeFactory:
    """Builders for the server-originated UnifiedMessage shapes used by the runtime."""

    @staticmethod
    def ack_event(origin: UnifiedMessage, *, answering: bool = True, kept: bool = True) -> UnifiedMessage:
        """A ``message.received`` event acknowledging an inbound ``message``; ``answering`` says whether Hiro will
        answer it (a message sent too long ago is kept and reported as missed), ``kept`` whether the core kept it
        (Ground B, phase 6: a channel that holds its messages offers one not kept again)."""
        # Carry text / transcript preview on routing.metadata so outbound log_scope matches the user-visible message.
        _ack_meta = dict(origin.routing.metadata or {})
        _pv_ack = message_text_preview_from_content(origin)
        if _pv_ack:
            _ack_meta[METADATA_LOG_TEXT_PREVIEW] = _pv_ack
        _ack_meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_LIFECYCLE
        _ack_meta[METADATA_LOG_TRAFFIC_SUBCLASS] = EVENT_TYPE_MESSAGE_RECEIVED

        return UnifiedMessage(
            message_type=MESSAGE_TYPE_EVENT,
            routing=MessageRouting(
                channel=origin.routing.channel,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                recipient_id=origin.routing.sender_id,
                metadata=_ack_meta,
            ),
            event=EventPayload(
                type=EVENT_TYPE_MESSAGE_RECEIVED,
                ref_id=origin.routing.id,
                data={EVENT_DATA_ANSWERING: answering, EVENT_DATA_KEPT: kept},
            ),
        )

    @staticmethod
    def transcript_event(origin: UnifiedMessage, transcript: str) -> UnifiedMessage:
        """A ``message.transcribed`` event carrying the audio transcript text.

        Broadcasts (no ``recipient_id``) because the transcript is shared
        conversation content — every paired device of the user should see it,
        not only the device that recorded the original audio.
        """
        _txn_meta = dict(origin.routing.metadata or {})
        _txn_meta[METADATA_LOG_TEXT_PREVIEW] = log_preview_snippet(transcript)
        _txn_meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_LIFECYCLE
        _txn_meta[METADATA_LOG_TRAFFIC_SUBCLASS] = EVENT_TYPE_MESSAGE_TRANSCRIBED

        return UnifiedMessage(
            message_type=MESSAGE_TYPE_EVENT,
            routing=MessageRouting(
                channel=origin.routing.channel,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                metadata=_txn_meta,
            ),
            event=EventPayload(
                type=EVENT_TYPE_MESSAGE_TRANSCRIBED,
                ref_id=origin.routing.id,
                data={"transcript": transcript},
            ),
        )

    @staticmethod
    def content_added_event(conversation_id: int, message_id: str, content: Mapping[str, Any]) -> UnifiedMessage:
        """A ``message.content_added`` event: a piece of content (a link's card) joined a message already sent, as
        the message's history gives it."""
        return EnvelopeFactory._for_phones(conversation_id, EVENT_TYPE_MESSAGE_CONTENT_ADDED, message_id, content)

    @staticmethod
    def emojis_event(conversation_id: int, message_id: str, emojis: Mapping[str, str]) -> UnifiedMessage:
        """A ``message.emojis`` event: the emojis a message has now."""
        return EnvelopeFactory._for_phones(conversation_id, EVENT_TYPE_MESSAGE_EMOJIS, message_id,
                                           {EVENT_DATA_EMOJIS: dict(emojis)})

    @staticmethod
    def _for_phones(conversation_id: int, event_type: str, message_id: str, data: Mapping[str, Any]) -> UnifiedMessage:
        """What changed on a message, for its person's phones. It names no device: the send line finds the
        conversation's person's."""
        return UnifiedMessage(
            message_type=MESSAGE_TYPE_EVENT,
            routing=MessageRouting(
                channel=MANDATORY_CHANNEL_NAME,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                metadata={
                    CHAT_CHANNEL_ID_METADATA_KEY: wire_chat_channel_id(conversation_id),
                    METADATA_LOG_TRAFFIC_CLASS: TRAFFIC_CLASS_OUTBOUND_LIFECYCLE,
                    METADATA_LOG_TRAFFIC_SUBCLASS: event_type,
                },
            ),
            event=EventPayload(type=event_type, ref_id=message_id, data=dict(data)),
        )

    @staticmethod
    def user_message_mirror(origin: UnifiedMessage) -> UnifiedMessage:
        """Mirror an inbound user ``message`` back out as an outbound broadcast.

        Why this exists: real device sends fan out to sibling devices because the
        gateway broadcasts frames with no ``target_device_id`` (see
        ``hiroserver/gateway/src/hirogateway/relay.py``). In-process producers
        (admin / CLI / agent ``message_send`` tool) call
        ``CommunicationManager.receive`` directly and never traverse the
        gateway, so siblings would never see the row live. This envelope is the
        explicit, server-owned mirror that closes that gap, regardless of
        producer.

        Idempotency: ``routing.id`` and ``routing.timestamp`` are preserved so
        the live insert on connected devices and the eventual
        ``messages.history`` upsert key on the same id (devices use
        ``insertOrIgnore`` / ``insertOnConflictUpdate`` on that id).

        Sender: ``origin.routing.sender_id`` is preserved (e.g. a real device
        id, or the synthetic ``"admin"`` sentinel from ``message_send``). The
        gateway will not echo the frame back to that device because
        ``relay_message`` filters ``did != sender_id`` on broadcast — so the
        originating device never receives a duplicate of its own message.
        """
        meta = dict(origin.routing.metadata or {})
        _pv = message_text_preview_from_content(origin)
        if _pv:
            meta[METADATA_LOG_TEXT_PREVIEW] = _pv
        meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_BROADCAST
        meta[METADATA_LOG_TRAFFIC_SUBCLASS] = "user_message_mirror"

        return UnifiedMessage(
            message_type=MESSAGE_TYPE_MESSAGE,
            routing=MessageRouting(
                id=origin.routing.id,
                channel=origin.routing.channel,
                direction="outbound",
                sender_id=origin.routing.sender_id,
                timestamp=origin.routing.timestamp,
                metadata=meta,
            ),
            content=list(origin.content),
        )

    @staticmethod
    def resource_changed_event(
        *,
        channel: str,
        recipient_id: str,
        data: dict[str, Any],
        metadata: dict[str, Any] | None = None,
    ) -> UnifiedMessage:
        """A ``resource.changed`` event hint — carries ``resource``, ``reason``, and Tier-2 ``resource_sync_version``."""
        meta_with_class = dict(metadata or {})
        meta_with_class[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_BROADCAST
        meta_with_class[METADATA_LOG_TRAFFIC_SUBCLASS] = EVENT_TYPE_RESOURCE_CHANGED
        return UnifiedMessage(
            message_type=MESSAGE_TYPE_EVENT,
            routing=_direct_outbound_routing(
                channel=channel,
                recipient_id=recipient_id,
                metadata=meta_with_class,
            ),
            event=EventPayload(
                type=EVENT_TYPE_RESOURCE_CHANGED,
                data=dict(data),
            ),
        )

    @staticmethod
    def response(
        request: UnifiedMessage,
        *,
        status: str,
        payload: dict[str, Any],
    ) -> UnifiedMessage:
        """A ``response`` envelope for a prior ``request``.

        ``status`` is ``"ok"`` or ``"error"``. ``payload`` becomes ``data`` on success
        and ``error`` on failure.
        """
        if status == "ok":
            body: dict[str, Any] = {"status": "ok", "data": payload}
        else:
            body = {"status": "error", "error": payload}

        # Stamp JSON-RPC method on routing metadata so outbound ``log_scope`` can filter
        # RPC responses (JSON-RPC response bodies do not repeat ``method``).
        req_meta = _merge_rpc_method_into_metadata(request, dict(request.routing.metadata or {}))
        req_meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_RESPONSE
        rpc_method = req_meta.get(METADATA_LOG_RPC_METHOD)
        if isinstance(rpc_method, str) and rpc_method.strip():
            req_meta[METADATA_LOG_TRAFFIC_SUBCLASS] = rpc_method.strip()

        return UnifiedMessage(
            message_type=MESSAGE_TYPE_RESPONSE,
            request_id=request.request_id,
            routing=MessageRouting(
                channel=request.routing.channel,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                recipient_id=request.routing.sender_id,
                metadata=req_meta,
            ),
            content=[ContentItem(content_type=CONTENT_TYPE_JSON, body=json.dumps(body))],
        )

    @staticmethod
    def stream_chunk(
        origin_request: UnifiedMessage,
        *,
        blob_id: str,
        seq: int,
        final: bool,
        body_b64: str,
    ) -> UnifiedMessage:
        """One base64 chunk for an active ``files.get`` / upload session (``MESSAGE_TYPE_STREAM``)."""
        req_meta = _merge_rpc_method_into_metadata(
            origin_request,
            dict(origin_request.routing.metadata or {}),
        )
        req_meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_STREAM_CHUNK
        rpc_method = req_meta.get(METADATA_LOG_RPC_METHOD)
        if isinstance(rpc_method, str) and rpc_method.strip():
            req_meta[METADATA_LOG_TRAFFIC_SUBCLASS] = rpc_method.strip()
        return UnifiedMessage(
            message_type=MESSAGE_TYPE_STREAM,
            request_id=origin_request.request_id,
            routing=MessageRouting(
                channel=origin_request.routing.channel,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                recipient_id=origin_request.routing.sender_id,
                metadata=req_meta,
            ),
            content=[
                ContentItem(
                    content_type=CONTENT_TYPE_FILE,
                    body=body_b64,
                    metadata={
                        "blob_id": blob_id,
                        "seq": seq,
                        "final": final,
                    },
                )
            ],
        )

    @staticmethod
    def routing_error_response(origin: UnifiedMessage, reason: str) -> UnifiedMessage:
        """A response describing why the inbound message could not be routed.

        Used when ``message_type`` is unknown — there is no real ``request_id`` to
        correlate against, so we fall back to the routing id.
        """
        body = json.dumps({
            "status": "error",
            "error": {"code": "routing_error", "message": reason},
        })
        req_meta = _merge_rpc_method_into_metadata(origin, dict(origin.routing.metadata or {}))
        req_meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_RESPONSE
        req_meta[METADATA_LOG_TRAFFIC_SUBCLASS] = "routing_error"
        return UnifiedMessage(
            message_type=MESSAGE_TYPE_RESPONSE,
            request_id=origin.request_id or origin.routing.id,
            routing=MessageRouting(
                channel=origin.routing.channel,
                direction="outbound",
                sender_id=_SERVER_SENDER_ID,
                recipient_id=origin.routing.sender_id,
                metadata=req_meta,
            ),
            content=[ContentItem(content_type=CONTENT_TYPE_JSON, body=body)],
        )
