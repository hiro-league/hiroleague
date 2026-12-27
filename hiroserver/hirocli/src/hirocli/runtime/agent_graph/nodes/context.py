"""Context node group — history trim, user-turn append, and per-turn context assembly.

Split out of the old monolithic ``ConversationNodes`` (review §1.5). Owns the three
stateless nodes that prepare the chat-history side of the turn:

- ``trim_history`` — the turn's history from the chat: the latest whole exchanges, from ``chat.max_messages`` up to
  twice that while the person keeps writing
- ``context_build`` — append the new user turn to the trimmed history
- ``compose_context`` — assemble the ephemeral context ``call_model`` puts around the person's message:
  ``turn_context`` before it (the instructions with the clock, the tools' lines) and ``turn_context_after`` after
  it (knowledge + memory + citation, what Hiro knows about the person, their recent events, the skills); in a wake, the
  turn's one user message (its way in's sections, then the person and the skills in the wake's own form,
  ``wake_prompt.py``)

Reads ``messages``, ``retrieved_memories``, ``knowledge_sources``, ``user_text`` from state.
Writes ``messages`` (RemoveAll + the history from the chat), ``turn_context``,
``turn_context_after`` and ``cache_marks`` (what Claude is asked to keep of the prompt).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import StreamWriter

from .. import cache_marks, chat_history, wake_prompt
from ..context_assembly import (
    ContextAssembler,
    ContextBlock,
    fact_line,
    item_line,
    citation_block,
    instructions_block,
    knowledge_block,
    memory_block,
    memory_grounding_block,
    output_format_block,
    left_out_line,
    now_line,
    SkillRow,
    shared_block,
    skills_block,
    tools_block,
)
from hiro_memory.ledger import graph_logged, observe
from ..node_group import NodeGroup
from ..state import GraphState
from ....domain.expression import FEELING_FIELDS, ReplyForm
from ....domain.person_memory import Group, Item
from ...chat_writer import PERSON_NAME_METADATA_KEY
from ....services.ai_ask.structured import fields_form
from ....services.skills import loaded
from ....services.skills.facts import Heading

log = Logger.get("AGENT.GRAPH")


def house_now() -> datetime:
    """Now in the house's time (the server's own zone), for the turn's "now" line; tests fix it."""
    return datetime.now().astimezone()


@dataclass(frozen=True)
class TurnSkills:
    """What a turn is shown of the skills (Mind B): the skills list's rows, the same as one line each for the turn's
    record, the skills in use in the conversation before this turn (their ids and names, in the order read), and what
    Hiro knows about the person that this turn shows (``about``): a reply the headings of the skills in use, a wake
    every skill's."""

    rows: list[SkillRow] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    loaded_ids: list[str] = field(default_factory=list)
    loaded_names: list[str] = field(default_factory=list)
    about: list[Heading] = field(default_factory=list)


@dataclass(frozen=True)
class TurnPerson:
    """What a turn reads of its person (Mind B): everything kept about them, whatever the skill (what of it the turn
    shows is :attr:`TurnSkills.about`), what is on their mind, and when they last wrote before this message (None for a
    first message)."""

    groups: list[Group] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    last_talked: datetime | None = None


def conversation_rows(workspace_path: Path, channel_id: int, current_id: str) -> list[dict[str, Any]]:
    """The conversation Hiro had before this turn, oldest first (blocking): the chat's rows in memory's order
    (``chat_history.read_rows``, ``ordered_turns``). None with no conversation."""
    from ....services.memory.windowed_ingest import ordered_turns

    return ordered_turns(chat_history.read_rows(workspace_path, channel_id, current_id)) if channel_id else []


def last_talked(rows: list[dict[str, Any]]) -> datetime | None:
    """When the person last wrote in the conversation before this turn: their newest message Hiro ran. What Hiro
    sent on his own since (a reminder) is no talk. None when they never wrote, or its time can't be read."""
    from hiro_commons.timestamps import parse_iso8601_utc

    for row in reversed(rows):
        if str(row.get("sender_type") or "") == "user":
            try:
                return parse_iso8601_utc(str(row.get("created_at") or ""))
            except ValueError:  # a message with no readable time: the turn says nothing of the silence
                return None
    return None


