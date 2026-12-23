"""Memory extraction's AI call (Hiro Row 1 - Mind B): the system's own AI, which reads a conversation's new exchanges
and returns edits to the two memories Hiro keeps of a person (``domain/person_memory.py``).

One AI call each run, the "Memory extraction" job (``memory.person.profile``, else the default profile),
through the AI gate, with structured output. Its prompt is the owner's (``memory.person.prompt``). It is given the
person, the character, today's date, the skills with what is worth remembering for each (their keep lines), the facts
under their skills and short-term memory as they stand (each fact and item with its id), the items that are over and
still kept (marked so, for the person's news of one to change it), the questions the character's
skills asked that still wait for an answer, the uses of a skill that touch the exchanges (each with its id and its
skill), and the new exchanges with their times; its answer is :class:`~hirocli.domain.person_memory.Edits`.

It writes nothing: what its edits mean for the store is ``person_memory.apply``, called by its job
(``extraction_jobs.py``). A call that can't be made or an answer that can't be read is an :class:`ExtractionError`
with words for a person: ``waits`` says the call wasn't made and may be later (no model now, an AI limit used), so
its job counts no failure.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import parse_iso8601_utc
from pydantic import ValidationError

from ...domain.person_memory import OUTCOME_NOT_KNOWN, OVER, Edits, Fact, Group, Item, placed, spoken_words
from ...domain.skill_records import Entry
from ...domain.skill_uses import LEFT, SkillUse
from ..ai_ask import structured
from ..skills.registry import Skill

log = Logger.get("SVC.MEMORY.EXTRACTION")

JOB = "memory_extraction"


@dataclass(frozen=True)
class Said:
    """One line of the exchanges read: who said it, when (the house's time) and the words."""

    who: str
    at: datetime
    words: str


class ExtractionError(Exception):
    """Memory extraction gave no edits to use: ``words`` say why, for a person; nothing was written. ``waits``: the
    call wasn't made, and may be later."""

    def __init__(self, words: str, *, waits: bool = False, limit: bool = False) -> None:
        super().__init__(words)
        self.words = words
        self.waits = waits
        self.limit = limit


# Why memory extraction has no model to run now, in words for a person (``services/ai_ask/structured.py``)
_NO_MODEL = {
    structured.NO_AI: "Memory extraction is off: this workspace has no AI set up.",
    structured.NO_PROFILE: "Memory extraction is off: it has no AI profile whose provider is set up.",
    structured.CANT_BUILD: "Memory extraction is off: its model can't be used.",
}


def _spoken(thing: Fact | Item, person: str, character: str, today: datetime) -> str:
    """Who spoke of a thing, for memory extraction: both voices by name (Mind B, phase 9)."""
    words = spoken_words(thing, person=person, character=character, today=today.date(), short=True)
    return f" ({words})" if words else ""


def _over_words(item: Item) -> str:
    """The mark of an item that is over, with the day it ended; "" for one on the person's mind."""
    return f"over, ended {item.ended_on}" if item.state in OVER else ""


def _item_line(item: Item, person: str, character: str, today: datetime) -> str:
    parts = [f"[{item.id}] {item.kind}", item.weight]
    if item.own_date:
        parts.append(f"its own day {item.own_date}")
    parts.append(_over_words(item) or f"matters until {item.matters_until}")
    if item.state == OUTCOME_NOT_KNOWN:
        parts.append("outcome not known")
    return "- " + " · ".join(parts) + f": {item.what}" + _spoken(item, person, character, today)


def _when(at: str, form: str) -> str:
    """A kept time in the house's zone; "" when it can't be read (its line is listed without it)."""
    try:
        return parse_iso8601_utc(at).astimezone().strftime(form)
    except ValueError:
        return ""


def _skill_line(skill: Skill) -> str:
    """A skill and its keep line; the name alone for one that remembers nothing of its own."""
    return f"- {skill.name}: {skill.keep}" if skill.keep else f"- {skill.name}"


def _ask_line(ask: Entry, skills: Mapping[str, str]) -> str:
    on = _when(ask.started_at, "%Y-%m-%d")
    return f"- [{ask.id}] {skills.get(ask.skill, ask.skill)}: {ask.what}" + (f" (asked {on})" if on else "")


def _use_line(use: SkillUse, skills: Mapping[str, str], character: str) -> str:
    since = _when(use.began, "%a %Y-%m-%d %H:%M")
    if use.open:
        stands = "goes on"
    else:
        stands = f"left by {character}" if use.how == LEFT else f"went quiet {_when(use.ended, '%Y-%m-%d')}".rstrip()
    return f"- [{use.id}] {skills.get(use.skill, use.skill)}" + (f", since {since}" if since else "") + f": {stands}"


def context_text(*, person: str, character: str, today: datetime, groups: list[Group], items: list[Item],
                 said: list[Said], asks: list[Entry] | None = None, uses: list[SkillUse] | None = None,
                 skills: Sequence[Skill] = ()) -> str:
    """What memory extraction is told, besides its prompt: who, the day, the character's ``skills`` with their keep
    lines, the two notes as they stand with their ids and who spoke of each thing (each fact under its skill and its
    group; the items that are over among ``items``, marked so), the questions the character asked that still wait and
    the uses of a skill in these exchanges, each with its id and its skill, and the new exchanges, dated."""
    names = {s.id: s.name for s in skills}
    lines = [
        f"The person: {person}",
        f"The character: {character}",
        f"Today: {today.strftime('%A %Y-%m-%d')} (the house's date)",
        "",
    ]
    if skills:
        lines.append("THE CHARACTER'S SKILLS (each with its keep line):")
        lines += [_skill_line(s) for s in skills]
    else:
        lines.append("THE CHARACTER'S SKILLS: none")
    lines.append("")
    if groups:
        lines.append(f"ABOUT {person} (each fact with its id):")
        for group in groups:
            lines.append(placed(group.skill, group.name, names))
            lines += [f"- [{f.id}] {f.fact}{_spoken(f, person, character, today)}" for f in group.facts]
    else:
        lines.append(f"ABOUT {person}: nothing yet")
    lines.append("")
    if items:
        lines.append("ON THEIR MIND (each item with its id):")
        lines += [_item_line(i, person, character, today) for i in items]
    else:
        lines.append("ON THEIR MIND: nothing now")
    lines.append("")
    if asks:
        lines.append(f"QUESTIONS ASKED (what {character} asked {person} about themselves, still waiting; each with "
                     "its id and its skill):")
        lines += [_ask_line(a, names) for a in asks]
    else:
        lines.append("QUESTIONS ASKED: none waiting")
    if uses:
        lines += ["", f"SKILLS USED (each time {character} used one in these exchanges, with its id):"]
        lines += [_use_line(u, names, character) for u in uses]
    lines += ["", "THE NEW EXCHANGES:"]
    lines += [f"[{s.at.strftime('%a %Y-%m-%d %H:%M')}] {s.who}: {s.words}" for s in said]
    return "\n".join(lines)


def given(groups: list[Group], items: list[Item], asks: list[Entry] | None = None, *, person: str = "",
          character: str = "", today: datetime | None = None, skills: Sequence[Skill] = ()) -> dict[str, object]:
    """What a run was given beside the exchanges, as its record keeps it for the owner: memory as it stood, each fact
    under its skill and its group, with who
    spoke of each thing when ``today`` is given, and the questions that waited for an answer."""
    def spoken(thing: Fact | Item) -> str:
        return _spoken(thing, person, character, today) if today is not None else ""
    names = {s.id: s.name for s in skills}
    return {"about": [{"group": placed(g.skill, g.name, names), "facts": [f.fact + spoken(f) for f in g.facts]} for g in groups if g.facts],
            "items": [i.what + spoken(i) + (f" · {_over_words(i)}" if i.state in OVER else "") for i in items], "asks": [a.what for a in asks or []]}


def _model(workspace_path: Path) -> tuple[object, str, str]:
    """The job's model, asked for :class:`Edits` (blocking); ExtractionError when the job has none to run now."""
    try:
        return structured.job_model(workspace_path, JOB, Edits, what="memory extraction")
    except structured.NoJobModel as exc:
        if exc.why == structured.LIMIT:
            raise ExtractionError(f"Memory extraction waits: its AI limit is used ({exc.detail}).", waits=True,
                                  limit=True) from exc
        raise ExtractionError(_NO_MODEL[exc.why], waits=True) from exc


async def ask(workspace_path: Path, *, person: str, character: str, today: datetime, groups: list[Group],
              items: list[Item], said: list[Said], asks: list[Entry] | None = None,
              uses: list[SkillUse] | None = None, skills: Sequence[Skill] = ()) -> Edits:
    """Memory extraction's edits for the exchanges ``said``; ExtractionError when there are none to use (logged
    here, once)."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from ...runtime.preferences_runtime import preferences_runtime_for
    from ..ai_ask.gate import GateLimitReached

    prompt = preferences_runtime_for(workspace_path).current.memory.person.prompt
    text = context_text(person=person, character=character, today=today, groups=groups, items=items, said=said,
                        asks=asks, uses=uses, skills=skills)
    with story.step("memory.extraction", area="MEMORY", line=False, lines=len(said)):
        try:
            # Off the loop: resolving reads AI usage for a profile's limits, and building sets a provider client up
            model, model_id, form = await asyncio.to_thread(_model, workspace_path)
        except ExtractionError as exc:
            log.info(f"Memory extraction: nothing read for {person} — {exc.words}")
            raise
        started = time.perf_counter()
        try:
            result = await model.ainvoke([SystemMessage(content=prompt), HumanMessage(content=text + form)])
            edits = structured.parsed(result, Edits)
        except GateLimitReached as exc:
            # Expected: its profile, and every backup, reached its AI limit (each call is checked)
            log.warning(f"⚠️ Memory extraction: nothing read for {person} — the AI limit is used", model=model_id,
                        why=exc.why)
            raise ExtractionError(f"Memory extraction waits: its AI limit is used ({exc.why}).", waits=True,
                                  limit=True) from exc
        except (ValueError, ValidationError) as exc:
            log.warning(f"⚠️ Memory extraction: its answer can't be read — nothing kept for {person}",
                        model=model_id, error_type=type(exc).__name__,
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise ExtractionError("Memory extraction's answer couldn't be read, so nothing was kept.") from exc
        except Exception as exc:  # the provider failed (a paid call that may have run); logged here, once
            log.warning(f"⚠️ Memory extraction: its AI call failed — nothing kept for {person}", model=model_id,
                        error_type=type(exc).__name__, error=str(exc),
                        elapsed_ms=int((time.perf_counter() - started) * 1000))
            raise ExtractionError("Memory extraction's AI couldn't be reached, so nothing was kept.") from exc
    log.info(f"Memory extraction: {len(said)} line(s) read for {person}", model=model_id, facts=len(edits.facts),
             items=len(edits.items), closed=len(edits.closed_items), questions=len(edits.asks), stands=len(edits.stands),
             spoken_of=len(edits.spoke_of),
             elapsed_ms=int((time.perf_counter() - started) * 1000))
    return edits


__all__ = ["JOB", "ExtractionError", "Said", "ask", "context_text"]
