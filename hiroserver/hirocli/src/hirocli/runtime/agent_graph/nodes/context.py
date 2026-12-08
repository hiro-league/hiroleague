"""Context node group — history trim, user-turn append, and per-turn context assembly.

Split out of the old monolithic ``ConversationNodes`` (review §1.5). Owns the three
stateless nodes that prepare the chat-history side of the turn:

- ``trim_history`` — the turn's history from the chat: the latest whole exchanges within ``chat.max_messages``
- ``context_build`` — append the new user turn to the trimmed history
- ``compose_context`` — assemble the ephemeral ``turn_context`` (memory + knowledge + citation)
  injected at ``call_model`` time

Reads ``messages``, ``retrieved_memories``, ``knowledge_sources``, ``user_text`` from state.
Writes ``messages`` (RemoveAll + the history from the chat) and ``turn_context``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import StreamWriter

from .. import chat_history
from ..context_assembly import (
    ContextAssembler,
    citation_block,
    instructions_block,
    knowledge_block,
    memory_block,
    memory_grounding_block,
    now_block,
    search_conclusion_block,
    skill_in_use_block,
    skills_block,
    tools_block,
)
from hiro_memory.ledger import graph_logged, observe
from ..node_group import NodeGroup
from ..state import GraphState

log = Logger.get("AGENT.GRAPH")


def house_now() -> datetime:
    """Now in the house's time (the server's own zone), for the turn's "now" line; tests fix it."""
    return datetime.now().astimezone()


@dataclass(frozen=True)
class TurnSkills:
    """What a turn is shown of the skills (Mind B): one line per skill, and the skill in use with its text."""

    lines: list[str] = field(default_factory=list)
    in_use_id: str = ""
    in_use_name: str = ""
    in_use_text: str = ""


def turn_skills(workspace_path: Path, *, channel_id: int, current_id: str, user_id: int, character_id: str,
                quiet: timedelta, now: datetime) -> TurnSkills:
    """The skills as this turn sees them (blocking): each skill's index line with its status for this person and
    character, and the skill the conversation has in use, read from the chat (``services/skills/in_use.py``). With
    no skill, nothing is read but the skills' folders."""
    from ....domain import skill_records
    from ....services.memory.windowed_ingest import ordered_turns
    from ....services.skills import registry
    from ....services.skills.in_use import in_use_from

    skills = registry.load(workspace_path)
    if not skills:
        return TurnSkills()
    with_record = [s for s in skills if s.status]
    record = skill_records.entries(workspace_path, user_id, character_id) if with_record and user_id else []
    lines = [registry.index_line(s, registry.status_line(s, [e for e in record if e.skill == s.id])) for s in skills]
    rows = ordered_turns(chat_history.read_rows(workspace_path, channel_id, current_id)) if channel_id else []
    used = in_use_from(rows, skills, now, quiet)
    if used is None:
        return TurnSkills(lines=lines)
    return TurnSkills(lines=lines, in_use_id=used.id, in_use_name=used.name, in_use_text=used.text)


class ContextNodes(NodeGroup):
    """Stateless context-prep nodes — constructed from ``AgentServices`` only."""

    def __init__(self, services) -> None:
        super().__init__(services)
        self._assembler = ContextAssembler()

    async def trim_history_node(self, state: GraphState) -> dict[str, Any]:
        """The turn's history, from the chat (Ground B, phase 8: ``chat_history.py``): the conversation's latest
        whole exchanges within ``chat.max_messages``, Hiro's own messages labelled, past tools one line each.

        Runs *before* the parallel memory + knowledge branches so both consume the same
        window (knowledge's history-aware query rewrite must see exactly what memory sees).
        A history that can't be read fails the turn, as a turn that never ran: the person reads that Hiro couldn't
        answer.
        """
        channel_id = int(state.get("chat_channel_id") or 0)
        if not channel_id:
            return {}
        history = await asyncio.to_thread(chat_history.history, Path(self.services.workspace_path), channel_id,
                                          str(state.get("inbound_id") or ""), self.prefs.history_window(),
                                          frozenset(state.get("live_tools") or []))
        log.info("history from the chat - messages=%d", len(history), chat_channel_id=channel_id)
        return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *history]}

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
        skills = await self._turn_skills(state, now)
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
                tools_block(list(state.get("tool_lines") or [])),
                skills_block(skills.lines),
                skill_in_use_block(skills.in_use_name, skills.in_use_text),
                knowledge_block(sources),
                memory_block(memories, self.prefs.memory_recall_render()),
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
                # the skills only when there are some: a house with none keeps its ledger rows as they were
                + (f" · skills: {len(skills.lines)}, in use: {skills.in_use_name or 'none'}" if skills.lines else "")
            ),
            decision=("composed", source_names),
            output=f"blocks: {source_names} · chars={len(turn_context)}",
        )
        return {"turn_context": turn_context, "skill_in_use": skills.in_use_id}

    async def _turn_skills(self, state: GraphState, now: datetime) -> TurnSkills:
        """The turn's skills, read off the loop; none while the skills are off (they follow memory's own setting)."""
        from ....services.skills import registry

        if not registry.on(self.prefs.current):
            return TurnSkills()
        skills = await asyncio.to_thread(
            turn_skills, Path(self.services.workspace_path), channel_id=int(state.get("chat_channel_id") or 0),
            current_id=str(state.get("inbound_id") or ""), user_id=int(state.get("data_user_id") or 0),
            character_id=str(state.get("character_id") or ""), quiet=self.prefs.quiet_gap(), now=now)
        if skills.in_use_id:
            log.fineinfo(f"Skills: {skills.in_use_name} is in use in this conversation", skill=skills.in_use_id,
                     chat_channel_id=int(state.get("chat_channel_id") or 0))
        return skills
