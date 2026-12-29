"""How Hiro replies: in text, in voice, or both. One setting for each person (``people.replies_with``), and the
house's for whoever chose none (``prefs.voice.replies_with``). The core decides from it for each reply, on every
channel; no message asks for a voice itself.

- **same**: a voice message is answered in voice, a written one in text.
- **text**, **voice**, **both**: always that.
- **random**: text or voice, evenly, picked for each reply.

Where a message shows its words beside its voice (the Chats page, the phone app), "voice" is the words with their
voice. On WhatsApp it is the voice note alone, with the lines that hold a link as text.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Literal, get_args

SAME, TEXT, VOICE, BOTH, RANDOM = "same", "text", "voice", "both", "random"
ReplyWay = Literal["same", "text", "voice", "both", "random"]
REPLY_WAYS: tuple[str, ...] = get_args(ReplyWay)
HOUSES = ""  # a person's own setting, not chosen: the house's is theirs


@dataclass(frozen=True)
class ReplyAs:
    """How one reply goes: with a voice, and whether the voice stands for the words where it can go alone."""

    voice: bool
    alone: bool = False


def way_words(way: str) -> str:
    """``way`` when it is one, or "" (the house's); ``ValueError`` names the ways otherwise. Pure."""
    asked = (way or "").strip().lower()
    if asked and asked not in REPLY_WAYS:
        raise ValueError(f"How Hiro replies is one of {', '.join(REPLY_WAYS)}, or empty for the house's; not {way!r}")
    return asked


def reply_as(way: str, *, to_voice: bool, coin: float | None = None) -> ReplyAs:
    """How one reply goes by ``way``: ``to_voice`` when it answers a voice message. ``coin`` (0 to 1) stands for the
    random pick in a test."""
    if way == RANDOM:
        way = VOICE if (random.random() if coin is None else coin) < 0.5 else TEXT  # noqa: S311 (no secret)
    if way == BOTH:
        return ReplyAs(voice=True)
    spoken = way == VOICE or (way == SAME and to_voice)
    return ReplyAs(voice=spoken, alone=spoken)


__all__ = ["BOTH", "HOUSES", "RANDOM", "REPLY_WAYS", "SAME", "TEXT", "VOICE", "ReplyAs", "ReplyWay", "reply_as",
           "way_words"]
