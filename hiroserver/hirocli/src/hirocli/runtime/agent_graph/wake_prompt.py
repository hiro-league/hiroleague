"""The wake's own prompt (Hiro Row 1 - Mind B, phase 12): what the initiation turn's model is sent.

A wake is sent a system message and one user message, then its own tool rounds; none of a reply's text reaches it.

- **The system message:** the character's text, then "## Reaching out" with its text on how it reaches out, left out
  when it has none (:func:`wake_system`).
- **The user message:** the instruction, the owner's setting (``initiation.prompt``: Objective, Initiation, Topic
  selection, The message, Answer), with Hiro's manners (``chat.manners``, the same words a reply reads), the person's
  name and the answer's form filled in (:func:`instruction`);
  then the inputs code builds, in this order: Skills, About {name}, Recent events, Conversation history, Conversation
  status. What changes least comes first and the status, with the time, last, so Claude can reuse the last wake's
  prompt up to where the two differ (:func:`kept_ends`).

Every section here is pure: the wake's nodes read what it shows (``nodes/initiation.py``, ``nodes/context.py``) and
hand it in. The texts are Michel's approved ones (the Mind B design, "Draft prompts").
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from hiro_commons.timestamps import dated_datetime

from ...domain.person_memory import CHARACTER, OUTCOME_NOT_KNOWN, PERSON, Fact, Item, Voice, spoken_days
from ...services.skills.facts import Heading
from .context_assembly import (
    KIND_WORDS,
    THE_PERSON,
    ContextBlock,
    SkillRow,
    ago,
    cell,
    day_words,
    now_words,
    skills_table,
    with_manners,
)

# Where the setting puts the person's name and the answer's form
NAME = "{name}"
ANSWER_FORM = "{answer_form}"
_REACHING_OUT_HEADING = "## Reaching out"

_ABOUT = (
    "## About {name}\n\n"
    "What you know about {name}, from what {name} told you, grouped by subject. Use it the way a friend would, "
    "without listing it back."
)
_ABOUT_HEAD = "| Fact | {name} spoke of it | You spoke of it |\n|---|---|---|"
# Under a heading that holds more than is shown (the approved text says where it goes, and gives no words for it)
_MORE = "{more} more under this heading {are} shown{read}."
_RECENT = (
    "## Recent events\n\n"
    "What {name} has going on these days: things that fade once they are over (an exam, a trip, a worry). The last "
    "spoken of comes first."
)
_RECENT_HEAD = "| Event | Kind | Its day | Note | {name} spoke of it | You spoke of it |\n|---|---|---|---|---|---|"
# An event's marks, in its Note cell (Michel's, Mind B phase 16): the conditions ``context_assembly.item_line`` uses
_WEIGHS = "weighs heavily"
_OUTCOME = "outcome not known"
_SKILLS = (
    "## Skills\n\n"
    "This is a list of skills to help you initiate a conversation. Read the one skill you will use with `skill_read`, "
    "once, before you write a message: its text then stays with you."
)
_STATUS = "## Conversation status\n\nWhere the conversation with {name} stands now."
_STARTS = "Conversations you started lately:"
_STARTS_HEAD = "| When | Message | Where you were going | Skill | Answered |\n|---|---|---|---|---|"
_HISTORY = (
    "## Conversation history\n\n"
    "The last messages between {name} and you, oldest first, each with its day and time. Read them to see how the "
    "conversation ended."
)
# A voice that never spoke of a thing, in its cell (as a skill never used is "not yet")
_NOT_YET = "not yet"
# Who wrote a message, when it is Hiro
_YOU = "you"


@dataclass(frozen=True)
class Start:
    """One conversation Hiro started: when, its words, where it was going, the skill it came from ("" for none), and
    whether the person answered."""

    at: datetime
    words: str
    intent: str = ""
    answered: bool = False
    skill: str = ""


@dataclass(frozen=True)
class HouseLimits:
    """Three of the gate's limits on what Hiro starts for a person (0: no limit), with today's counts for them, as
    the gate reads and counts them (``runtime/permission_gate.py``)."""

    gap_hours: float = 0
    most_per_day: int = 0
    most_unanswered: int = 0
    started_today: int = 0
    unanswered_today: int = 0


@dataclass(frozen=True)
class LastMessage:
    """The conversation's last message: who wrote it (the person, or Hiro) and when."""

    by_person: bool
    at: datetime


def wake_system(character_text: str, reaching_out: str) -> str:
    """The wake's system message: the character's text, then its text on how it reaches out, when it has one. Pure."""
    reaching_out = reaching_out.strip()
    if not reaching_out:
        return character_text
    return f"{character_text}\n\n{_REACHING_OUT_HEADING}\n{reaching_out}"


def instruction(setting: str, name: str, form: str, *, manners: str = "") -> str:
    """The owner's instruction with Hiro's manners (the words a reply reads: :func:`~.context_assembly.with_manners`),
    the answer's form and the person's name filled in (the form's descriptions name
    them too). An instruction with no place for the form gets it at its end: without it the answer can't be read.
    Pure."""
    text = with_manners(setting, manners)
    text = text.replace(ANSWER_FORM, form) if ANSWER_FORM in text else f"{text}\n\n{form}"
    return text.replace(NAME, name or THE_PERSON)


# The user message's sections, in their order: from what changes least to what every wake changes
_ORDER = ("instruction", "skills", "about", "recent_events", "history", "status")
# The sections Claude's marks come after, each closing a part that changes more often than the one before it
_KEPT_AFTER = ("instruction", "about", "history")


def block(source: str, text: str | None) -> ContextBlock | None:
    """One section of the wake's user message as a context block, placed in the message's order (``source`` is one
    of :data:`_ORDER`); None with no text. Pure."""
    if not text:
        return None
    return ContextBlock(source=source, heading="", body=text, priority=_ORDER.index(source) + 1)


