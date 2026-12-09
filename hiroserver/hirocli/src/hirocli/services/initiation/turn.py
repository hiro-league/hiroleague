"""The initiation turn (Hiro Row 1 - Mind B): the character deciding, with nobody writing to it, whether this is a
good moment to say something to a person, and writing the one message when it is.

It is the conversation turn's reasoning with a second way in: the character's own text, the conversation's history
read from the chat as every turn reads it, and the block every turn is shown (the clock and the silence, About you,
what is on the person's mind, the skills with their status), built by the same builders
(``runtime/agent_graph/context_assembly.py``). To that it adds Hiro's last starts with how each was received, and
the owner's instruction (``initiation.prompt``).

**What a turn with no person may use:** it only reads, and it reads only what it is shown. It has none of Hiro's
tools: nobody is there to approve an action, and it never searches long-term memory (there is no message to search
with). The one thing it may take up is a skill, by naming it: code then reads the skill's text (the registry, with
no AI call) and asks once more, with the text, for the message.

One AI call (two when it follows a skill), the "Initiation turn" job (``initiation.profile``, falling back to Hiro's
chat profile), through the AI gate, with structured output. The calls are spent as something Hiro started for the
person, so the permission gate's most-spent limit counts them. It writes and sends nothing: what its decision
becomes is the wake's (``wakes.py``).

A call that can't be made or an answer that can't be read is an :class:`InitiationError` with words for a person:
``waits`` says the call wasn't made (no model now, an AI limit used).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import dated_datetime, parse_iso8601_utc
from pydantic import BaseModel, Field, ValidationError

from ...domain.person_memory import Group, Item
from ...domain.said import STARTED, USE_STARTED, said_of
from ...runtime.agent_graph import chat_history
from ...runtime.agent_graph.context_assembly import (
    ContextAssembler,
    ContextBlock,
    about_block,
    now_block,
    on_mind_block,
    skills_block,
)
from ..ai_ask import structured
from ..skills.registry import Skill

log = Logger.get("SVC.INITIATION.TURN")

JOB = "initiation"
# Hiro's last starts the turn is shown, the newest last
STARTS_SHOWN = 5
# The conversation's last messages kept on the wake's record, for the owner (the turn itself reads its history)
RECENT_KEPT = 8

_SKILLS_INTRO = (
    "What you do on purpose, each with when it applies and where it stands with this person. To follow one, name it "
    "in your answer and write no message yet: you are then given its text."
)
_STARTS_HEADING = "## Your last starts"
_STARTS_INTRO = "The conversations you started lately, and whether each got an answer."
_SKILL_HEADING = "## The skill you follow: {name}"
_SKILL_CLOSING = "Write your message now, the way this skill says. Name the skill again in your answer."
# Under the block every turn is shown, and over the instruction: the turn's own blocks
_PRIORITY_STARTS = 18
_PRIORITY_SKILL = 19


class Decision(BaseModel):
    """What the initiation turn answers: speak or stay quiet, and with what."""

    speak: bool = Field(description="Whether to say something to the person now")
    reason: str = Field(default="", description="When you stay quiet: why, in a few words")
    message: str = Field(default="", description="When you speak: the one short message, as you would text it")
    skill: str = Field(default="", description="The skill you follow, by its name; empty for none")
    intent: str = Field(default="", description="Where you are going with it, in a few words")
    why_now: str = Field(default="", description="Why this moment, in a few words")
    worth_hours: float = Field(default=0, description="How many hours the message is still worth sending if it waits")


class InitiationError(Exception):
    """The initiation turn gave no decision to use: ``words`` say why, for a person; nothing is sent. ``waits``: the
    call wasn't made, and may be later; ``limit``: because an AI limit is used."""

    def __init__(self, words: str, *, waits: bool = False, limit: bool = False) -> None:
        super().__init__(words)
        self.words = words
        self.waits = waits
        self.limit = limit


