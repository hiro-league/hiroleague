"""What of a written reply is said aloud, and the pieces it is said in. Pure.

A reply is written to be read: what only the eye uses never reaches the voice (:func:`spoken`).

- A web address: Gemini doesn't read one out, and a reply that held one said some of its sentences twice (all three
  such replies did, of the 74 spoken by Dec 27, 2026). A markdown link keeps its words.
- Markdown's marks: bold, italics, code, headings, a list's bullets.
- Emoji, by the owner's choice (:data:`EMOJI_WAYS`): Google says nothing of what its voices do with one.
- A line that ends with no punctuation, or whose sentence only an emoji ended, gets its full stop: the voice pauses
  where the eye did.

:func:`pieces` cuts what is said into parts that can be made at the same time.
"""

from __future__ import annotations

import re

from ...domain.emoji import ONE

# What becomes of emoji: said as nothing; as nothing but for one laugh; or handed to the voice as written
EMOJI_SILENT, EMOJI_LAUGH, EMOJI_WRITTEN = "silent", "laugh", "written"
EMOJI_WAYS = (EMOJI_SILENT, EMOJI_LAUGH, EMOJI_WRITTEN)
# Gemini's own sound tag (``kit.TAG_GROUPS``), and the emoji that are one
_LAUGH = "<laugh>"
_LAUGHING = "😂🤣"

_MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\([^)\s]*\)")
# An address written to be opened. A site's bare name ("bbc.com") is said as a name, and stays
_ADDRESS = re.compile(r"<?(?:https?://|www\.)[^\s<>]+>?", re.IGNORECASE)
# The sentence's own punctuation, after the address: it stays
_AFTER = re.compile(r"[.,;:!?…،؛؟)]+$")
# What taking an address out leaves behind: brackets with nothing in them, a space before a comma, two spaces
_LEFT_OVER = ((re.compile(r"\(\s*\)"), ""), (re.compile(r"\s+(?=[.,;:!?…،؛؟])"), ""), (re.compile(r"[ \t]{2,}"), " "))

_LINE_MARK = re.compile(r"^\s*(?:#{1,6}\s+|[-*+•]\s+|>\s+)+")
# Marks around words; one inside a word (snake_case, 3*4) stays
_MARKS = re.compile(r"\*\*|__|~~|`+|(?<![\w*])\*(?=\S)|(?<=\S)\*(?![\w*])|(?<!\w)_(?=\S)|(?<=\S)_(?!\w)")

# An emoji with what is joined to it, and several side by side as one
_EMOJI = re.compile(rf"\s*{ONE}(?:[\s\u200d]*{ONE})*[\u200d\ufe0f]*\s*")
_EMOJI_AT_END = re.compile(rf"(?:\s*{ONE}[\u200d\ufe0f]*)+$")

_ENDS = ".!?…؟"
_PAUSES = _ENDS + ":;,،؛"
_CLOSES = "\"')]»”’"


def _without(found: re.Match[str]) -> str:
    address = found.group(0)
    end = _AFTER.search(address)
    if end is None:
        return ""
    # A bracket the address opened itself ("/Mercury_(planet)") closes with it
    return end.group(0) if address.count(")") > address.count("(") else end.group(0).replace(")", "")


def _stopped(text: str) -> str:
    """``text`` with a full stop when it ends with no punctuation: before the emoji that close it, if any."""
    text = text.rstrip()
    # A fix: the stop went after them ("Here 😄."), where the voice has no words to end
    if closing := _EMOJI_AT_END.search(text):
        return f"{_stopped(text[:closing.start()])} {closing.group(0).strip()}".strip()
    bare = text.rstrip(_CLOSES)
    return text if not bare or bare[-1] in _PAUSES or bare.endswith(_LAUGH) else f"{text}."


def _without_emoji(line: str, laugh: bool) -> tuple[str, bool]:
    """The line with its emoji out, and whether a laugh took the place of one."""
    said, at, laughed = "", 0, False
    for found in _EMOJI.finditer(line):
        said += line[at:found.start()]
        at = found.end()
        rest = line[at:]
        # An emoji often ends a sentence by itself; before a small letter or punctuation, the sentence goes on
        if rest and not (rest[0].islower() or rest[0] in _PAUSES + _CLOSES):
            said = _stopped(said)
        if laugh and not laughed and any(e in found.group(0) for e in _LAUGHING):
            said, laughed = f"{_stopped(said)} {_LAUGH}", True
        said += " " if rest and rest[0] not in _PAUSES + _CLOSES else ""
    return (said + line[at:]).strip(), laughed


def spoken(text: str, emoji: str = EMOJI_SILENT) -> str:
    """``text`` as the voice is given it, a line for each of its lines; empty when nothing of it is said (a reply that
    is only a link). ``emoji``: one of :data:`EMOJI_WAYS`; the laugh comes once a reply."""
    lines: list[str] = []
    laugh = emoji == EMOJI_LAUGH
    for line in text.split("\n"):
        said = _ADDRESS.sub(_without, _MARKDOWN_LINK.sub(r"\1", line))
        said = _MARKS.sub("", _LINE_MARK.sub("", said))
        if emoji != EMOJI_WRITTEN:
            said, laughed = _without_emoji(said, laugh)
            laugh = laugh and not laughed
        for left, instead in _LEFT_OVER:
            said = left.sub(instead, said)
        said = said.strip()
        if re.search(r"\w", said) or (emoji == EMOJI_WRITTEN and _EMOJI.search(said)):
            lines.append(_stopped(said) if re.search(r"\w", said.replace(_LAUGH, "")) else said)
    return "\n".join(lines) if any(re.search(r"\w", line.replace(_LAUGH, "")) for line in lines) else ""


# A piece is about five seconds of speech at least: shorter ones save no more time, and each piece is one more place
# where the voice starts afresh (measured on the replies spoken by Dec 27, 2026: about 11 letters a second)
PIECE_LETTERS = 60
# The emoji after a sentence's end are its own. A fix: with emoji as written, a piece could open on the one before it
_SENTENCE_END = re.compile(
    rf"(?<=[{_ENDS}])[{re.escape(_CLOSES)}]*(?:\s*{ONE}[\u200d\ufe0f]*)*\s+(?![a-z]|{ONE})|\n+")


def link_lines(text: str) -> str:
    """The lines of a reply that hold a web address: what goes as text beside a voice that stands for the words. Pure."""
    return "\n".join(line.strip() for line in text.splitlines() if _ADDRESS.search(line))


def sentences(said: str) -> list[str]:
    """The sentences of what is said: each line is one or more, and a full stop before a small letter ends none."""
    out, at = [], 0
    for end in _SENTENCE_END.finditer(said):
        out.append(said[at:end.end()])
        at = end.end()
    ended: list[str] = []
    for sentence in (" ".join(part.split()) for part in [*out, said[at:]]):
        if ended and sentence and not re.search(r"\w", sentence):  # a line of emoji goes with the words before it
            ended[-1] += f" {sentence}"
        elif sentence:
            ended.append(sentence)
    return ended


def pieces(said: str, letters: int = PIECE_LETTERS) -> list[str]:
    """What is said, in the parts it is made in: whole sentences only, short ones together until a part holds
    ``letters``, and a short last one with the part before it."""
    out: list[str] = []
    part = ""
    for sentence in sentences(said):
        part = f"{part} {sentence}" if part else sentence
        if len(part) >= letters:
            out.append(part)
            part = ""
    if part and out and len(part) < letters / 2:
        out[-1] = f"{out[-1]} {part}"
    elif part:
        out.append(part)
    return out
