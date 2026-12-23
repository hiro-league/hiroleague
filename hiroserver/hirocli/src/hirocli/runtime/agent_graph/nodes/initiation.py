"""Initiation node group — the two steps of the initiation turn that are its own (Hiro Row 1 - Mind B).

The initiation turn runs on the conversation turn's own nodes with a second way in (``chat.py``,
``ChatAgentGraph.build_initiation``): Hiro wakes for a person with nobody writing to it, and decides whether this is
a good moment to start a conversation. It has its own prompt (``wake_prompt.py``, Mind B phase 12): a system message
and one user message, then its own tool rounds; none of a reply's text reaches it.

- ``wake_in`` — the way in. It reads the conversation once for what only a wake is shown and hands the user
  message's own sections to the context: the instruction (``initiation.prompt``, with Hiro's manners, the
  person's name and the answer's form), the conversation's status (now, the last message, the house's limits with today's counts, Hiro's
  last starts) and its history as a transcript with times. The context step adds what Hiro knows about the person,
  their recent events and the skills (``nodes/context.py``), and sends it all as the turn's one user message.
- ``decide`` — the ending. The model's last words are read as a :class:`Decision`: speak, with the one message,
  where it is going, what it asks and the skill it comes from, or stay quiet with the reason. The skill it names and
  the question go in the wake's stamp, and are kept once the message is sent (``services/skills/uses.py``); a name that
  is no skill is logged and recorded as none.

Nothing here sends, speaks or writes: the decision is the turn's whole result, and what it becomes is the wake's
(``services/initiation/wakes.py``). The prompt is the turn's own and is never saved to the chat.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.timestamps import parse_iso8601_utc
from hiro_memory.ledger import graph_logged, observe
from hiro_memory.replies import normalize_reply_content
from langchain_core.messages import AIMessage, AnyMessage
from pydantic import BaseModel, Field, ValidationError

from ....domain.expression import ACTION_WHEN_WORDS, ACTION_WORDS, FEELING_WORDS, STRENGTH_WORDS, STRIP_WORDS, WHEN_BEFORE
from ....domain.said import STARTED, said_of
from ....services.ai_ask.structured import fields_form
from .. import chat_history, wake_prompt
from ..context_assembly import THE_PERSON
from ..node_group import NodeGroup
from ..state import GraphState
from ..wake_prompt import HouseLimits, LastMessage, Start
from ...chat_writer import PERSON_NAME_METADATA_KEY
from .context import conversation_rows, house_now

if TYPE_CHECKING:
    from ....services.skills.registry import Skill

log = Logger.get("AGENT.GRAPH")

# Hiro's last starts the turn is shown, the newest last
STARTS_SHOWN = 5
# The conversation's last messages kept for the wake's record (the turn itself reads its whole window)
RECENT_KEPT = 8
# Where ``speak``'s description names the fields a message fills: they depend on whether the feeling is asked for
_SPEAK_FILLS = "<the message's fields>"


class Decision(BaseModel):
    """What the initiation turn answers: speak or stay quiet, and with what. The descriptions are the prompt's (the
    answer's form is built from them by :func:`decision_form`, ``{name}`` filled in). ``feeling``, ``strength``, the
    strip's sign and the action are asked for only while the character's feelings are on (Hiro Row 1 - Body)."""

    speak: bool = Field(description="Whether to write to {name} now. True: fill " + _SPEAK_FILLS + ". False: fill "
                                    "silence_reason only")
    message: str = Field(default="", description="The one message, as you would text it")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=WHEN_BEFORE, description=ACTION_WHEN_WORDS)
    intent: str = Field(default="", description='Where you are going with it, in a few words ("how the exam went", '
                                                '"just saying hi"); you read it again when {name} answers')
    asks: str = Field(default="", description='What the message asks {name}, in a few words ("what they are '
                                              'reading"). Empty when it asks nothing')
    skill: str = Field(default="", description='The name of the skill the message comes from, as "Skills" lists it; '
                                               "empty when it comes from no skill")
    why_now: str = Field(default="", description="Why this moment, in a few words")
    worth_hours: float = Field(default=0, description="For how many hours it is still worth sending if it has to "
                                                      'wait: a few for a "good morning", a day or two for asking how '
                                                      "an exam went")
    silence_reason: str = Field(default="", description="Why you stay quiet, in a few words")


_FEELING_FIELDS = ("feeling", "strength", "strip", "action", "action_when")


def decision_form(feelings: bool) -> str:
    """The decision's form as the wake's prompt shows it: with the feeling, its strength, the strip's sign and the
    action while the character's feelings are on, without them (and without their names in ``speak``) while they are
    off. Pure."""
    fills = "message, feeling, strength, strip, action, action_when, intent, asks, skill, why_now and worth_hours" \
        if feelings else \
        "message, intent, asks, skill, why_now and worth_hours"
    form = fields_form(Decision, () if feelings else _FEELING_FIELDS)
    return form.replace(_SPEAK_FILLS, fills)


class UnreadableDecision(ValueError):
    """The turn's last words hold no decision to read: nothing is sent."""


