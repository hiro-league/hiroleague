"""Context assembly — render per-turn context blocks into one ephemeral context string.

The single place that converts *(a list of context blocks)* into the per-turn context text that
``call_model`` injects into the current user turn, around the person's message (a reply's order is below, at the
priorities). Persona is NOT
assembled here — it stays a stable system message (cache-friendly). Sources stay decoupled from
the prompt: each contributes a :class:`ContextBlock`; the assembler owns ordering, (future) token
budget, and rendering. The output is ephemeral and never enters the durable ``messages`` history.

Knowledge chunk bodies are Markdown and can carry **structural** markup (headers, thematic breaks)
that would compete with the prompt's own structure. ``neutralize_structural_markdown`` strips that
structure (headers → bold, rules removed) while keeping inline emphasis, and each item is wrapped
in a ``<source …>`` tag so bodies cannot bleed into one another or the surrounding sections.

Phase 1: ordering + rendering only. ``budget`` is a no-op seam for Phase 2 (token budgeting).
See ``docs/context-assembly.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from hiro_memory.conversation.agent.presentation import RecallRenderOptions, format_recall_context

from ...domain.person_memory import OUTCOME_NOT_KNOWN, Fact, Item, spoken_words
from .state import MEMORY_COULD_NOT_RUN, MEMORY_NOTHING_USEFUL

# A reply's sections, in their order (lower first; Michel's, Mind B phases 15 and 16): the instructions, with the
# clock's line first under their "## Replying" and the skill in use's rule last there, and the offered tools' lines; the person's message
# (``LAST_MESSAGE_AT``: ``call_model`` puts it there); what this message's searches found, with the lines that tell
# how to use it; then what Hiro knows about the person, their recent events and the skills.
_PRIORITY_INSTRUCTIONS = 10
_PRIORITY_TOOLS = 12  # the offered tools' own lines, right after the instructions they add to
# The answer's form, while the character's feelings are on (Hiro Row 1 - Body): the instructions' last section
_PRIORITY_OUTPUT_FORMAT = 13
# Where the person's message sits: the sections before it and those after it are assembled apart (``around_message``)
LAST_MESSAGE_AT = 15
_PRIORITY_KNOWLEDGE = 20
_PRIORITY_MEMORY = 30
# How to use the memories, or what to do without them, right after them and before the citation instruction.
_PRIORITY_MEMORY_GROUNDING = 40
_PRIORITY_CITATION = 45
# Mind B: the sections a reply shares with a wake's prompt, by their source (``shared_block``)
_SHARED_PRIORITIES = {"about_you": 50, "recent_events": 60}
_PRIORITY_SKILLS = 70

_KNOWLEDGE_HEADING = "## Knowledge retrieved"
_MEMORY_HEADING = "## Memories retrieved"
# LIGHT grounding (P4 / O5) — NOT eval's strict grounding-only prompt: the persona still blends
# memory with its own voice/knowledge, so this is a nudge, not a mandate. Only shown when memory was
# actually recalled (else it references nothing).
_MEMORY_GROUNDING_INSTRUCTION = (
    "Use the recalled memory where relevant — prefer the fact marked current when a validity window is shown, and if "
    "memory doesn't cover the question, say so plainly instead of guessing. Keep your own voice."
)
# What stands in the memories' place when the search gave none, and the line a reply reads with it (Michel's words)
_MEMORY_ENDED = {
    MEMORY_NOTHING_USEFUL: "(searched, nothing useful found)",
    MEMORY_COULD_NOT_RUN: "(the search couldn't run)",
}
_NO_MEMORY_INSTRUCTION = (
    "If {name} asks about something you don't find here or in the conversation, say so plainly instead of guessing."
)
_EMPTY_SECTION = "(none for this message)"
_SKILLS_HEADING = "## Skills"
# The reply's opening line; a wake's prompt has its own over the same table (``skills_table``)
_SKILLS_INTRO = (
    "This is a list of skills to help you in the conversation with {name}. Read a skill with `skill_read` before you "
    "use it: it stays with you until you leave it with `skill_leave`. A skill you left says in its status where it "
    "stopped."
)
_SKILLS_TABLE_HEAD = "| Skill | When it applies | Status | Last used |\n|---|---|---|---|"
# Where the owner's instructions name the turn's person
NAME = "{name}"
# Where a prompt holds Hiro's manners (``chat.manners``)
MANNERS = "{manners}"
# The instructions' section where Hiro decides what his reply holds: the clock's line opens it (Michel's, Mind B
# phase 16), and the rule on a skill in use closes it
_REPLYING = "## Replying"
# The rule a reply reads while a skill is in use (Michel's words): the instructions beside the person's new message
# name it, so carrying on with it, and leaving it, doesn't rest on a text several messages back
_SKILL_IN_USE = (
    "- **A skill in use carries on:** {skills} is in use in this conversation: you read it earlier, and its text is "
    "in the conversation. Keep going with it the way its text says. A skill's stretch ends when you stop following it: "
    "{name} has lost interest in it, it was interrupted before it was finished, it has nothing left to do, or its text "
    "says it is done. In the turn it ends, leave it with `skill_leave` before you reply: the conversation then goes on "
    "without it, and you can come back to it later where it stopped."
)
_SKILLS_IN_USE = (
    "- **A skill in use carries on:** {skills} are in use in this conversation: you read them earlier, and their "
    "texts are in the conversation. Keep going with them the way their texts say. A skill's stretch ends when you stop "
    "following it: {name} has lost interest in it, it was interrupted before it was finished, it has nothing left to "
    "do, or its text says it is done. In the turn it ends, leave it with `skill_leave` before you reply: the "
    "conversation then goes on without it, and you can come back to it later where it stopped."
)
# The character's own voice, as a turn reads it
YOU = "you"
# How a turn names its person when it wasn't given their name
THE_PERSON = "the person"
KIND_WORDS = {"happened": "happened", "coming": "coming", "going_on": "going on"}
_CITATION_INSTRUCTION = (
    "When you use the knowledge above, cite the sources inline as [n], matching their rank."
)

# --- Markdown structural neutralization --------------------------------------------------------
# ATX header: up to 3 leading spaces, 1–6 '#', a space, then the title (drop trailing '#').
_ATX_HEADER_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.*?)[ \t]*#*[ \t]*$")
# Thematic break: a line of only '-', '*', or '_' (3+ of the same), optional spaces between.
_THEMATIC_BREAK_RE = re.compile(r"^[ \t]{0,3}([-*_])[ \t]*(?:\1[ \t]*){2,}$")
# Setext H1 underline: a line of only '=' (the H2 '---' underline is caught as a thematic break).
_SETEXT_EQ_RE = re.compile(r"^[ \t]{0,3}=+[ \t]*$")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")


def neutralize_structural_markdown(text: str) -> str:
    """Strip structural Markdown from a body, keeping inline emphasis and lists.

    Converts headers (ATX ``# …`` and setext ``…\\n===``) to ``**bold**`` and removes thematic
    breaks (``---`` / ``***`` / ``___``). Inline ``**bold**`` / ``*italic*``, bullets, and ordered
    lists are left untouched. Used on knowledge chunk text before it is embedded in the prompt so a
    chunk's own headers do not read as new prompt sections.
    """
    src = (text or "").split("\n")
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        line = src[i]
        # Setext H1: a non-empty line immediately followed by a line of only '='.
        if line.strip() and i + 1 < n and _SETEXT_EQ_RE.match(src[i + 1]):
            out.append(f"**{line.strip()}**")
            i += 2
            continue
        atx = _ATX_HEADER_RE.match(line)
        if atx:
            content = atx.group(1).strip()
            out.append(f"**{content}**" if content else "")
            i += 1
            continue
        if _THEMATIC_BREAK_RE.match(line):
            out.append("")  # drop the rule; keep a blank so paragraphs stay separated
            i += 1
            continue
        out.append(line)
        i += 1
    return _MULTI_BLANK_RE.sub("\n\n", "\n".join(out)).strip()


@dataclass(frozen=True)
class ContextBlock:
    """One labeled section of per-turn context contributed by a source.

    ``priority`` orders blocks (lower first) and, in Phase 2, decides drop/trim order under a
    token budget. ``tokens`` is filled by the assembler when budgeting is enabled.
    """

    source: str
    heading: str
    body: str
    priority: int = 100
    tokens: int = 0


class ContextAssembler:
    """Render ordered context blocks into a single context string (no persona).

    Phase 1 includes everything (``budget=None``). The ``budget`` parameter is the seam where
    Phase 2 will enforce a token budget (drop / trim lowest-priority blocks to fit).
    """

    def __init__(self, *, budget: int | None = None) -> None:
        self._budget = budget

    def assemble(self, *, blocks: list[ContextBlock]) -> str:
        parts: list[str] = []
        for block in sorted(blocks, key=lambda b: b.priority):
            body = (block.body or "").strip()
            if not body:
                continue
            parts.append(f"{block.heading}\n\n{body}" if block.heading else body)
        return "\n\n".join(parts)

    def around_message(self, *, blocks: list[ContextBlock]) -> tuple[str, str]:
        """A reply's context in two texts: the sections before the person's message, and those after it
        (:data:`LAST_MESSAGE_AT`)."""
        return (self.assemble(blocks=[b for b in blocks if b.priority < LAST_MESSAGE_AT]),
                self.assemble(blocks=[b for b in blocks if b.priority > LAST_MESSAGE_AT]))


# --- Block builders (pure; each reads one scratch slot → ContextBlock) -------------------------


def with_manners(prompt: str, manners: str) -> str:
    """A prompt with Hiro's manners in the place it holds for them (:data:`MANNERS`). A reply's instructions and a
    wake's both take them here, so the two read the same words. An owner's text with no such place gets them at its
    end; with no manners the place goes. Pure."""
    prompt, manners = prompt.strip(), manners.strip()
    if MANNERS not in prompt:
        return "\n\n".join(part for part in (prompt, manners) if part)
    if manners:
        return prompt.replace(MANNERS, manners)
    return "\n\n".join(part for part in (piece.strip("\n") for piece in prompt.split(MANNERS)) if part)


def with_clock(instructions: str, clock: str) -> str:
    """The instructions with the clock's line as the first line under their "## Replying" heading. An owner's text
    with no such heading gets the line at its end, and no text at all is the line alone: every reply reads the
    time. Pure."""
    if not clock:
        return instructions
    lines = instructions.splitlines()
    at = next((index for index, line in enumerate(lines) if line.strip() == _REPLYING), None)
    if at is None:
        return "\n\n".join(part for part in (instructions, clock) if part)
    rest = "\n".join(lines[at + 1:]).strip("\n")
    return "\n\n".join(part for part in ("\n".join(lines[:at + 1]), clock, rest) if part)


def skill_in_use_rule(skills: Sequence[str], name: str = "") -> str:
    """The rule a reply reads while its conversation has skills in use, naming them in the order read ("About
    you", "About you and Trip plan", "About you, Trip plan and Recipes"); "" with none. Pure."""
    if not skills:
        return ""
    named = skills[0] if len(skills) == 1 else f"{', '.join(skills[:-1])} and {skills[-1]}"
    return (_SKILL_IN_USE if len(skills) == 1 else _SKILLS_IN_USE).format(skills=named, name=name or THE_PERSON)


def with_skill_in_use(instructions: str, rule: str) -> str:
    """The instructions with the rule on a skill in use as the last rule of their "## Replying" section: the next
    bullet of its list, before the next section. An owner's text with no such heading gets the rule at its end, and
    no text at all is the rule alone. Pure."""
    if not rule:
        return instructions
    lines = instructions.splitlines()
    at = next((index for index, line in enumerate(lines) if line.strip() == _REPLYING), None)
    if at is None:
        return "\n\n".join(part for part in (instructions, rule) if part)
    end = next((index for index in range(at + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
    section = "\n".join(lines[:end]).rstrip("\n")
    joint = "\n" if section.splitlines()[-1].startswith("- ") else "\n\n"
    return "\n\n".join(part for part in (f"{section}{joint}{rule}", "\n".join(lines[end:])) if part)


def instructions_block(instructions: str, name: str = "", clock: str = "",
                       skills_in_use: Sequence[str] = (), *, manners: str = "") -> ContextBlock | None:
    """General answering instructions (author-controlled Markdown, including its own headers), with Hiro's manners in
    their place (:func:`with_manners`), the turn's person named where the text says ``{name}``, the clock's line
    (:func:`now_line`) first under "## Replying" and, while the conversation has skills in use (``skills_in_use``,
    their names), the rule on a skill in use last there."""
    text = with_clock(with_manners(instructions or "", manners).replace(NAME, name or THE_PERSON), clock)
    text = with_skill_in_use(text, skill_in_use_rule(skills_in_use, name))
    if not text:
        return None
    return ContextBlock(
        source="instructions", heading="", body=text, priority=_PRIORITY_INSTRUCTIONS
    )


def output_format_block(form: str, name: str = "") -> ContextBlock | None:
    """The reply's answer form (``ReplyForm``'s fields), asked for while the character's feelings are on: its reply,
    and the feeling beside it. None with no form (feelings off: the reply answers in its own words). Pure."""
    if not form:
        return None
    body = f"Answer with this form only:\n\n{form}".replace(NAME, name or THE_PERSON)
    return ContextBlock(source="output_format", heading="## Output format", body=body,
                        priority=_PRIORITY_OUTPUT_FORMAT)


def tools_block(lines: list[str]) -> ContextBlock | None:
    """The lines the turn's offered tools add to the instructions (``Tool.in_instructions``), one bullet each; None
    when no offered tool has one."""
    if not lines:
        return None
    return ContextBlock(
        source="tools", heading="", body="\n".join(f"- {line}" for line in lines), priority=_PRIORITY_TOOLS
    )


@dataclass(frozen=True)
class SkillRow:
    """One skill as the skills list shows it: its name, when it applies, its status for the person, its last use."""

    name: str
    when: str
    status: str
    last_used: str


def cell(text: str) -> str:
    """A table cell: one line, and no "|" that would end it early."""
    return " ".join(str(text or "").split()).replace("|", "\\|")


def skills_table(rows: Sequence[SkillRow]) -> str:
    """The skills list as a table, with its column names and no heading or opening line: a reply's turn and a
    wake's prompt each put their own above it. "" with no skill. Pure."""
    if not rows:
        return ""
    lines = [f"| {cell(r.name)} | {cell(r.when)} | {cell(r.status)} | {cell(r.last_used)} |" for r in rows]
    return "\n".join([_SKILLS_TABLE_HEAD, *lines])


def skills_block(name: str, rows: Sequence[SkillRow]) -> ContextBlock | None:
    """The skills list a reply's turn shows (Mind B): one row per skill, with its status for this person and its
    last use with them; None with no skill."""
    if not rows:
        return None
    body = "\n\n".join([_SKILLS_INTRO.format(name=name or THE_PERSON), skills_table(rows)])
    return ContextBlock(source="skills", heading=_SKILLS_HEADING, body=body, priority=_PRIORITY_SKILLS)


def shared_block(source: str, text: str | None) -> ContextBlock | None:
    """A section a reply shares with a wake's prompt (``wake_prompt.py``: About the person, their recent events),
    whole with its heading, placed in the reply's order; None with no text."""
    if not text:
        return None
    return ContextBlock(source=source, heading="", body=text, priority=_SHARED_PRIORITIES[source])


def knowledge_block(sources: list[Any]) -> ContextBlock:
    """Render retrieved knowledge as ``<source …>`` items with neutralized bodies.

    Always returns a block (placeholder body when empty) so the section is a stable part of the
    prompt. ``doc`` is the document title, ``section`` the chunk's heading path.
    """
    items: list[str] = []
    for index, source in enumerate(sources or [], start=1):
        rank = _get(source, "ref") or index
        doc = _xml_attr(_get(source, "title"))
        section = _xml_attr(_get(source, "heading_path"))
        score = _get(source, "score")
        body = neutralize_structural_markdown(str(_get(source, "text") or ""))
        attrs = f'rank="{rank}"'
        if isinstance(score, (int, float)):
            attrs += f' score="{score:.2f}"'
        attrs += f' doc="{doc}"'
        if section:
            attrs += f' section="{section}"'
        items.append(f"<source {attrs}>\n{body}\n</source>")
    body = "\n".join(items) if items else _EMPTY_SECTION
    return ContextBlock(
        source="knowledge", heading=_KNOWLEDGE_HEADING, body=body, priority=_PRIORITY_KNOWLEDGE
    )


def memory_block(
    memories: list[dict[str, Any]], render: RecallRenderOptions | None = None, *, note: str = "", ended: str = ""
) -> ContextBlock:
    """Render recalled memory richly — **Relevant Facts / Entities / Messages** with temporal
    validity (``as of`` / ``until`` / ``SUPERSEDED``), grouped by kind, no truncation beyond the
    per-kind caps — via the shared ``format_recall_context`` (P3; replaces the old flat one-bullet
    list that dropped temporal/relationship info). ``render`` comes from ``memory.retrieval.render``
    (toggles + caps). The search's ``note`` follows the items. With no item, the section says how the search
    ``ended``: it found nothing useful, it couldn't run, or no search was needed."""
    items = format_recall_context(memories or [], render)
    body = "\n\n".join(part for part in (items, note.strip()) if part) if items \
        else _MEMORY_ENDED.get(ended, _EMPTY_SECTION)
    return ContextBlock(
        source="memory", heading=_MEMORY_HEADING, body=body, priority=_PRIORITY_MEMORY
    )


def fact_line(fact: Fact, name: str, today: date) -> str:
    """One fact as a turn's record reads it: its words, then who spoke of it, in the short form. Pure."""
    spoken = spoken_words(fact, person=name or THE_PERSON, character=YOU, today=today, short=True)
    return f"- {fact.fact}" + (f" ({spoken})" if spoken else "")


def day_words(day: str, today: date) -> str:
    """A stored day (YYYY-MM-DD) as a person reads it, with how far it is from today: "Tuesday, December 8 (in 2
    days)". Code counts the days, so the model doesn't."""
    try:
        when = date.fromisoformat(day)
    except ValueError:
        return day
    words = f"{when.strftime('%A, %B')} {when.day}" + ("" if when.year == today.year else f", {when.year}")
    apart = (when - today).days
    near = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(apart)
    return f"{words} ({near or (f'in {apart} days' if apart > 0 else f'{-apart} days ago')})"


def item_line(item: Item, name: str, today: date) -> str:
    """One item as a turn's record reads it: its kind, its own day when it has one, that it weighs heavily when it does, that
    its outcome isn't known when its day has passed, then its words; under it, who spoke of it. Pure."""
    parts = [KIND_WORDS.get(item.kind, item.kind)]
    if item.own_date:
        parts.append(day_words(item.own_date, today))
    if item.weight == "major":
        parts.append("weighs heavily")
    if item.state == OUTCOME_NOT_KNOWN:
        parts.append("outcome not known")
    spoken = spoken_words(item, person=name or THE_PERSON, character=YOU, today=today)
    return f"- {' · '.join(parts)}: {item.what}" + (f"\n    {spoken}" if spoken else "")


def ago(then: datetime, now: datetime) -> str:
    """How long ago ``then`` was, in the largest whole unit: minutes, hours, then days."""
    minutes = max(0, int((now - then).total_seconds() // 60))
    if minutes < 1:
        return "less than a minute ago"
    for size, unit in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            count = minutes // size
            return f"{count} {unit}{'' if count == 1 else 's'} ago"
    return ""


def left_out_line(count: int, began: str) -> str:
    """What the clock's line adds when the history leaves out the first ``count`` messages of the conversation going on
    (it began at ``began``, in words), so Hiro knows there is more and how to read it; "" with none. Pure."""
    if not count:
        return ""
    left = f"its first {count} messages aren't shown, and `look_up` reads them" if count > 1 else (
        "its first message isn't shown, and `look_up` reads it")
    return f"This conversation began {began}: {left}." if began else ""


def now_line(now: datetime, last_talked: datetime | None = None, left_out: str = "") -> str:
    """The house's date and time now: without it Hiro guessed the time from old messages and wrote "at 7:10 PM" into
    a reminder asked for "in 3 minutes" at 4 AM. With ``last_talked`` (the person's last message before this one,
    Mind B) it also says how long ago they last talked, then what the history leaves out of this conversation
    (``left_out``: :func:`left_out_line`). A reply reads it in its instructions
    (:func:`with_clock`)."""
    talked = f" You last talked {ago(last_talked, now)}." if last_talked is not None else ""
    return f"Now (the house's time): {now_words(now)}.{talked}{' ' + left_out if left_out else ''}"


def now_words(now: datetime) -> str:
    """The house's day and time as a turn reads it: "Thursday, November 19, 2026, 11:30 AM". Pure."""
    hour = now.strftime("%I").lstrip("0") or "12"
    return f"{now.strftime('%A, %B')} {now.day}, {now.year}, {hour}:{now.strftime('%M %p')}"


def memory_grounding_block(*, has_memory: bool, ended: str = "", name: str = "") -> ContextBlock | None:
    """The line under the memories, with no heading, like the citation instruction: how to use them when there are
    some, and to say so rather than guess when the search found nothing useful or couldn't run. None when no search
    was needed."""
    if has_memory:
        body = _MEMORY_GROUNDING_INSTRUCTION
    elif ended in _MEMORY_ENDED:
        body = _NO_MEMORY_INSTRUCTION.format(name=name or THE_PERSON)
    else:
        return None
    return ContextBlock(
        source="memory_grounding",
        heading="",
        body=body,
        priority=_PRIORITY_MEMORY_GROUNDING,
    )


def citation_block(*, has_sources: bool, cite_enabled: bool) -> ContextBlock | None:
    if not (has_sources and cite_enabled):
        return None
    return ContextBlock(
        source="citation", heading="", body=_CITATION_INSTRUCTION, priority=_PRIORITY_CITATION
    )


# --- helpers ----------------------------------------------------------------------------------


def _get(item: Any, key: str) -> Any:
    """Read ``key`` from a dict or an object (KnowledgeSource / memory hit)."""
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _xml_attr(value: Any) -> str:
    """Make a tag-attribute-safe one-liner (no double quotes / newlines)."""
    return " ".join(str(value or "").replace('"', "'").split())
