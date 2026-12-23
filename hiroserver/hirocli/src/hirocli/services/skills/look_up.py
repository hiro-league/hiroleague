"""What a look up answers (the harness plan, phase 3): a heading of what Hiro knows about the person, or the earlier
part of the conversation going on, opened for one turn. It opens what the turn names and nothing else: it never
searches across everything, and never a conversation that ended. The tool is ``tools/look_up.py``; the texts are
Michel's approved ones (the design's "Draft prompts"), but for the four lines marked below.

A later turn reads what a look up asked for (:func:`asked_for`), never what it found. Pure.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .facts import Heading, key

# What Hiro names to read the earlier part of the conversation
THIS_CONVERSATION = "This conversation"
# The longest answer, in characters, and the longest message within it
_ANSWER_CHARS = 12_000
_MESSAGE_CHARS = 1_500
# What a later turn reads of the call, at most
_LATER_CHARS = 200

_NOTHING_KNOWN = "You know nothing about them yet."
_NO_HEADING = 'There is no heading named "{asked}". The headings: {headings}.'
_NOT_SAID = 'Nothing in the earlier part of this conversation holds "{words}".'
# Not in the approved texts, which give no words for these cases: a heading without the words asked for, an answer past
# its set length (after the web page's own), and a conversation shown whole
_NOT_KNOWN = 'Nothing under "{heading}" holds "{words}".'
_LONGER = "(There is more: the rest isn't shown.)"
_ALL_SHOWN = "All of this conversation is in front of you."


@dataclass(frozen=True)
class Said:
    """One message of the earlier part of the conversation: when, who wrote it, and its words."""

    at: str
    who: str
    words: str


def one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[:most]}…"


def holding(lines: Sequence[str], words: str) -> list[str]:
    """The lines that hold every one of ``words``, in any case; with none, those that hold any of them. Every line
    with no words."""
    terms = words.casefold().split()
    if not terms:
        return list(lines)
    folded = [(line, line.casefold()) for line in lines]
    return ([line for line, text in folded if all(t in text for t in terms)]
            or [line for line, text in folded if any(t in text for t in terms)])


def _find(asked: str, headings: Sequence[Heading]) -> list[Heading]:
    """The headings a name means: the one named with its skill, else each one of that name."""
    wanted = key(asked)
    return [h for h in headings if key(h.full) == wanted] or [h for h in headings if key(h.own) == wanted]


def answer(asked: Sequence[str], words: str, headings: Sequence[Heading], earlier: Sequence[Said]) -> str:
    """The look up's answer, as the model reads it: each thing asked for in full under its name, once, in the order
    asked, up to a set length. ``headings``: every one Hiro may read, with all it holds; ``earlier``: the messages of
    this conversation the turn doesn't show, oldest first."""
    words = one_line(words)
    parts: list[tuple[str, list[str]]] = []
    done: set[str] = set()
    for name in [one_line(a) for a in asked] or [""]:
        if key(name) in done:
            continue
        done.add(key(name))
        if key(name) == key(THIS_CONVERSATION):
            parts.append(_conversation(words, earlier))
        elif not headings:
            if _NOTHING_KNOWN not in done:
                done.add(_NOTHING_KNOWN)
                parts.append((_NOTHING_KNOWN, []))
        elif found := _find(name, headings):
            for heading in found:
                if heading.full not in done:
                    done.add(heading.full)
                    parts.append(_heading(heading, words))
        else:
            parts.append((_NO_HEADING.format(asked=name, headings="; ".join(h.full for h in headings)), []))
    return _within(parts)


def _heading(heading: Heading, words: str) -> tuple[str, list[str]]:
    held = holding([one_line(f.fact) for f in heading.facts], words)
    if not held:
        return _NOT_KNOWN.format(heading=heading.name, words=words), []
    return f"{heading.name}:", [f"- {fact}" for fact in held]


def _conversation(words: str, earlier: Sequence[Said]) -> tuple[str, list[str]]:
    if not earlier:
        return _ALL_SHOWN, []
    said = [f"[{m.at}] {m.who}: {_cut(one_line(m.words), _MESSAGE_CHARS)}" for m in earlier]
    held = holding(said, words)
    return (f"{THIS_CONVERSATION}:", held) if held else (_NOT_SAID.format(words=words), [])


def _within(parts: Sequence[tuple[str, list[str]]]) -> str:
    """The parts one under the other, each cut where the whole answer reaches its set length, saying so."""
    left = _ANSWER_CHARS
    out = []
    for head, lines in parts:
        kept = []
        for line in lines:
            if len(line) > left:
                kept.append(_LONGER)
                break
            left -= len(line)
            kept.append(line)
        out.append("\n".join([head, *kept]))
    return "\n\n".join(out)


def asked_for(asked: Sequence[str], words: str) -> str:
    """What a later turn reads of the call: the names it asked for, and the words, never what it found."""
    names = ", ".join(dict.fromkeys(name for a in asked if (name := one_line(a)))) or "nothing"
    words = one_line(words)
    return _cut(f"{names} (words: {words})" if words else names, _LATER_CHARS)


__all__ = ["THIS_CONVERSATION", "Said", "answer", "asked_for", "holding"]