def last_starts(rows: list[dict[str, Any]], most: int = STARTS_SHOWN, off: Collection[str] = ()) -> list[Start]:
    """The conversations Hiro started in ``rows`` (oldest first), the newest ``most``: a start is answered when the
    person wrote after it, and its skill is the one its stamp names, unless the owner switched it ``off`` since.
    Pure."""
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
        skill = "" if stamp.get("skill") in off else str(stamp.get("skill_name") or stamp.get("skill") or "")
        found.append(Start(when, " ".join(str(row.get("body") or "").split()), str(stamp.get("intent") or ""),
                           answered, skill))
    return found[-most:]


def last_message(rows: list[dict[str, Any]]) -> LastMessage | None:
    """The conversation's last message, the person's or Hiro's; None with none, or when its time can't be read.
    Pure."""
    if not rows:
        return None
    try:
        at = parse_iso8601_utc(str(rows[-1].get("created_at") or ""))
    except ValueError:  # a message with no readable time: the status says nothing of it
        return None
    return LastMessage(by_person=str(rows[-1].get("sender_type") or "") == "user", at=at)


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


def _skill_named(workspace_path: Path, named: str) -> "Skill | None":
    """The skill a name stands for (blocking: the skills are files); None for no skill of that name."""
    from ....services.skills import registry

    return registry.find(registry.for_hiro(workspace_path), named) if named else None


@dataclass(frozen=True)
class _Read:
    """What a wake reads of its conversation and of the gate, once."""

    starts: list[Start] = field(default_factory=list)
    last: LastMessage | None = None
    limits: HouseLimits = field(default_factory=HouseLimits)
    transcript: list[str] = field(default_factory=list)
    recent: list[dict[str, Any]] = field(default_factory=list)


def _read(workspace_path: Path, *, channel_id: int, character_id: str, person_id: str, name: str, limits: Any,
          now: datetime, window: int, quiet: timedelta | None, live: frozenset[str],
          skills_off: Collection[str] = ()) -> _Read:
    """The conversation, the house's limits with today's counts, and the history a reply would read (blocking).

    The counts are the gate's own (``StartedToday``), read the way it reads them, so the prompt and the gate never
    count apart. The history is a reply's window, with every exchange since the first skill in use was read while the
    skills are on (``quiet``), each one's text where it was read; those whose conversation went quiet are ended
    first."""
    from ...permission_gate import StartedToday

    rows = conversation_rows(workspace_path, channel_id, "")
    started = StartedToday(workspace_path, person_id, now)
    counted = HouseLimits(gap_hours=float(limits.gap_hours), most_per_day=int(limits.most_per_day),
                          most_unanswered=int(limits.most_unanswered), started_today=started.count,
                          unanswered_today=started.unanswered)
    if quiet is None:
        shown = chat_history.window(rows, window)
        lines = chat_history.transcript(shown, name, live)
    else:
        skills = chat_history.with_skills(workspace_path, channel_id, character_id, rows, quiet, now)
        shown = chat_history.window(rows, window, skills.keep)
        lines = chat_history.transcript(shown, name, live, skills)
    recent = [{"user": chat_history._is_user(r), "at": str(r.get("created_at") or ""),
               "words": " ".join(str(r.get("body") or "").split())} for r in shown[-RECENT_KEPT:]]
    return _Read(starts=last_starts(rows, off=skills_off), last=last_message(rows), limits=counted, transcript=lines, recent=recent)


