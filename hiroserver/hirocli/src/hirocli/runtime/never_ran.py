"""The reply to a message whose turn never ran, saved like any reply (Ground B, phase 6).

A message can end before Hiro's turn runs: Hiro isn't ready, its model isn't set or can't be built, the hub or the turn
failed before a reply, or the model step failed. The person still gets a short reply saying so, and its row says the
turn never ran (``agent.status`` failed, with the reason's code), so the next start doesn't report it as missed. The
reply is saved as a waiting row of its channel, with the message it answers, so its channel's send line hands it over
and sends it again when the channel is back, exactly as a reply Hiro wrote (``domain/reply_delivery.py``).
"""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.log import Logger

from ..domain import reply_delivery
from ..domain.message_store import FAILED, patch_message_metadata, save_message
from .comm_log import comm_peer_label

log = Logger.get("AGENT.NEVER_RAN")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

# What the person reads when a turn failed before a reply, whatever the reason inside
NOT_ANSWERED_WORDS = "Sorry, I couldn't answer that just now. Please send it again."
NOT_READY = "not_ready"  # Hiro wasn't ready (its graph not built)
TURN_FAILED = "turn_failed"  # the hub or the turn failed before a reply went out
_ROW_WORDS = {
    NOT_READY: "Hiro wasn't ready; it said so.",
    TURN_FAILED: "The turn failed before a reply; Hiro said so.",
}


def has_reply(workspace_path: Path, inbound_id: str) -> bool:
    """Whether a reply to this message is kept already (blocking): a turn that failed after its reply went out needs
    no second one."""
    from ..domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with sqlite3.connect(str(data_db_path(workspace_path))) as conn:
        return conn.execute(
            "SELECT 1 FROM messages WHERE sender_type = 'agent' AND json_extract(metadata, '$.in_reply_to') = ? "
            "LIMIT 1", (inbound_id,)).fetchone() is not None


async def reply(ctx: Any, emit: EmitOutbound, msg: UnifiedMessage, words: str, *, kind: str = "") -> str:
    """Save the reply as a waiting row of the message's channel, then hand it to the send line. Answers its id. A
    reply that couldn't be saved still goes out (logged): the person reads it all the same."""
    from ..domain.conversation_channel import resolve_chat_channel_from_metadata
    from .graph_event_subscriber import _build_reply_envelope

    out = _build_reply_envelope(msg, words, f"reply-{uuid.uuid4()}")
    try:
        conversation = await asyncio.to_thread(resolve_chat_channel_from_metadata, ctx.workspace_path,
                                               msg.routing.metadata)
        await save_message(ctx.workspace_path, external_id=out.routing.id, channel_id=int(conversation.id),
                           sender_type="agent", sender_id="server", content_type="text", body=words,
                           metadata={"in_reply_to": msg.routing.id, "never_ran": kind or True,
                                     **reply_delivery.waiting(msg.routing.channel)})
    except Exception:
        log.error(f"❌ A reply to a turn that never ran couldn't be saved; it goes out unsaved — "
                  f"{comm_peer_label(msg, ctx)}", msg_id=msg.routing.id, exc_info=True)
    await emit(out)
    log.info(f"⬆️ Never-ran reply sent — {comm_peer_label(msg, ctx)} · {kind or 'never ran'}", msg_id=msg.routing.id)
    return out.routing.id


async def mark(workspace_path: Path, inbound_pk: int | None, code: str, words: str = "") -> None:
    """The message's row says its turn never ran, with why: the next start then doesn't report it as missed."""
    if inbound_pk is None:
        return
    await patch_message_metadata(workspace_path, inbound_pk, {
        "agent": {"status": FAILED, "current_step": None,
                  "error": {"code": code, "message": words or _ROW_WORDS.get(code, code)}},
    })


async def answer(ctx: Any, emit: EmitOutbound, msg: UnifiedMessage, inbound_pk: int | None, code: str) -> None:
    """A turn that failed before a reply: the person gets the "never ran" reply (unless one is kept already), and the
    row says so. Never raises: it runs where the failure was caught."""
    try:
        if await asyncio.to_thread(has_reply, ctx.workspace_path, msg.routing.id):
            return  # the reply went out before the failure: the turn's own state stands
        await reply(ctx, emit, msg, NOT_ANSWERED_WORDS, kind=code)
        await mark(ctx.workspace_path, inbound_pk, code)
    except Exception:
        log.error(f"❌ The never-ran reply failed — {comm_peer_label(msg, ctx)}", msg_id=msg.routing.id,
                  exc_info=True)
