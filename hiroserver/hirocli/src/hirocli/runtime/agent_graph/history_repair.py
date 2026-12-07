"""Cut tool calls: what a turn's end leaves open (Ground B, "Hiro's turn and memory"; phase 8).

A turn can end anywhere: at its time limit, at the after-reply limit, at a stop, in a crash or a deploy. A tool call
it cut off may have done its work (a reminder saved in a turn is saved even when its turn is stopped). Hiro's copy of
the turn is removed when the turn ends (or at the next start, after a crash), and the next turn reads its history from
the chat (``chat_history.py``): before the copy goes, its open calls are added to the person's message's tool record,
so that history shows each one as stopped before its result came back, and the model checks before doing it again.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

# What a tool call cut off by the end of its turn reads as: it may have done its work, so the model checks first.
CUT_TOOL_RESULT = (
    "Stopped before its result came back: it may have run. Check before doing it again."
)


def open_calls(messages: list[Any]) -> list[dict[str, str]]:
    """The tool calls in a turn's messages that have no result: ``{"id", "name"}`` each."""
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        {"id": str(call.get("id") or call.get("name") or ""), "name": str(call.get("name") or "")}
        for m in messages if isinstance(m, AIMessage)
        for call in m.tool_calls or []
        if str(call.get("id") or call.get("name") or "") not in answered
    ]


async def cut_calls(checkpointer: Any, thread_id: str) -> list[dict[str, str]]:
    """The open tool calls in a turn's copy, as its last checkpoint holds them; [] when there is none."""
    saved = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id}})
    if saved is None:
        return []
    return open_calls(list((saved.checkpoint.get("channel_values") or {}).get("messages") or []))
