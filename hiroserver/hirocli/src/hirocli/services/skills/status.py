"""A skill's status line for one person: what code tells Hiro of it in every turn, beside when it applies. One builder
serves every skill, from what is known about the person and the skill's record.

In this order, the parts that apply:

1. how much Hiro knows about the person for the skill, and under which headings;
2. the questions still waiting for an answer, each with the day it was asked, the latest first. A reply lists the
   latest (:data:`WAITING_IN_A_REPLY`) and counts the older ones; a wake lists them all;
3. the questions the person refused, every one, in every turn;
4. how its last use ended, on what day, and where it stopped.

A question the person answered isn't listed: what they said is a fact Hiro knows. Pure: everything is handed in.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from ...domain.person_memory import Group
from ...domain.skill_records import REFUSED, Entry
from ...domain.skill_uses import LEFT, OFF, WHY_WORDS, SkillUse
from .loaded import day_words

# The waiting questions a reply lists; a wake, where Hiro looks for something to ask, lists every one
WAITING_IN_A_REPLY = 5


@dataclass(frozen=True)
class Standing:
    """What a skill's status is built from, for one person and character: its questions (``record``), what Hiro knows
    about them for it (``about``, in its groups), and its last use that ended (``ended``; None with none)."""

    record: Sequence[Entry] = ()
    about: Sequence[Group] = ()
    ended: SkillUse | None = None


def _known(about: Sequence[Group]) -> str:
    groups = [g for g in about if g.facts]
    facts = sum(len(g.facts) for g in groups)
    if not facts:
        return "You know nothing about them for this skill yet."
    return f"You know {facts} thing{'' if facts == 1 else 's'} about them ({', '.join(g.name for g in groups)})."


def _waiting(record: Sequence[Entry], today: date, most: int | None) -> str:
    waiting = [e for e in reversed(record) if e.open]
    shown = waiting if most is None else waiting[:most]
    if not shown:
        return ""
    parts = []
    for entry in shown:
        day = day_words(entry.started_at, today)
        parts.append(f"{entry.what} ({day})" if day else entry.what)
    if older := len(waiting) - len(shown):
        parts.append(f"and {older} older")
    return f"Asked, no answer yet: {'; '.join(parts)}."


def _refused(record: Sequence[Entry]) -> str:
    refused = [e.what for e in record if e.ended == REFUSED]
    return f"Asked and refused, never ask again: {'; '.join(refused)}." if refused else ""


def _ended(use: SkillUse | None, today: date) -> str:
    if use is None:
        return ""
    day = day_words(use.ended, today)
    on = f" {day}" if day else ""
    if use.how == LEFT:
        how = f"Left{on}: {WHY_WORDS.get(use.why, use.why)}."
    else:  # a use the owner's switch ended is nothing the conversation did: only where it stopped is said
        how = "" if use.how == OFF else f"The conversation went quiet{on}."
    return " ".join(part for part in (how, f"Where it stopped: {use.stands}" if use.stands else "") if part)


def status_line(standing: Standing, today: date, *, waiting_shown: int | None = None) -> str:
    """The skill's status for one person, one line; ``waiting_shown``: how many waiting questions it lists (None: every
    one)."""
    parts = (_known(standing.about), _waiting(standing.record, today, waiting_shown), _refused(standing.record),
             _ended(standing.ended, today))
    return " ".join(" ".join(p.split()) for p in parts if p)


__all__ = ["WAITING_IN_A_REPLY", "Standing", "status_line"]