def kept_ends(blocks: Sequence[ContextBlock], assemble: Callable[..., str]) -> list[int]:
    """Where each part of the wake's message Claude is asked to keep ends, in characters (``cache_marks.for_wake``).
    ``assemble`` is what joined ``blocks`` into the message. A part with no section shown adds no end. Pure."""
    ends = [len(assemble(blocks=[b for b in blocks if b.priority <= _ORDER.index(source) + 1]))
            for source in _KEPT_AFTER]
    return sorted({end for end in ends if end})


def _days(thing: Fact | Item, voice: Voice, today: date) -> str:
    return spoken_days(thing, voice, today) or _NOT_YET


def _more(more: int, looks_up: bool) -> str:
    """How many more facts a heading holds than it shows; "" when it shows them all."""
    if not more:
        return ""
    read = f", and `look_up` reads {'it' if more == 1 else 'them'}" if looks_up else ""
    return _MORE.format(more=more, are="isn't" if more == 1 else "aren't", read=read)


def about_section(name: str, headings: Sequence[Heading], today: date, *, looks_up: bool = False) -> str | None:
    """What Hiro knows about the person, one table per heading with who spoke of each fact, and how many more a long
    heading holds (``looks_up``: the turn has the tool that reads them); None with nothing to show. Pure."""
    name = name or THE_PERSON
    parts = [_ABOUT.format(name=name)]
    for heading in headings:
        rows = [f"| {cell(f.fact)} | {_days(f, PERSON, today)} | {_days(f, CHARACTER, today)} |"
                for f in heading.facts]
        under = ["\n".join([_ABOUT_HEAD.format(name=name), *rows]) if rows else "", _more(heading.more, looks_up)]
        if any(under):
            parts.append("\n\n".join([f"### {cell(heading.name)}", *(part for part in under if part)]))
    return "\n\n".join(parts) if len(parts) > 1 else None


def _note(item: Item) -> str:
    """An event's Note cell: that it weighs heavily, that its outcome isn't known (its day has passed), both, or
    nothing."""
    marks = [mark for mark, holds in ((_WEIGHS, item.weight == "major"), (_OUTCOME, item.state == OUTCOME_NOT_KNOWN))
             if holds]
    return ", ".join(marks)


def recent_events_section(name: str, items: Sequence[Item], today: date) -> str | None:
    """The person's short-term memory as a table, in the order handed in (the store's: the last spoken of first),
    each event with its marks in its Note cell; None with none. A reply and a wake read the same one. Pure."""
    if not items:
        return None
    name = name or THE_PERSON
    rows = [f"| {cell(i.what)} | {KIND_WORDS.get(i.kind, i.kind)} | {day_words(i.own_date, today) if i.own_date else ''} "
            f"| {_note(i)} | {_days(i, PERSON, today)} | {_days(i, CHARACTER, today)} |" for i in items]
    table = "\n".join([_RECENT_HEAD.format(name=name), *rows])
    return "\n\n".join([_RECENT.format(name=name), table])


def skills_section(name: str, rows: Sequence[SkillRow]) -> str | None:
    """The skills list under the wake's own opening, the table every turn reads; None with no skill. Pure."""
    if not rows:
        return None
    return "\n\n".join([_SKILLS.format(name=name or THE_PERSON), skills_table(rows)])


def _limits_words(limits: HouseLimits) -> str:
    """The three limits with today's counts, each left out while it is off (0); "" when all are."""
    parts = []
    if limits.gap_hours > 0:
        parts.append(f"{limits.gap_hours:g} hour{'' if limits.gap_hours == 1 else 's'} or more between two of them")
    if limits.most_per_day > 0:
        parts.append(f"{limits.most_per_day} a day at most ({limits.started_today} so far today)")
    if limits.most_unanswered > 0:
        parts.append(f"{limits.most_unanswered} left unanswered in a day at most ({limits.unanswered_today} so far "
                     "today)")
    return "; ".join(parts)


def status_section(name: str, *, now: datetime, last: LastMessage | None, limits: HouseLimits,
                   starts: Sequence[Start]) -> str:
    """Where the conversation stands: now, the last message (either side's), the house's limits with today's
    counts, and the conversations Hiro started lately. A line with nothing to say is left out. Pure."""
    name = name or THE_PERSON
    lines = [f"- **Now:** {now_words(now)}"]
    if last is not None:
        lines.append(f"- **Last message:** written by {name if last.by_person else _YOU}, on {dated_datetime(last.at)} "
                     f"({ago(last.at, now)})")
    limited = _limits_words(limits)
    if limited:
        lines.append(f"- **The house's limits on the conversations you start:** {limited}")
    parts = [_STATUS.format(name=name), "\n".join(lines)]
    if starts:
        rows = [f"| {dated_datetime(s.at)} | {cell(s.words)} | {cell(s.intent)} | {cell(s.skill)} | "
                f"{'yes' if s.answered else 'no'} |" for s in starts]
        parts.append("\n\n".join([_STARTS, "\n".join([_STARTS_HEAD, *rows])]))
    return "\n\n".join(parts)


def history_section(name: str, lines: Sequence[str]) -> str | None:
    """The conversation's last messages as a transcript (``chat_history.transcript``); None with none. Pure."""
    if not lines:
        return None
    return "\n\n".join([_HISTORY.format(name=name or THE_PERSON), "\n".join(lines)])


__all__ = ["ANSWER_FORM", "NAME", "HouseLimits", "LastMessage", "Start", "about_section", "block", "history_section",
           "instruction", "recent_events_section", "skills_section", "status_section", "wake_system"]
