"""Initiation node group — the two steps of the initiation turn that are its own (Hiro Row 1 - Mind B).

The initiation turn is the conversation turn's reasoning with a second way in (``chat.py``,
``ChatAgentGraph.build_initiation``): Hiro wakes for a person with nobody writing to it, and decides whether this is
a good moment to say something. Everything between these two steps is the reply's own nodes.

- ``wake_in`` — the way in. Nobody wrote, so the turn opens on its own instruction (``initiation.prompt``) where a
  reply opens on the person's words, with the answer's form. It reads the conversation once for what only a wake is
  shown, Hiro's last starts with where each was going and whether it was answered, and hands them to the context as
  a block, with the character's own text on how it reaches out when it has one.
- ``decide`` — the ending. The model's last words are read as a :class:`Decision`: speak, with the one message and
  where it is going, or stay quiet with the reason. The skill the turn followed is the one it read with
  ``skill_read`` in this turn, never one it only names.

Nothing here sends, speaks or writes: the decision is the turn's whole result, and what it becomes is the wake's
(``services/initiation/wakes.py``). The instruction is the turn's own and is never saved to the chat.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.timestamps import dated_datetime, parse_iso8601_utc
from hiro_memory.ledger import graph_logged, observe
from hiro_memory.replies import normalize_reply_content
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from pydantic import BaseModel, Field, ValidationError

from ....domain.said import STARTED, said_of
from ....services.ai_ask.structured import form_of
from ....services.skills.loaded import SKILL_PARAM, TOOL_NAME
from .. import chat_history
from ..context_assembly import ContextBlock
from ..graph_kit import tool_call_args, tool_call_name
from ..node_group import NodeGroup
from ..state import GraphState
from .context import conversation_rows

if TYPE_CHECKING:
    from ....services.skills.registry import Skill

log = Logger.get("AGENT.GRAPH")

# Hiro's last starts the turn is shown, the newest last
STARTS_SHOWN = 5
# The conversation's last messages kept for the wake's record (the turn itself reads its history)
RECENT_KEPT = 8

_STARTS_HEADING = "## Your last starts"
_STARTS_INTRO = "The conversations you started lately: where you were going with each, and whether it got an answer."
_REACHING_OUT_HEADING = "## How you reach out"
# After the block every turn is shown (the clock, the person's two memories): how the character reaches out, which
# changes rarely, then its last starts
_PRIORITY_REACHING_OUT = 17
_PRIORITY_STARTS = 18


class Decision(BaseModel):
    """What the initiation turn answers: speak or stay quiet, and with what."""

    speak: bool = Field(description="Whether to say something to the person now")
    reason: str = Field(default="", description="When you stay quiet: why, in a few words")
    message: str = Field(default="", description="When you speak: the one short message, as you would text it")
    intent: str = Field(default="", description="Where you are going with it, in a few words")
    why_now: str = Field(default="", description="Why this moment, in a few words")
    worth_hours: float = Field(default=0, description="How many hours the message is still worth sending if it waits")


class UnreadableDecision(ValueError):
    """The turn's last words hold no decision to read: nothing is sent."""


@dataclass(frozen=True)
class Start:
    """One conversation Hiro started: when, its words, where it was going, and whether the person answered."""

    at: datetime
    words: str
    intent: str = ""
    answered: bool = False


def last_starts(rows: list[dict[str, Any]], most: int = STARTS_SHOWN) -> list[Start]:
    """The conversations Hiro started in ``rows`` (oldest first), the newest ``most``: a start is answered when the
    person wrote after it. Pure."""
    found: list[Start] = []
    for at, row in enumerate(rows):
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        said = said_of(meta)
        if said.get("kind") != STARTED.name:
            continue
        try:
            when = parse_iso8601_utc(str(row.get("created_at") or ""))
        except ValueError:  # a start with no readable time is no use to the turn
            continue
        stamp = said.get("stamp") if isinstance(said.get("stamp"), dict) else {}
        answered = any(str(r.get("sender_type") or "") == "user" for r in rows[at + 1:])
        found.append(Start(when, " ".join(str(row.get("body") or "").split()), str(stamp.get("intent") or ""),
                           answered))
    return found[-most:]


def starts_block(starts: list[Start]) -> ContextBlock | None:
    """Hiro's last starts as the turn reads them; None with no start. Pure."""
    if not starts:
        return None
    lines = [f"- {dated_datetime(s.at)}: \"{s.words}\"{' · to: ' + s.intent if s.intent else ''} · "
             f"{'answered' if s.answered else 'no answer'}" for s in starts]
    return ContextBlock(source="last_starts", heading=_STARTS_HEADING, body="\n".join([_STARTS_INTRO, *lines]),
                        priority=_PRIORITY_STARTS)


def reaching_out_block(text: str) -> ContextBlock | None:
    """The character's own text on how it starts a conversation, as the turn reads it; None when it has none.
    Pure."""
    text = text.strip()
    if not text:
        return None
    return ContextBlock(source="reaching_out", heading=_REACHING_OUT_HEADING, body=text,
                        priority=_PRIORITY_REACHING_OUT)