def turn_person(workspace_path: Path, *, rows: list[dict[str, Any]], user_id: int, character_id: str,
                now: datetime) -> TurnPerson:
    """The turn's person as this turn reads them (blocking): what is kept about them, whatever the skill
    it is under, and what is on their mind today, kept for this person and this character, and when they last wrote.
    The store answers only the items that are live or whose outcome isn't known: a closed or expired one is never
    shown."""
    from ....domain import person_memory

    if not user_id:
        return TurnPerson(last_talked=last_talked(rows))
    return TurnPerson(
        groups=person_memory.about(workspace_path, user_id, character_id),
        items=person_memory.items(workspace_path, user_id, character_id, now.date().isoformat()),
        last_talked=last_talked(rows),
    )


def turn_skills(workspace_path: Path, *, rows: list[dict[str, Any]], channel_id: int, user_id: int, character_id: str,
                quiet: timedelta, now: datetime, about: list[Group] | None = None, wake: bool = False) -> TurnSkills:
    """The skills as this turn sees them (blocking): each skill's row, with its status for this person and character
    (``services/skills/status.py``, the same code for every skill) and its last use with them, across their chats with
    the character; and the skills in use in this chat before this turn, from its ``rows``. A ``wake`` is shown every
    question that waits for an answer, a reply the latest. ``about`` is what is kept about the person: a reply shows
    the facts of the skills in use, up to a set size for each, and a wake every skill's, whole. A skill switched off,
    or whose file is gone, is in none of it, its facts with it."""
    from ....domain import skill_records, skill_uses
    from ....services.skills import facts, registry, status, uses

    skills = registry.for_hiro(workspace_path)
    if not skills:
        return TurnSkills()
    record = skill_records.entries(workspace_path, user_id, character_id) if user_id else []
    past = skill_uses.of_person(workspace_path, user_id, character_id) if user_id else []
    ended, last, today = skill_uses.last_ended(past), skill_uses.last_of_each(past), now.date()
    statuses = [status.status_line(
        status.Standing(record=[e for e in record if e.skill == s.id],
                        about=[g for g in about or [] if g.skill == s.id], ended=ended.get(s.id)),
        today, waiting_shown=None if wake else status.WAITING_IN_A_REPLY) for s in skills]
    shown = list(zip(skills, statuses, strict=True))
    table = [SkillRow(name=s.name, when=s.when, status=line, last_used=loaded.last_used_words(last.get(s.id), today))
             for s, line in shown]
    by_id = {s.id: s for s in skills}
    on = [by_id[u.skill] for u in uses.in_use(workspace_path, channel_id, character_id, rows, now, quiet)
          if u.skill in by_id] if channel_id else []
    seen = (facts.headings(about or [], skills) if wake
            else facts.headings(about or [], skills, of={s.id for s in on}, most=facts.IN_A_REPLY))
    return TurnSkills(rows=table, lines=[registry.index_line(s, line) for s, line in shown],
                      loaded_ids=[s.id for s in on], loaded_names=[s.name for s in on], about=seen)


def shown_of(person: TurnPerson, skills: TurnSkills, *, name: str, today: date) -> dict[str, Any]:
    """What a turn was shown of its person and the skills, in plain values, for a record of the turn: each fact and
    item as the turn read it, who spoke of it included (Mind B, phase 9). Pure."""
    return {
        "last_talked": person.last_talked.isoformat() if person.last_talked else "",
        "about": [{"group": g.name, "facts": [fact_line(f, name, today).removeprefix("- ") for f in g.facts]}
                  for g in skills.about],
        # one line each, as the page lists them
        "mind": [item_line(i, name, today).removeprefix("- ").replace("\n    ", " — ") for i in person.items],
        "skills": list(skills.lines),
    }


def _name_of(state: GraphState) -> str:
    """What Hiro calls the turn's person; "" for nobody named."""
    return str((state.get("routing_metadata") or {}).get(PERSON_NAME_METADATA_KEY) or "")


