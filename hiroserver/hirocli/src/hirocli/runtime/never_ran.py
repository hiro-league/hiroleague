"""The reply to a message whose turn never ran, saved like any reply (Ground B, phase 6).

A message can end before Hiro's turn runs: Hiro isn't ready, its model isn't set or can't be built, the hub or the turn
failed before a reply, or the model step failed. The person still gets a short reply saying so, and its row says the
turn never ran (``agent.status`` failed, with the reason's code), so the next start doesn't report it as missed. The
reply goes through the one way to speak (``speak.py``) as a reply that never ran: kept as a waiting row of its channel,
with the message it answers, so its channel's send line hands it over and sends it again when the channel is back,
exactly as a reply Hiro wrote (``domain/reply_delivery.py``). It is the house's: neither Hiro's history nor memory
shows it.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened

from ..domain.message_store import FAILED, patch_message_metadata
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
    with opened(str(data_db_path(workspace_path))) as conn:
        return conn.execute(
            "SELECT 1 FROM messages WHERE sender_type = 'agent' AND json_extract(metadata, '$.in_reply_to') = ? "
            "LIMIT 1", (inbound_id,)).fetchone() is not None


async def reply(ctx: Any, emit: EmitOutbound, msg: UnifiedMessage, words: str, *, kind: str = "") -> str:
    """The reply, through the one way to speak as a reply that never ran: kept waiting on the message's channel, then
    handed to its send line. Answers its id. A reply that couldn't be kept still goes out (logged): the person reads
    it all the same."""
    from .speak import NEVER_RAN, Saying, speak

    spoken = await speak(ctx, Saying(kind=NEVER_RAN.name, words=words, sending_id=f"reply-{uuid.uuid4()}",
                                     answers=msg, code=kind), emit)
    log.info(f"⬆️ Never-ran reply sent — {comm_peer_label(msg, ctx)} · {kind or 'never ran'}", msg_id=msg.routing.id)
    return spoken.sending_id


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
