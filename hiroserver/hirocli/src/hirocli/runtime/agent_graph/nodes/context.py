"""Context node group — history trim, user-turn append, and per-turn context assembly.

Split out of the old monolithic ``ConversationNodes`` (review §1.5). Owns the three
stateless nodes that prepare the chat-history side of the turn:

- ``trim_history`` — keep the latest whole exchanges within ``chat.max_messages`` seen messages
- ``context_build`` — append the new user turn to the trimmed history
- ``compose_context`` — assemble the ephemeral ``turn_context`` (memory + knowledge + citation)
  injected at ``call_model`` time

Reads ``messages``, ``retrieved_memories``, ``knowledge_sources``, ``user_text`` from state.
Writes ``messages`` (RemoveAll + trimmed) and ``turn_context``.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from hiro_commons.log import Logger
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import StreamWriter

from ..context_assembly import (
    ContextAssembler,
    citation_block,
    instructions_block,
    knowledge_block,
    memory_block,
    memory_grounding_block,
    now_block,
    reminders_block,
    search_conclusion_block,
)
from hiro_memory.ledger import graph_logged, observe
from ..node_group import NodeGroup
from ..state import GraphState

log = Logger.get("AGENT.GRAPH")


def _seen(message: AnyMessage) -> bool:
    """A message the person sees: theirs, or Hiro's reply (an AI message that calls no tool)."""
    if isinstance(message, HumanMessage):
        return True
    return isinstance(message, AIMessage) and not message.tool_calls


def _trim_chat_history(messages: list[AnyMessage], limit: int) -> list[AnyMessage]:
    """Keep the latest whole exchanges whose seen messages fit in ``limit``.

    An exchange runs from a person's message to the next one: Hiro's tool calls, their results
    and Hiro's reply. Only the person's messages and Hiro's replies count toward ``limit``; the
    history is cut only between exchanges, and the newest exchange is always kept.

    Reason: the window used to count every message, tool calls and results included, then drop
    messages from the front until a person's message led. One turn with three tool calls filled
    a window of 6 by itself, its own person's message fell off, and the history was left empty.
    Leftovers before the first person's message (from a history trimmed the old way) are still
    dropped: a tool result whose call is gone breaks the AI call.
    """
    starts = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    if not starts:
        return []
    keep_from = starts[-1]
    seen = sum(1 for message in messages[keep_from:] if _seen(message))
    for start, end in zip(reversed(starts[:-1]), reversed(starts[1:]), strict=True):
        count = sum(1 for message in messages[start:end] if _seen(message))
        if seen + count > limit:
            break
        seen += count
        keep_from = start
    return list(messages[keep_from:])


def house_now() -> datetime:
    """Now in the house's time (the server's own zone), for the turn's "now" line; tests fix it."""
    return datetime.now().astimezone()


class ContextNodes(NodeGroup):
    """Stateless context-prep nodes — constructed from ``AgentServices`` only."""

    def __init__(self, services) -> None:
        super().__init__(services)
        self._assembler = ContextAssembler()

    async def _planned_reminders(self, state: GraphState, now: datetime) -> list[str] | None:
        """The turn's person's open reminders for today and tomorrow, as short lines; None when the turn offers no
        reminders tool (the person may not see them) or they can't be read (a WARNING: the turn goes on without)."""
        user_id = state.get("data_user_id")
        if "reminder_find" not in (state.get("tools_offered") or []) or not user_id:
            return None
        from ....domain import reminders as store

        try:
            found = await asyncio.to_thread(store.planned, self.services.workspace_path, int(user_id), now.date())
        except Exception as exc:  # the turn answers without them rather than not at all; logged once here
            log.warning("⚠️ Chat: the person's reminders couldn't be read for the turn — it goes on without them",
                        error=str(exc), error_type=type(exc).__name__)
            return None
        return [store.short_line(r, now.date()) for r in found]

    async def trim_history_node(self, state: GraphState) -> dict[str, Any]:
        """Trim chat history to the latest whole exchanges within ``chat.max_messages``.

        Only the person's messages and Hiro's replies count; tool calls and results ride with
        their exchange (``_trim_chat_history``).

        Runs *before* the parallel memory + knowledge branches so both consume the same
        trimmed window (knowledge's history-aware query rewrite must see exactly what
        memory sees).
        """
        messages: list[AnyMessage] = list(state.get("messages", []) or [])
        limit = self.prefs.history_window()
        keep = _trim_chat_history(messages, limit)
        if keep == messages:
            return {}
        log.info("trim_history - before=%d after=%d", len(messages), len(keep))
        return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *keep]}

    async def context_build_node(self, state: GraphState) -> dict[str, Any]:
        """Append the new user turn — and ONLY the user turn — to the (trimmed) history.

        Memory / knowledge / citation context is assembled ephemerally by ``compose_context`` into
        ``turn_context`` and injected by ``call_model`` into the current user turn; it must never
        enter ``messages`` (durable history stays clean across turns). See
        ``docs/context-assembly.md``.
        """
        text = state.get("user_text")
        if not text:
            # No usable input — leave messages untouched; call_model will short-circuit.
            return {}
        return {"messages": [HumanMessage(content=text)]}

    @graph_logged(captures={"decision"}, on_error="raise")
    async def compose_context_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        sources = state.get("knowledge_sources") or []
        memories = state.get("retrieved_memories") or []
        draft = state.get("memory_draft")
        now = house_now()
        reminders = await self._planned_reminders(state, now)
        # Instructions, Knowledge, and Memories are always present (sections render a placeholder when
        # empty); the citation instruction, the recall-loop conclusion (P4), and the memory-grounding
        # nudge (P4) are conditional. Knowledge renders from the structured sources (tagged,
        # neutralized), not the pre-joined string. The conclusion + grounding ride in turn_context
        # (never the persona system prompt), so character voice stays clean.
        blocks = [
            block
            for block in (
                now_block(now),
                instructions_block(self.prefs.chat_instructions()),
                knowledge_block(sources),
                memory_block(memories, self.prefs.memory_recall_render()),
                reminders_block(reminders),
                search_conclusion_block(draft),
                memory_grounding_block(has_memory=bool(memories) or bool(draft)),
                citation_block(
                    has_sources=bool(sources),
                    cite_enabled=self.prefs.cite_sources(),
                ),
            )
            if block is not None
        ]
        turn_context = self._assembler.assemble(blocks=blocks)
        source_names = ",".join(block.source for block in blocks) or "none"
        observe(
            input=(
                f"knowledge: {len(sources)} · "
                f"memories: {len(state.get('retrieved_memories') or [])}"
            ),
            decision=("composed", source_names),
            output=f"blocks: {source_names} · chars={len(turn_context)}",
        )
        return {"turn_context": turn_context}