# Why the turn has no model to run now, in words for a person (``services/ai_ask/structured.py``)
_NO_MODEL = {
    structured.NO_AI: "The initiation turn is off: this workspace has no AI set up.",
    structured.NO_PROFILE: "The initiation turn is off: it has no AI profile whose provider is set up.",
    structured.CANT_BUILD: "The initiation turn is off: its model can't be used.",
}


@dataclass(frozen=True)
class Start:
    """One conversation Hiro started: when, its words, where it was going, and whether the person answered."""

    at: datetime
    words: str
    intent: str = ""
    answered: bool = False


@dataclass(frozen=True)
class Shown:
    """What one initiation turn is shown, read once (:func:`read`)."""

    now: datetime
    person: str
    character: str
    system: str  # the character's own text
    last_talked: datetime | None = None
    groups: list[Group] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    skills: list[Skill] = field(default_factory=list)
    skill_lines: list[str] = field(default_factory=list)
    starts: list[Start] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)  # the history's window, as the chat keeps it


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


def read(workspace_path: Path, *, user_id: int, channel: Any, person: str, now: datetime, prefs: Any) -> Shown:
    """Everything the turn is shown for one person, in their conversation with the character (blocking): one read of
    the chat, the two memories and the skills as every turn reads them, and the character's own text."""
    from ...domain.character import effective_character_system_prompt, load_character_from_disk
    from ...runtime.agent_graph.nodes.context import conversation_rows, turn_person, turn_skills
    from ..skills import registry

    character = load_character_from_disk(workspace_path, channel.character_id)
    rows = conversation_rows(workspace_path, int(channel.id), "")
    quiet = timedelta(minutes=int(prefs.memory.extraction.session_gap_minutes))
    known = registry.on(prefs)  # the two memories and the skills follow memory's own setting
    turn = turn_person(workspace_path, rows=rows, user_id=user_id if known else 0,
                       character_id=channel.character_id, now=now)
    skills = registry.load(workspace_path) if known else []
    lines = turn_skills(workspace_path, rows=rows, user_id=user_id, character_id=channel.character_id,
                        quiet=quiet, now=now).lines if known else []
    return Shown(now=now, person=person, character=character.name,
                 system=effective_character_system_prompt(character), last_talked=turn.last_talked,
                 groups=turn.groups, items=turn.items, skills=skills, skill_lines=lines, starts=last_starts(rows),
                 rows=chat_history.window(rows, int(prefs.chat.max_messages)))


def _starts_block(starts: list[Start]) -> ContextBlock | None:
    if not starts:
        return None
    lines = [f"- {dated_datetime(s.at)}: \"{s.words}\" · {'answered' if s.answered else 'no answer'}" for s in starts]
    return ContextBlock(source="last_starts", heading=_STARTS_HEADING, body="\n".join([_STARTS_INTRO, *lines]),
                        priority=_PRIORITY_STARTS)


def _skill_block(skill: Skill | None) -> ContextBlock | None:
    if skill is None:
        return None
    return ContextBlock(source="skill", heading=_SKILL_HEADING.format(name=skill.name),
                        body=f"{skill.text.strip()}\n\n{_SKILL_CLOSING}", priority=_PRIORITY_SKILL)


def context_text(shown: Shown, skill: Skill | None = None) -> str:
    """What the turn is told beside its instruction, in the order every turn is shown it: the clock and the silence,
    About the person, what is on their mind, the skills, then its last starts and the skill it follows. Pure."""
    blocks = [b for b in (
        now_block(shown.now, shown.last_talked),
        about_block(shown.person, shown.groups),
        on_mind_block(shown.person, shown.items, shown.now.date()),
        skills_block(shown.skill_lines, _SKILLS_INTRO),
        _starts_block(shown.starts),
        _skill_block(skill),
    ) if b is not None]
    return ContextAssembler().assemble(blocks=blocks)


