"""Shared human-first logging helpers for the communication path.

Used by ``CommunicationManager``, ``ExtensionManager``, ``AgentManager`` (and any
future runtime peer) so every log line about a UnifiedMessage carries the same
shape: direction arrow, peer label, kind summary, optional content hint,
followed by opaque ids.

This module exists to decouple the logging vocabulary from any one manager —
previously these helpers lived in ``communication_manager.py`` and were
imported across module boundaries by their underscore-prefixed names.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import (
    CONTENT_TYPE_AUDIO,
    CONTENT_TYPE_JSON,
    CONTENT_TYPE_TEXT,
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
    MESSAGE_TYPE_REQUEST,
    MESSAGE_TYPE_RESPONSE,
)
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.logging_foundation import words

if TYPE_CHECKING:
    from .server_context import ServerContext


# Direction arrows (server-centric: inbound = traffic ending up at the server).
LOG_IN = "⬇️"
LOG_OUT = "⬆️"

# A reply's frame names no recipient (a phone's reply goes to every device of the person), so its "Sent" line said
# "unknown": the sender of the message it answers rides with it, for the line only (live check, Dec 7, 2026)
REPLY_TO_PEER_KEY = "hiro_reply_to_peer"

_TEXT_SNIPPET_MAX = 120


def _parse_req_resp_body(msg: UnifiedMessage) -> dict[str, Any]:
    """Parse the first JSON content item for request/response detail fields."""
    for item in msg.content:
        if item.content_type == CONTENT_TYPE_JSON:
            try:
                return json.loads(item.body)
            except (json.JSONDecodeError, AttributeError):
                pass
    return {}


def comm_kind(msg: UnifiedMessage) -> str:
    """Short type summary: message[text,audio], event:message.received, request:method, …"""
    mt = msg.message_type
    if mt == MESSAGE_TYPE_MESSAGE:
        if not msg.content:
            return "message[]"
        return f"message[{','.join(c.content_type for c in msg.content)}]"
    if mt == MESSAGE_TYPE_EVENT:
        et = msg.event.type if msg.event else "?"
        return f"event:{et}"
    if mt == MESSAGE_TYPE_REQUEST:
        method = _parse_req_resp_body(msg).get("method")
        return f"request:{method}" if method else "request"
    if mt == MESSAGE_TYPE_RESPONSE:
        status = _parse_req_resp_body(msg).get("status", "?")
        return f"response[{status}]"
    return str(mt)


def routing_requests_voice_reply(metadata: dict[str, Any] | None) -> bool:
    """True when routing.metadata.request_voice_reply is exactly True (per-message client ask for TTS).

    Matches AgentManager TTS scheduling semantics; used for CHANNEL_MAN inbound lines and tooling.
    """

    return (metadata or {}).get("request_voice_reply") is True


def routing_uses_knowledge(metadata: dict[str, Any] | None) -> bool:
    """True unless routing.metadata.use_knowledge is explicitly False (per-message toggle, default ON).

    Mirrors ``request_voice_reply`` but defaults on: knowledge augmentation runs for a chat turn
    unless the client opted out for this message. Absent metadata (older clients) keeps it enabled.
    """

    return (metadata or {}).get("use_knowledge") is not False


def routing_tools_enabled(metadata: dict[str, Any] | None) -> bool:
    """True unless routing.metadata.disable_tools is explicitly True (per-message opt-out, default ON).

    Mirrors ``use_knowledge``: agent tools are bound for a chat turn unless the client opted out for
    this message. This is the per-chat half of the tools kill-switch; the global half is the
    ``chat.tools_enabled`` preference. Absent metadata (older clients) keeps tools enabled.
    """

    return (metadata or {}).get("disable_tools") is not True


def _snippet_text(body: str, max_len: int = _TEXT_SNIPPET_MAX) -> str:
    t = " ".join(body.split())
    if len(t) <= max_len:
        return t
    return t[: max_len - 1] + "…"


def _comm_content_hint(msg: UnifiedMessage) -> str | None:
    """Text snippet per item, or labels like audio/json/image for non-text bodies."""
    if msg.message_type != MESSAGE_TYPE_MESSAGE or not msg.content:
        return None
    parts: list[str] = []
    for item in msg.content:
        ct = item.content_type
        if ct == CONTENT_TYPE_TEXT:
            parts.append(_snippet_text(item.body) if item.body.strip() else "text:(empty)")
        elif ct == CONTENT_TYPE_AUDIO:
            parts.append("audio")
        elif ct == CONTENT_TYPE_JSON:
            parts.append(_snippet_text(item.body, 80) if item.body.strip() else "json:(empty)")
        else:
            parts.append(ct)
    return " | ".join(parts) if parts else None


def _req_resp_extras(msg: UnifiedMessage) -> dict[str, Any]:
    """Extract request/response-specific fields for log extras."""
    if msg.message_type not in (MESSAGE_TYPE_REQUEST, MESSAGE_TYPE_RESPONSE):
        return {}
    body = _parse_req_resp_body(msg)
    if not body:
        return {}
    out: dict[str, Any] = {}
    if msg.message_type == MESSAGE_TYPE_REQUEST:
        if "method" in body:
            out["method"] = body["method"]
        if body.get("params"):
            out["params"] = _shape(body["params"])
    else:
        if "status" in body:
            out["status"] = body["status"]
        if "error" in body:
            out["error"] = body["error"]
        if "data" in body:
            out["data"] = _shape(body["data"])
    return out


def _shape(value: Any) -> Any:
    """A request's params or an answer's data as the line shows them: whole while the owner keeps the words, else
    each field's size (a phone's history page was logged whole, every message in it; Ground B, phase 4)."""
    if words.kept():
        return value
    if isinstance(value, dict):
        return {str(k): (v if v is None or isinstance(v, (bool, int, float)) else words.size_of(v))
                for k, v in value.items()}
    return words.size_of(value)


def comm_extras(msg: UnifiedMessage, **kwargs: Any) -> dict[str, Any]:
    """Build log extras: request/response details, then content_hint, then caller fields."""
    out: dict[str, Any] = {}
    rr = _req_resp_extras(msg)
    if rr:
        out.update(rr)
    hint = _comm_content_hint(msg)
    if hint:
        out["content_hint"] = hint
    out.update(kwargs)
    return out


def comm_peer_label(msg: UnifiedMessage, ctx: ServerContext) -> str:
    """Short peer label for logs: friendly name when known, else device_id."""
    if msg.routing.direction == "outbound":
        device_id = (msg.routing.recipient_id or msg.routing.sender_id or "").strip()
    else:
        device_id = (msg.routing.sender_id or "").strip()

    meta = msg.routing.metadata or {}
    dn = meta.get("device_name")
    if isinstance(dn, str) and dn.strip():
        s = dn.strip()
        # Legacy "Name (device_id)" from older servers — drop id when it matches this peer.
        if device_id and s.endswith(f" ({device_id})"):
            return s[: -len(f" ({device_id})")]
        return s

    return ctx.device_names.resolve(device_id)
