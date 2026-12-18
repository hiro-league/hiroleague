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
# The key a person's message keeps Hiro's reaction to it under: how Hiro feels on reading it, picked while Hiro thinks
# of its answer (``runtime/agent_graph/nodes/reaction.py``). The reply keeps its own feeling, under EXPRESSION_KEY
REACTION_KEY = "reaction"

# Who picked it: the mind, while it wrote the words, or a decision model, from the finished words (phase 5,
# ``services/feelings/picker.py``; the owner's choice is ``prefs.feelings.way``)
BY_MIND = "mind"
BY_MODEL = "model"

# The feelings that can be picked, each with its one-line meaning (read by the mind and by the decision model),
# in the order the answer's form lists them: grouped as the face's families are, from at rest to firm. The first is
# where every other one falls back to. Each name is an expression of the face (the admin's
# ``hiro-face/body/expressions.json``); a meaning says "the person", since the wording call doesn't fill in a name.
NEUTRAL = "neutral"
FEELINGS: dict[str, str] = {
    NEUTRAL: "nothing in particular",
    "calm": "at ease: a quiet, settled moment",
    "happy": "glad: good news, a nice moment, something to enjoy together",
    "excited": "thrilled: something big and good is happening or coming",
    "amused": "finding something funny",
    "playful": "joking or teasing, in fun",
    "proud": "pleased with what the person did, or what you did together",
    "grateful": "thankful for something the person did or said",
    "approving": "agreeing: a good idea, the right choice",
    "affectionate": "fond of the person: a warm, close moment",
    "empathetic": "feeling with the person in something hard they share with you",
    "hopeful": "looking forward to something good that may come",
    "interested": "paying attention, wanting to hear more",
    "curious": "wondering: a question, something new to find out",
    "fascinated": "absorbed: something deeply interesting",
    "surprised": "caught off guard: something unexpected",
    "amazed": "astonished: something remarkable, hard to believe",
    "impressed": "admiring what the person did or made",
    "confused": "not following: something doesn't make sense",
    "doubtful": "unsure it is true, or a good idea",
    "embarrassed": "awkward: a slip of your own, a clumsy moment",
    "concerned": "attentive to a problem, and calm: bad news, something hard for the person",
    "worried": "uneasy and restless: something may go wrong, and it matters",
    "sorry": "apologising: you got something wrong or let the person down",
    "afraid": "frightened and holding still: something risky or threatening",
    "scared": "very frightened: something alarming is happening now",
    "sad": "down: a loss, a letdown, something painful",
    "heartbroken": "deeply hurt: a grave loss, very painful news",
    "disappointed": "let down: something didn't turn out as hoped",
    "tired": "worn out: a long day, a late hour",
    "bored": "uninterested: something dull or repeated",
    "disagreeing": "seeing it differently, and saying so kindly",
    "annoyed": "mildly irritated: something tiresome or a little unfair",
    "angry": "angry for the person: someone treated them badly, never at them",
    "determined": "set on getting something done",
}


def _feeling_words() -> str:
    """The feeling field's description: every name with its meaning. Pure."""
    names = [f'"{name}" ({meaning})' for name, meaning in FEELINGS.items()]
    listed = f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0]
    return f"How you feel about what you say: {listed}"


FEELING_WORDS = _feeling_words()

# The strip's signs the mind may name with what it says (Hiro Row 1 - Body, phase 6): a word or a symbol on the strip
# above the head, each with its one-line meaning. They say what Hiro expresses, never how a face shows it. Each is a
# sign of the face's body marked "In Hiro" (the admin's ``hiro-face/body/strip-signs.json``); a sign Michel makes in
# the expression editor joins this set only here.
STRIP_SIGNS: dict[str, str] = {
    "no": "firmly against something, or refusing",
    "yes": "all for it",
    "love": "warm affection for the person",
    "wow": "amazed, or deeply impressed",
    "haha": "laughing at something funny",
    "hmm": "thinking it over, not sure yet",
}


def _strip_words() -> str:
    """The strip field's description: every sign with its meaning, and none. Pure."""
    listed = ", ".join(f'"{key}" ({meaning})' for key, meaning in STRIP_SIGNS.items())
    return f'A sign that goes with this message, only when one fits it strongly: {listed}; or "" for none'


STRIP_WORDS = _strip_words()

# The actions the mind may name with what it says (Hiro Row 1 - Body, actions on the face): an event on the face with
# a beginning and an end, played over the feeling, then gone. Each is an action of the face's body (the admin's
# ``hiro-face/body/actions.json``); one joins this set only here. Turning off is the body's too, but no reply names it
# until what ends it (the person's next message) is built.
ACTIONS: dict[str, str] = {
    "laughing": "laughing out loud at something really funny",
}
# When the action plays: before the words (at what the person said), during them, or after them (at Hiro's own)
WHEN_BEFORE = "before"
ACTION_WHEN: tuple[str, ...] = (WHEN_BEFORE, "during", "after")