class ContextNodes(NodeGroup):
    """Stateless context-prep nodes — constructed from ``AgentServices`` only."""

    def __init__(self, services, *, wake: bool = False) -> None:
        super().__init__(services)
        self._assembler = ContextAssembler()
        # Whether this graph is the initiation turn's (Mind B, phase 12). A wake has its own prompt: no search step
        # before it, so no knowledge or memory block; none of the reply's blocks; and its context is the turn's one
        # user message. Its state keeps what it showed of the person and the skills, for the wake's record; a reply
        # keeps none, so its checkpoint stays as it is.
        self._wake = wake

    def is_active(self, label: str) -> bool:
        """A wake reads its history as a transcript inside its message: its graph has no ``trim_history``."""
        return not (self._wake and label == "trim_history")

    async def trim_history_node(self, state: GraphState) -> dict[str, Any]:
        """The turn's history, from the chat (Ground B, phase 8: ``chat_history.py``): the conversation's latest
        whole exchanges, within ``chat.max_messages`` after a pause and up to twice that while the person keeps writing,
        Hiro's own messages labelled, past tools one line each, and every exchange since the first skill in use was
        read, with its text. The skills whose conversation went quiet are ended first (the harness plan, phase 1).

        Runs *before* the parallel memory + knowledge branches: memory's search reads this whole history, and
        knowledge's query rewrite its last few messages.
        A history that can't be read fails the turn, as a turn that never ran: the person reads that Hiro couldn't
        answer.
        """
        from ....services.skills import registry

        channel_id = int(state.get("chat_channel_id") or 0)
        if not channel_id:
            return {}
        history = await asyncio.to_thread(chat_history.history, Path(self.services.workspace_path), channel_id,
                                          str(state.get("inbound_id") or ""), self.prefs.history_window(),
                                          frozenset(state.get("live_tools") or []),
                                          character_id=str(state.get("character_id") or ""),
                                          quiet=self.prefs.quiet_gap(), name=_name_of(state),
                                          # With the skills on, those in use show their texts where they were read
                                          skills_on=registry.on(self.prefs.current), turn=loaded.current())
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
        # The earlier message this one replies to is said above its words, as the history says it of an older one;
        # ``user_text`` stays the person's own words, which the searches and memory read
        said = chat_history.reply_note(state.get("routing_metadata"), by_hiro=False)
        return {"messages": [HumanMessage(content="\n".join([*said, text]))]}

    @graph_logged(captures={"decision"}, on_error="raise")
    async def compose_context_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        sources = state.get("knowledge_sources") or []
        memories = state.get("retrieved_memories") or []
        ended = str(state.get("memory_ended") or "")
        now = house_now()
        person, skills = await self._turn_memories(state, now)
        turn = loaded.current()
        # The messages the history left out are said only while Hiro has the tool that reads them
        looks_up = loaded.LOOK_UP_NAME in (state.get("tools_offered") or [])
        if turn is not None:
            turn.looks_up = looks_up
        earlier = turn.earlier if turn is not None and looks_up else []
        name = _name_of(state)
        if self._wake:
            return self._wake_message(state, person, skills, name=name, today=now.date())
        # Instructions, Knowledge, and Memories are always present (sections render a placeholder when
        # empty, or how the memory search ended); the citation instruction and the line on how to use the
        # memories, or on having none, are conditional. Knowledge renders from the structured sources (tagged,
        # neutralized), not the pre-joined string. They all ride in turn_context
        # (never the persona system prompt), so character voice stays clean.
        # The assembler orders the blocks (their priorities, ``context_assembly.py``), not this list.
        # About the person and their recent events are the wake's sections (Mind B, phase 15: one form for both
        # turns). The clock's line opens the instructions' "## Replying" (phase 16), and the rule on a skill in use
        # closes it while the conversation has one in use before this turn.
        blocks = [
            block
            for block in (
                instructions_block(self.prefs.chat_instructions(), name, now_line(now, person.last_talked,
                                            left_out_line(len(earlier), chat_history.began(earlier))),
                                   skills.loaded_names, manners=self.prefs.manners()),
                tools_block(list(state.get("tool_lines") or [])),
                # The answer's form; the feeling is one of its fields while the mind names it (Row 1 - Body)
                output_format_block(fields_form(ReplyForm, () if state.get("feelings") else FEELING_FIELDS), name),
                knowledge_block(sources),
                memory_block(memories, self.prefs.memory_recall_render(), note=str(state.get("memory_note") or ""),
                             ended=ended),
                memory_grounding_block(has_memory=bool(memories), ended=ended, name=name),
                citation_block(
                    has_sources=bool(sources),
                    cite_enabled=self.prefs.cite_sources(),
                ),
                shared_block("about_you", wake_prompt.about_section(name, skills.about, now.date(),
                                                                    looks_up=looks_up)),
                shared_block("recent_events", wake_prompt.recent_events_section(name, person.items, now.date())),
                skills_block(name, skills.rows),
            )
            if block is not None
        ]
        turn_context, after = self._assembler.around_message(blocks=blocks)
        source_names = ",".join(block.source for block in sorted(blocks, key=lambda b: b.priority)) or "none"
        observe(
            input=(
                f"knowledge: {len(sources)} · "
                f"memories: {len(state.get('retrieved_memories') or [])}"
                + _shown_counts(person, skills)
                + (f" · earlier messages not shown: {len(earlier)}" if earlier else "")
            ),
            decision=("composed", source_names),
            output=f"blocks: {source_names} · chars={len(turn_context) + len(after)}",
        )
        return {"turn_context": turn_context, "turn_context_after": after, "skills_loaded": skills.loaded_ids,
                "cache_marks": cache_marks.for_reply()}

    def _wake_message(self, state: GraphState, person: TurnPerson, skills: TurnSkills, *, name: str,
                      today: date) -> dict[str, Any]:
        """A wake's context: its way in's sections (the instruction, the conversation's status and history), with
        what Hiro knows about the person, their recent events and the skills in the wake's own form, sent as the
        turn's one user message. No ``turn_context`` is left to add: the model reads no "Last User Message"."""
        blocks = [
            block
            for block in (
                *(ContextBlock(**added) for added in state.get("way_in_blocks") or []),
                wake_prompt.block("about", wake_prompt.about_section(name, skills.about, today)),
                wake_prompt.block("recent_events", wake_prompt.recent_events_section(name, person.items, today)),
                wake_prompt.block("skills", wake_prompt.skills_section(name, skills.rows)),
            )
            if block is not None
        ]
        message = self._assembler.assemble(blocks=blocks)
        marks = cache_marks.for_wake(wake_prompt.kept_ends(blocks, self._assembler.assemble),
                                     self.prefs.wake_every_min())
        source_names = ",".join(block.source for block in sorted(blocks, key=lambda b: b.priority)) or "none"
        observe(input=f"wake{_shown_counts(person, skills)}", decision=("composed", source_names),
                output=f"blocks: {source_names} · chars={len(message)}")
        return {"messages": [HumanMessage(content=message)], "turn_context": "", "turn_context_after": "",
                "cache_marks": marks, "skills_loaded": skills.loaded_ids,
                "turn_shown": shown_of(person, skills, name=name, today=today)}

    async def _turn_memories(self, state: GraphState, now: datetime) -> tuple[TurnPerson, TurnSkills]:
        """What the turn is shown of its person and of the skills (Mind B), read off the loop with one read of the
        conversation. Nothing while memory is off: the two memories and the skills follow memory's own setting."""
        from ....services.skills import registry

        if not registry.on(self.prefs.current):
            return TurnPerson(), TurnSkills()
        person, skills = await asyncio.to_thread(
            _memories, Path(self.services.workspace_path), channel_id=int(state.get("chat_channel_id") or 0),
            current_id=str(state.get("inbound_id") or ""), user_id=int(state.get("data_user_id") or 0),
            character_id=str(state.get("character_id") or ""), quiet=self.prefs.quiet_gap(), now=now, wake=self._wake)
        # The running turn's set starts with the skills in use before it: skill_read answers "already loaded" for
        # those, and the turn adds what it reads and takes out what it leaves (``services/skills/loaded.py``)
        turn = loaded.current()
        if turn is not None:
            turn.before.update(skills.loaded_ids)
        if skills.loaded_ids:
            log.fineinfo(f"Skills: {', '.join(skills.loaded_names)} in use in this conversation",
                         skills=skills.loaded_ids, chat_channel_id=int(state.get("chat_channel_id") or 0))
        return person, skills


def _shown_counts(person: TurnPerson, skills: TurnSkills) -> str:
    """What a turn was shown of the skills and the person, for its ledger row: counts only, never their words. A house
    with no skill, and a person Hiro knows nothing of, add nothing, so their rows stay as they were."""
    facts = sum(len(heading.facts) for heading in skills.about)
    return ((f" · skills: {len(skills.rows)}, loaded: {', '.join(skills.loaded_names) or 'none'}" if skills.rows else "")
            + (f" · about: {facts} fact(s) · on mind: {len(person.items)}" if facts or person.items else ""))


def _memories(workspace_path: Path, *, channel_id: int, current_id: str, user_id: int, character_id: str,
              quiet: timedelta, now: datetime, wake: bool = False) -> tuple[TurnPerson, TurnSkills]:
    """The turn's person and skills (blocking), from one read of the conversation."""
    rows = conversation_rows(workspace_path, channel_id, current_id)
    person = turn_person(workspace_path, rows=rows, user_id=user_id, character_id=character_id, now=now)
    return person, turn_skills(workspace_path, rows=rows, channel_id=channel_id, user_id=user_id,
                               character_id=character_id, quiet=quiet, now=now, about=person.groups, wake=wake)
