"""The About you skill's status line (Hiro Row 1 - Mind B): what Hiro knows about the person and what it asked, in one
line that code builds for every turn. The skill's text is its file (``hirocli/skills/about_you/skill.md``).

The line says how much Hiro knows and under which headings (from the person's About you memory), the questions still
waiting for an answer with the day each was asked, and the ones the person refused (from the skill's record:
``domain/skill_records.py``). A question the person answered isn't listed: what they said is a fact under About them.

The skill writes nothing: a start Hiro stamps with it opens an entry (``services/initiation/wakes.py``), and memory
extraction ends it as answered or refused (``domain/person_memory.py``, ``apply``).

Pure: the record and the memory are handed in.
"""

from __future__ import annotations

from hiro_commons.timestamps import parse_iso8601_utc

from ...domain.skill_records import ABOUT_YOU, REFUSED, Entry
from .registry import Standing

STATUS = ABOUT_YOU


def _asked_on(entry: Entry) -> str:
    """The day a question was asked, in the house's time ("December 3"); "" when its time can't be read."""
    try:
        at = parse_iso8601_utc(entry.started_at).astimezone()
    except ValueError:  # an entry with no readable time is listed without its day
        return ""
    return f"{at.strftime('%B')} {at.day}"


def _open_words(entry: Entry) -> str:
    on = _asked_on(entry)
    return f"{entry.what} ({on})" if on else entry.what


def status(standing: Standing) -> str:
    """The About you skill's status for one person: what is known, what waits for an answer, what was refused."""
    groups = [g for g in standing.about if g.facts]
    facts = sum(len(g.facts) for g in groups)
    if facts:
        known = (f"You know {facts} thing{'' if facts == 1 else 's'} about them "
                 f"({', '.join(g.name for g in groups)}).")
    else:
        known = "You know nothing about them yet."
    waiting = [_open_words(e) for e in standing.record if e.open]
    refused = [e.what for e in standing.record if e.ended == REFUSED]
    parts = [known]
    if waiting:
        parts.append(f"Asked, no answer yet: {'; '.join(waiting)}.")
    if refused:
        parts.append(f"Asked and refused, never ask again: {'; '.join(refused)}.")
    if not waiting and not refused:
        parts.append("Nothing asked is waiting.")
    return " ".join(parts)


__all__ = ["STATUS", "status"]
