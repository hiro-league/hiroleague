"""What Hiro expresses with a message (Hiro Row 1 - Body): the standard every character reads, and the one form it is
kept in.

The mind names a feeling and its strength while it writes Hiro's words: a reply's final answer, the character's
wording of a reminder or a check-in, a wake's decision. Each of those calls answers in fields, the words in one and
the feeling beside them, never inside the words. The one way to speak (``runtime/speak.py``) keeps the expression
under :data:`EXPRESSION_KEY` in the message's metadata, and the admin's chat page hands it to the face.

The standard says what Hiro feels, never how a face shows it: dots, colours and glow are the character's body. A
feeling is asked for only when the character's feelings are on (``Character.emotions_enabled``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

# The key a message's metadata keeps its expression under
EXPRESSION_KEY = "expression"

# Who picked it: the mind, while it wrote the words (phase 5 adds the decision model)
BY_MIND = "mind"

# The feelings that can be picked, each with its one-line meaning (read by the mind, and later the decision model),
# in the order the answer's form lists them. The first is where every other one falls back to.
NEUTRAL = "neutral"
FEELINGS: dict[str, str] = {
    NEUTRAL: "nothing in particular",
    "happy": "glad: good news, a nice moment, something to enjoy together",
    "concerned": "worried or uneasy: a problem, bad news, something hard for the person",
}


def _feeling_words() -> str:
    """The feeling field's description: every name with its meaning. Pure."""
    names = [f'"{name}" ({meaning})' for name, meaning in FEELINGS.items()]
    listed = f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0]
    return f"How you feel about what you say: {listed}"


FEELING_WORDS = _feeling_words()
STRENGTH_WORDS = "How strongly you feel it, from 0 (barely) to 1 (fully)"


class ReplyForm(BaseModel):
    """A reply's final answer when the character's feelings are on: the reply, and the feeling beside it. The
    descriptions are the prompt's ("Output format", ``{name}`` filled in)."""

    reply: str = Field(description="Your reply to {name}, exactly as {name} reads it")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)


class WordedForm(BaseModel):
    """The character's wording of a reminder or a check-in when its feelings are on: the message, and the feeling
    beside it. The call carries the form (structured output), so the prompt doesn't list it."""

    message: str = Field(description="The message, exactly as it is sent")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)


def read_reply(text: str) -> tuple[str, dict[str, Any] | None]:
    """A reply's words and its expression, out of a final answer asked for in :class:`ReplyForm`: the JSON object in
    it (a model may put a code fence or a word of its own around it). An answer that can't be read as the form is
    plain words with no expression; one whose reply is empty is the whole text. Pure."""
    first, last = text.find("{"), text.rfind("}")
    if first < 0 or last <= first:
        return text, None
    try:
        found = json.loads(text[first:last + 1])
    except ValueError:  # not JSON after all: the model wrote plain words that hold braces
        return text, None
    if not isinstance(found, dict):
        return text, None
    words = found.get("reply")
    if not isinstance(words, str) or not words.strip():
        return text, None
    return words.strip(), expression_of(found.get("feeling"), found.get("strength"))


def expression_of(feeling: Any, strength: Any = None, *, by: str = BY_MIND) -> dict[str, Any] | None:
    """The expression to keep for a feeling and a strength as a model gave them; None when the feeling is no name of
    the standard (the message then has no expression, and the face stays at rest). A strength that isn't a number is
    full strength; one outside 0 to 1 is brought inside. Pure."""
    name = str(feeling or "").strip().lower()
    if name not in FEELINGS:
        return None
    try:
        level = float(strength) if strength is not None else 1.0
    except (TypeError, ValueError):  # a word where a number belongs: the feeling still holds, at full strength
        level = 1.0
    if level != level:  # NaN
        level = 1.0
    return {"feeling": name, "strength": round(min(1.0, max(0.0, level)), 2), "by": by}


def expression_in(metadata: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A kept message's expression, read back from its metadata; None for a message with none. Pure."""
    value = (metadata or {}).get(EXPRESSION_KEY)
    if not isinstance(value, Mapping):
        return None
    return expression_of(value.get("feeling"), value.get("strength"), by=str(value.get("by") or BY_MIND))


__all__ = ["BY_MIND", "EXPRESSION_KEY", "FEELINGS", "FEELING_WORDS", "NEUTRAL", "ReplyForm", "STRENGTH_WORDS",
           "WordedForm", "expression_in", "expression_of", "read_reply"]