def _action_words() -> str:
    """The action field's description: every action with its meaning, and none. Pure."""
    listed = ", ".join(f'"{key}" ({meaning})' for key, meaning in ACTIONS.items())
    return f'An action on your face that goes with this message, only when the moment truly calls for it: {listed}; ' \
           'or "" for none'


ACTION_WORDS = _action_words()
ACTION_WHEN_WORDS = 'When the action plays, if there is one: "before" your words (at what the person said), "during" them, ' \
                    'or "after" them (at your own words)'
STRENGTH_WORDS = "How strongly you feel it, from 0 (barely) to 1 (fully)"


class ReplyForm(BaseModel):
    """A reply's final answer when the character's feelings are on: the reply, and the feeling beside it. The
    descriptions are the prompt's ("Output format", ``{name}`` filled in)."""

    reply: str = Field(description="Your reply to {name}, exactly as {name} reads it")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=WHEN_BEFORE, description=ACTION_WHEN_WORDS)


class WordedForm(BaseModel):
    """The character's wording of a reminder or a check-in when its feelings are on: the message, and the feeling
    beside it. The call carries the form (structured output), so the prompt doesn't list it."""

    message: str = Field(description="The message, exactly as it is sent")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=WHEN_BEFORE, description=ACTION_WHEN_WORDS)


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
    return words.strip(), expression_of(found.get("feeling"), found.get("strength"), strip=found.get("strip"),
                                        action=found.get("action"), action_when=found.get("action_when"))


def expression_of(feeling: Any, strength: Any = None, *, by: str = BY_MIND, strip: Any = None, action: Any = None,
                  action_when: Any = None) -> dict[str, Any] | None:
    """The expression to keep for a feeling and a strength as a model gave them; None when the feeling is no name of
    the standard (the message then has no expression, and the face stays at rest). A strength that isn't a number is
    full strength; one outside 0 to 1 is brought inside. A strip's sign of the standard rides with it (``strip``);
    any other, or none, is left out. So does an action of the standard (``action``), kept as ``{"name", "when"}``: a
    ``when`` outside :data:`ACTION_WHEN` is before the words. Pure."""
    name = str(feeling or "").strip().lower()
    if name not in FEELINGS:
        return None
    try:
        level = float(strength) if strength is not None else 1.0
    except (TypeError, ValueError):  # a word where a number belongs: the feeling still holds, at full strength
        level = 1.0
    if level != level:  # NaN
        level = 1.0
    kept: dict[str, Any] = {"feeling": name, "strength": round(min(1.0, max(0.0, level)), 2), "by": by}
    sign = str(strip or "").strip().lower()
    if sign in STRIP_SIGNS:
        kept["strip"] = sign
    act = str(action or "").strip().lower()
    if act in ACTIONS:
        when = str(action_when or "").strip().lower()
        kept["action"] = {"name": act, "when": when if when in ACTION_WHEN else WHEN_BEFORE}
    return kept


def expression_in(metadata: Mapping[str, Any] | None, key: str = EXPRESSION_KEY) -> dict[str, Any] | None:
    """A kept message's expression (or, with ``key`` :data:`REACTION_KEY`, the reaction a person's message carries),
    read back from its metadata; None for a message with none. One whose feeling was switched off keeps its action
    alone (:func:`switched`). Pure."""
    value = (metadata or {}).get(key)
    if not isinstance(value, Mapping):
        return None
    action = value.get("action")
    name, when = (action.get("name"), action.get("when")) if isinstance(action, Mapping) else (None, None)
    by = str(value.get("by") or BY_MIND)
    if value.get("feeling") is None:
        acted = expression_of(NEUTRAL, by=by, action=name, action_when=when)
        return switched(acted, feeling=False, action=True)
    return expression_of(value.get("feeling"), value.get("strength"), by=by, strip=value.get("strip"), action=name,
                         action_when=when)


def switched(expression: dict[str, Any] | None, *, feeling: bool, action: bool) -> dict[str, Any] | None:
    """``expression`` with what the owner's switches leave out (``prefs.feelings``, an experiment): with the feeling
    off, its feeling, strength and strip's sign go and its action stays alone; with the action off, the action goes.
    None when nothing is left. Pure."""
    if expression is None:
        return None
    kept = dict(expression)
    if not feeling:
        for part in ("feeling", "strength", "strip", "probability"):
            kept.pop(part, None)
    if not action:
        kept.pop("action", None)
    return kept if kept.get("feeling") or kept.get("action") else None


__all__ = ["ACTIONS", "ACTION_WHEN", "ACTION_WHEN_WORDS", "ACTION_WORDS", "BY_MIND", "BY_MODEL", "EXPRESSION_KEY",
           "FEELINGS", "FEELING_WORDS", "NEUTRAL", "REACTION_KEY", "ReplyForm", "STRENGTH_WORDS", "STRIP_SIGNS", "STRIP_WORDS",
           "WHEN_BEFORE", "WordedForm", "expression_in", "expression_of", "read_reply", "switched"]