def read_decision(text: str) -> Decision:
    """The decision out of the turn's last words: the JSON object in them (a model may put a code fence or a word of
    its own around it). UnreadableDecision when there is none to read. Pure."""
    first, last = text.find("{"), text.rfind("}")
    if first < 0 or last <= first:
        raise UnreadableDecision("the answer holds no JSON object")
    try:
        return Decision.model_validate_json(text[first:last + 1])
    except ValidationError as exc:
        raise UnreadableDecision(f"the answer is no decision ({exc.error_count()} error(s))") from exc


def skill_named(messages: list[AnyMessage]) -> str:
    """The skill this turn last read with ``skill_read``, as the model named it (a read that answered "already
    loaded" counts: the skill is the conversation's); "" when it read none. Only this turn's own calls count: those
    after its instruction, the last human message. Pure."""
    turn_from = max((at for at, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1) + 1
    for message in reversed(messages[turn_from:]):
        if not isinstance(message, AIMessage):
            continue
        for call in reversed(message.tool_calls or []):
            if tool_call_name(call) == TOOL_NAME:
                return str(tool_call_args(call).get(SKILL_PARAM) or "").strip()
    return ""


def _skill_read(workspace_path: Path, named: str) -> "Skill | None":
    """The skill a name stands for (blocking: the skills are files); None for no skill of that name."""
    from ....services.skills import registry

    return registry.find(registry.load(workspace_path), named) if named else None


def _conversation(workspace_path: Path, channel_id: int, window: int) -> tuple[list[Start], list[dict[str, Any]]]:
    """Hiro's last starts in the conversation, and its last messages for the wake's record (blocking)."""
    rows = conversation_rows(workspace_path, channel_id, "")
    recent = [{"user": chat_history._is_user(r), "at": str(r.get("created_at") or ""),
               "words": " ".join(str(r.get("body") or "").split())}
              for r in chat_history.window(rows, window)[-RECENT_KEPT:]]
    return last_starts(rows), recent


class InitiationNodes(NodeGroup):
    """The initiation turn's own nodes: its way in and its ending."""

    @graph_logged(captures={"decision"}, on_error="raise")
    async def wake_in_node(self, state: GraphState) -> dict[str, Any]:
        """The wake's way in: the instruction that opens the turn, and what only a wake is shown, for its context:
        how the character reaches out, and Hiro's last starts."""
        channel_id = int(state.get("chat_channel_id") or 0)
        starts, recent = await asyncio.to_thread(_conversation, Path(self.services.workspace_path), channel_id,
                                                 self.prefs.history_window())
        instruction = str(getattr(getattr(self.prefs.current, "initiation", None), "prompt", "") or "").strip()
        reaching_out = str(state.get("reaching_out") or "").strip()
        blocks = [b for b in (reaching_out_block(reaching_out), starts_block(starts)) if b is not None]
        observe(input=f"wake · last messages: {len(recent)}", decision=("woke", "ok"),
                output=f"last starts: {len(starts)} · instruction chars={len(instruction)}")
        return {
            # Where a reply has the person's words: the turn's own instruction, with the form of its answer
            "user_text": f"{instruction}\n\n{form_of(Decision)}",
            "way_in_blocks": [vars(b) for b in blocks],
            "way_in_shown": {
                "reaching_out": reaching_out,
                "starts": [{"at": s.at.isoformat(), "words": s.words, "intent": s.intent, "answered": s.answered}
                           for s in starts],
                "recent": recent,
            },
        }

    @graph_logged(captures={"decision"}, on_error="raise")
    async def decide_node(self, state: GraphState) -> dict[str, Any]:
        """The turn's ending: its last words read as a decision, with the skill it read. An answer that can't be read
        fails the turn, and nothing is sent."""
        messages: list[AnyMessage] = list(state.get("messages", []) or [])
        last = messages[-1] if messages else None
        text = normalize_reply_content(last.content) if isinstance(last, AIMessage) else ""
        observe(input=f"answer chars={len(text)}")
        try:
            decision = read_decision(text)
        except UnreadableDecision as exc:
            observe(fail={"code": "unreadable_decision", "message": str(exc)})
            raise
        named = skill_named(messages)
        skill = await asyncio.to_thread(_skill_read, Path(self.services.workspace_path), named)
        if named and skill is None:
            log.warning(f"⚠️ Initiation: the turn read the skill {named!r}, which isn't one — its message goes "
                        "with no skill", chat_channel_id=int(state.get("chat_channel_id") or 0))
        speaks = bool(decision.speak and decision.message.strip())
        if not speaks:
            # A fix: a quiet decision carries no skill's name. A skill is followed only by a message written with it,
            # and a wake that read one and stayed quiet showed it on the record as if it had
            skill = None
        observe(decision=("speak" if speaks else "quiet", skill.id if skill else "no_skill"),
                output=f"message: {decision.message.strip()}" if speaks else f"quiet: {decision.reason.strip()}")
        return {"decision": {**decision.model_dump(), "skill": skill.id if skill else ""}}