class InitiationNodes(NodeGroup):
    """The initiation turn's own nodes: its way in and its ending."""

    @graph_logged(captures={"decision"}, on_error="raise")
    async def wake_in_node(self, state: GraphState) -> dict[str, Any]:
        """The wake's way in: the user message's own sections (the instruction, the conversation's status, its
        history), for the context to send with what it adds."""
        from ....services.skills import registry

        prefs = self.prefs.current
        name = str((state.get("routing_metadata") or {}).get(PERSON_NAME_METADATA_KEY) or "")
        now = house_now()
        read = await asyncio.to_thread(
            _read, Path(self.services.workspace_path), channel_id=int(state.get("chat_channel_id") or 0),
            character_id=str(state.get("character_id") or ""), person_id=str(state.get("person_id") or ""),
            name=name or THE_PERSON, limits=prefs.limits, now=now, window=self.prefs.history_window(),
            # With the skills on, those in use show their texts where they were read
            quiet=self.prefs.quiet_gap() if registry.on(prefs) else None,
            live=frozenset(state.get("live_tools") or []), skills_off=prefs.chat.skills_off)
        setting = str(getattr(getattr(prefs, "initiation", None), "prompt", "") or "")
        opening = wake_prompt.instruction(setting, name, decision_form(bool(state.get("feelings"))),
                                          manners=self.prefs.manners())
        blocks = [b for b in (
            wake_prompt.block("instruction", opening),
            wake_prompt.block("status", wake_prompt.status_section(name, now=now, last=read.last, limits=read.limits,
                                                                   starts=read.starts)),
            wake_prompt.block("history", wake_prompt.history_section(name, read.transcript)),
        ) if b is not None]
        reaching_out = str(state.get("reaching_out") or "").strip()
        observe(input=f"wake · history: {len(read.transcript)} message(s)", decision=("woke", "ok"),
                output=f"last starts: {len(read.starts)} · instruction chars={len(opening)}")
        return {
            "way_in_blocks": [vars(b) for b in blocks],
            "way_in_shown": {
                "reaching_out": reaching_out,
                "starts": [{"at": s.at.isoformat(), "words": s.words, "intent": s.intent, "answered": s.answered}
                           for s in read.starts],
                "recent": read.recent,
            },
        }

    @graph_logged(captures={"decision"}, on_error="raise")
    async def decide_node(self, state: GraphState) -> dict[str, Any]:
        """The turn's ending: its last words read as a decision, with the skill it names. An answer that can't be
        read fails the turn, and nothing is sent."""
        messages: list[AnyMessage] = list(state.get("messages", []) or [])
        last = messages[-1] if messages else None
        text = normalize_reply_content(last.content) if isinstance(last, AIMessage) else ""
        observe(input=f"answer chars={len(text)}")
        try:
            decision = read_decision(text)
        except UnreadableDecision as exc:
            observe(fail={"code": "unreadable_decision", "message": str(exc)})
            raise
        speaks = bool(decision.speak and decision.message.strip())
        # A quiet decision records no skill: a skill is followed only by a message written with it
        named = " ".join(decision.skill.split()) if speaks else ""
        skill = await asyncio.to_thread(_skill_named, Path(self.services.workspace_path), named)
        if named and skill is None:
            log.warning(f"⚠️ Initiation: the turn names the skill {named!r}, which isn't one — its message goes "
                        "with no skill", chat_channel_id=int(state.get("chat_channel_id") or 0))
        observe(decision=("speak" if speaks else "quiet", skill.id if skill else "no_skill"),
                output=f"message: {decision.message.strip()}" if speaks else
                f"quiet: {decision.silence_reason.strip()}")
        # The skill as the wake's stamp keeps it: the known skill's id, "" for none. The feeling is the decision's only
        # while the character's feelings are on: off, the turn wasn't asked for one
        kept = decision.model_dump(exclude=None if state.get("feelings") else set(_FEELING_FIELDS))
        return {"decision": {**kept, "skill": skill.id if skill else ""}}
