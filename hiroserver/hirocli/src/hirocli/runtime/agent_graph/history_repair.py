"""History repair: every turn starts from a whole history (Ground B, "Hiro's turn and memory").

A turn can end anywhere: at its time limit, at the after-reply limit, at a stop, in a crash or a deploy. Two things it
can leave in its conversation's saved history break the next turn:

- **A tool call with no result.** Providers refuse a history where a call has no result after it, so every later
  turn fails until it slides out. A call can also be open in the middle of the history: something written after the
  cut turn (Hiro's own sent message, a time limit's words) sits after it.
- **Steps still pending** (the cut step, and any beside it). LangGraph runs a thread's pending steps before the new
  message, so the voice of a turn cut at the after-reply limit runs again, and the tool a crash cut runs twice.

``repair`` runs before every turn's graph, in the conversation's turn line: it gives each open call a result that
says the call was stopped and may have run (a reminder saved in a thread is saved even when its turn is stopped), in
its place right after the call, and writes the history as the graph's last step, so nothing is pending.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, RemoveMessage, ToolMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

# What a tool call cut off by the end of its turn reads as: it may have done its work, so the model checks first.
CUT_TOOL_RESULT = (
    "Stopped before its result came back: it may have run. Check before doing it again."
)


def repaired_history(messages: list[Any]) -> list[Any] | None:
    """The history with a ``CUT_TOOL_RESULT`` right after each tool call that has no result, wherever the call is;
    None when every call has its result."""
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    fixed: list[Any] = []
    added = False
    for message in messages:
        fixed.append(message)
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls or []:
            call_id = str(call.get("id") or call.get("name") or "")
            if call_id in answered:
                continue
            fixed.append(ToolMessage(content=CUT_TOOL_RESULT, tool_call_id=call_id, name=call.get("name") or None))
            answered.add(call_id)
            added = True
    return fixed if added else None


def open_calls(messages: list[Any]) -> list[str]:
    """The names of the tool calls in the history that have no result."""
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [
        str(call.get("name") or "")
        for m in messages if isinstance(m, AIMessage)
        for call in m.tool_calls or []
        if str(call.get("id") or call.get("name") or "") not in answered
    ]


@dataclass(frozen=True)
class Repaired:
    """What a repair fixed: the tool calls it closed and the steps that were pending."""

    open_calls: list[str]
    pending_steps: list[str]


async def repair(compiled: Any, thread_id: str) -> Repaired | None:
    """Leave the conversation's saved history whole: open calls closed in place, nothing pending. None when it was
    whole already (the usual case: one checkpoint read, nothing written)."""
    thread = {"configurable": {"thread_id": thread_id}}
    snapshot = await compiled.aget_state(thread)
    messages = list((snapshot.values or {}).get("messages") or [])
    fixed = repaired_history(messages)
    if fixed is None and not snapshot.next:
        return None
    # The whole history is written again so each result sits right after its call (the reducer only appends);
    # written as the graph's last step, it leaves no step pending.
    update = {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *fixed]} if fixed is not None else {"messages": []}
    await compiled.aupdate_state(thread, update, as_node="finalize")
    return Repaired(open_calls=open_calls(messages), pending_steps=list(snapshot.next))