def record_of(shown: Shown) -> dict[str, Any]:
    """What the turn was shown, as the wake's record keeps it for the owner."""
    from ...domain.mind_records import stamp

    return {
        "last_talked": stamp(shown.last_talked) if shown.last_talked else "",
        "about": [{"group": g.name, "facts": [f.fact for f in g.facts]} for g in shown.groups if g.facts],
        "mind": [i.what for i in shown.items],
        "skills": shown.skill_lines,
        "starts": [{"at": stamp(s.at), "words": s.words, "answered": s.answered} for s in shown.starts],
        "recent": [{"who": shown.person if chat_history._is_user(r) else shown.character,
                    "at": str(r.get("created_at") or ""), "words": " ".join(str(r.get("body") or "").split())}
                   for r in shown.rows[-RECENT_KEPT:]],
    }


def _model(workspace_path: Path) -> tuple[Any, str, str]:
    """The job's model, asked for :class:`Decision` (blocking); InitiationError when the job has none to run now."""
    try:
        return structured.job_model(workspace_path, JOB, Decision, what="the initiation turn")
    except structured.NoJobModel as exc:
        if exc.why == structured.LIMIT:
            raise InitiationError(f"The initiation turn waits: its AI limit is used ({exc.detail}).", waits=True,
                                  limit=True) from exc
        raise InitiationError(_NO_MODEL[exc.why], waits=True) from exc


async def decide(workspace_path: Path, shown: Shown, *, for_person: str, skill: Skill | None = None) -> Decision:
    """The turn's decision for what it is ``shown``; with ``skill``, the one it named, its text is shown too and it
    writes the message. ``for_person``: the person's id, who the call is spent for. InitiationError when there is no
    decision to use (logged here, once)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from ...runtime.preferences_runtime import preferences_runtime_for
    from ..ai_ask.gate import GateLimitReached, spending

    prompt = preferences_runtime_for(workspace_path).current.initiation.prompt
    text = f"{context_text(shown, skill)}\n\n{prompt.strip()}"
    with story.step("initiation.turn", area="INITIATION", line=False, skill=skill.id if skill else ""):
        try:
            # Off the loop: resolving reads AI usage for a profile's limits, and building sets a provider client up
            model, model_id, form = await asyncio.to_thread(_model, workspace_path)
        except InitiationError as exc:
            log.info(f"Initiation: no turn for {shown.person} — {exc.words}")
            raise
        started = time.perf_counter()
        try:
            # Spent as something Hiro started for this person: the gate's most-spent limit reads this use back
            with spending(use=USE_STARTED, person_id=for_person, label="Initiation turn"):
                result = await model.ainvoke([SystemMessage(content=shown.system),
                                              *chat_history.to_messages(shown.rows),
                                              HumanMessage(content=text + form)])
            decision = structured.parsed(result, Decision)
        except GateLimitReached as exc:
            # Expected: its profile, and every backup, reached its AI limit (each call is checked)
            log.warning(f"⚠️ Initiation: no turn for {shown.person} — the AI limit is used", model=model_id,
                        why=exc.why)
            raise InitiationError(f"The initiation turn waits: its AI limit is used ({exc.why}).", waits=True,
                                  limit=True) from exc
        except (ValueError, ValidationError) as exc:
            log.warning(f"⚠️ Initiation: the turn's answer can't be read — nothing sent to {shown.person}",
                        model=model_id, error_type=type(exc).__name__,
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise InitiationError("The initiation turn's answer couldn't be read, so nothing was sent.") from exc
        except Exception as exc:  # the provider failed (a paid call that may have run); logged here, once
            log.warning(f"⚠️ Initiation: the turn's AI call failed — nothing sent to {shown.person}", model=model_id,
                        error_type=type(exc).__name__, error=str(exc),
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise InitiationError("The initiation turn's AI couldn't be reached, so nothing was sent.") from exc
    log.info(f"Initiation: the turn for {shown.person} {'speaks' if decision.speak else 'stays quiet'}",
             model=model_id, skill=decision.skill, elapsed_ms=int((time.perf_counter() - started) * 1000))
    return decision


__all__ = ["JOB", "Decision", "InitiationError", "Shown", "Start", "context_text", "decide", "last_starts", "read",
           "record_of"]
