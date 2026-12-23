"""What Hiro knows about a person for its skills, as a turn sees it (the harness plan, phase 3): which facts a turn
shows, and what each heading is called.

Each fact is under a heading of one skill (``domain/person_memory.py``). A reply shows the facts of the skills in use
in its conversation, heading by heading: past :data:`IN_A_REPLY` for a skill, those last spoken of, and how many more
each heading holds. A wake shows every skill's. Outside a skill, Hiro reads a heading with ``look_up``
(``look_up.py``).

The facts of a skill Hiro doesn't have (switched off, or its file taken away) are shown nowhere here: they stay
kept, for the owner's page. Two skills may each have a heading of the same name, "Films": both are then called by
their skill too, "Media: Films", the way Hiro names a heading to ``look_up``. Pure.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from ...domain.person_memory import Fact, Group
from .registry import Skill

# The facts of one skill a reply shows, at most
IN_A_REPLY = 40


@dataclass(frozen=True)
class Heading:
    """One heading of what Hiro knows for a skill: its ``name`` as the turn reads it (its ``own`` name, or the one with
    its skill, ``full``: "Media: Films"), the facts shown, and how many ``more`` it holds."""

    name: str
    own: str = ""
    full: str = ""
    facts: list[Fact] = field(default_factory=list)
    more: int = 0


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def key(name: str) -> str:
    """A heading's name as two ways of writing it compare: any case, any spacing."""
    return _one_line(name).casefold()


def headings(groups: Sequence[Group], skills: Sequence[Skill], *, of: Collection[str] | None = None,
             most: int | None = None) -> list[Heading]:
    """The headings of ``groups`` that hold something, in their order, for the ``skills`` Hiro has (``of``: only those
    skills', by id). ``most``: the facts shown for each skill, those the person spoke of last; every one when None."""
    names = {s.id: s.name for s in skills if of is None or s.id in of}
    held = [g for g in groups if g.facts and g.skill in names]
    times = Counter(key(g.name) for g in held)
    shown: set[int] = set()
    for skill in names:
        facts = sorted((f for g in held if g.skill == skill for f in g.facts),
                       key=lambda f: (f.last_spoken_of, f.id), reverse=True)
        shown.update(f.id for f in facts[:most])
    out = []
    for group in held:
        own = _one_line(group.name)
        full = f"{names[group.skill]}: {own}"
        facts = [f for f in group.facts if f.id in shown]
        out.append(Heading(name=full if times[key(own)] > 1 else own, own=own, full=full, facts=facts,
                           more=len(group.facts) - len(facts)))
    return out


__all__ = ["IN_A_REPLY", "Heading", "headings", "key"]
