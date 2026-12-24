"""What Hiro expresses with a message (Hiro Row 1 - Body): the standard every character reads, and the one form it is
kept in.

The mind names a feeling and its strength while it writes Hiro's words: a reply's final answer, the character's
wording of a reminder or a check-in, a wake's decision. Each of those calls answers in fields, the words in one and
the feeling beside them, never inside the words. With them it may name a sign for the strip and an action. When the
owner chose the decision model (``prefs.feelings.way``), it picks all of these from the finished words instead
(``services/feelings/picker.py``), out of the same lists. The one way to speak (``runtime/speak.py``) keeps the
expression under :data:`EXPRESSION_KEY` in the message's metadata, and the admin's chat page hands it to the face.

The standard says what Hiro feels, never how a face shows it: dots, colours and glow are the character's body. A
feeling is asked for only when the character's feelings are on (``Character.emotions_enabled``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

# The key a message's metadata keeps its expression under
EXPRESSION_KEY = "expression"
# The key a person's message keeps Hiro's reaction to it under: how Hiro feels on reading it, picked while Hiro thinks
# of its answer (``runtime/agent_graph/nodes/reaction.py``). The reply keeps its own feeling, under EXPRESSION_KEY
REACTION_KEY = "reaction"

# The key a message keeps beside either of them: each part that didn't show and why (phase 12), for the words under the
# message on the admin's chat page. Apart from what the face reads, so a part left out is never drawn
NOT_SHOWN_KEY = "not_shown"
# The parts of an expression, as its own keys name them; a reaction has no sign
FEELING_PART, SIGN_PART, ACTION_PART = "feeling", "strip", "action"
REPLY_PARTS = (FEELING_PART, SIGN_PART, ACTION_PART)
REACTION_PARTS = (FEELING_PART, ACTION_PART)
# Why a part didn't show: the page puts each in words (the admin's ``messages/felt-lines.ts``)
WHY_OFF = "off"  # the owner's switch is off
WHY_CHARACTER_OFF = "character_off"  # the character's feelings are off
WHY_UNSURE = "unsure"  # picked, but less likely than the owner's floor (with its name and chance)
WHY_LATELY = "lately"  # kept rare: one went with the chat's last few messages
WHY_ACTION_HAS_ONE = "action_has_one"  # a sign: the action brings its own
WHY_NO_FEELING = "no_feeling"  # a sign: it goes with a feeling only
WHY_NONE = "none"  # the decision model chose none
WHY_MIND_NONE = "mind_none"  # the mind named none
WHY_REFUSED = "refused"  # the decision model gave no answer to this question
WHY_TIME = "time"  # no answer in time (with the limit)
WHY_LIMIT = "limit"  # the decision profile is at its limit
WHY_NO_PROFILE = "no_profile"  # no decision profile is set
WHY_FAILED = "failed"  # the decision couldn't be had, or a bug kept it away
WHY_NO_WORDS = "no_words"  # the person's message has no words to react to
WHY_PLAIN = "plain"  # words the character didn't write carry no feeling
WHY_LATE = "late"  # a reaction that came once the reply was out (with its name)

# Who picked it: the mind, while it wrote the words, or a decision model, from the finished words (phase 5,
# ``services/feelings/picker.py``; the owner's choice is ``prefs.feelings.way``)
BY_MIND = "mind"
BY_MODEL = "model"

# The feelings that can be picked, each with its one-line meaning (read by the mind and by the decision model),
# in the order the answer's form lists them: grouped as the face's families are, from at rest to firm. The first is
# where every other one falls back to. Each name is an expression of the face (the admin's
# ``hiro-face/body/expressions.json``); a meaning says "the person", since the wording call doesn't fill in a name.
# They live in ``feelings.json`` beside this file, which the expression editor shows and changes (phase 10): a
# meaning says what counts as its feeling, as the decision models' makers advise for every option.
NEUTRAL = "neutral"
FEELINGS_FILE = Path(__file__).with_name("feelings.json")


def _feelings() -> dict[str, str]:
    """The standard's feelings and their meanings, from :data:`FEELINGS_FILE`, in its order (blocking, at import)."""
    return dict(json.loads(FEELINGS_FILE.read_text(encoding="utf-8"))["feelings"])


FEELINGS: dict[str, str] = _feelings()


def _feeling_words(what: str = "How you feel about what you say") -> str:
    """The feeling field's description: ``what`` it asks, then every name with its meaning. Pure."""
    names = [f'"{name}" ({meaning})' for name, meaning in FEELINGS.items()]
    listed = f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0]
    return f"{what}: {listed}"


FEELING_WORDS = _feeling_words()
# A reply's own feeling, as Hiro gives it: its face already reacted to the person's message while it thought
# (Hiro Row 1 - Body, phase 10), and the two can differ
REPLY_FEELING_WORDS = _feeling_words(
    "How you feel as you give this reply, which can differ from how {name}'s message first struck you")

# The strip's signs that can go with a message (Hiro Row 1 - Body, phase 6): a word or a symbol on the strip above the
# head, each with its one-line meaning, read by the mind and by the decision model. They say what Hiro expresses, never
# how a face shows it. Each is a sign of the face's body marked "In Hiro" (the admin's
# ``hiro-face/body/strip-signs.json``); a sign Michel makes in the expression editor joins this set only here.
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

# The actions that can go with a message (Hiro Row 1 - Body, actions on the face), read by the mind and by the decision
# model: an event on the face with a beginning and an end, played over the feeling, then gone. Each is an
# action of the face's body (the admin's ``hiro-face/body/actions.json``); one joins this set only here. Turning off is
# the body's too, but no reply names it until what ends it (the person's next message) is built.
ACTIONS: dict[str, str] = {
    "laughing": "laughing out loud at something really funny",
    "crying": "crying at something deeply sad or moving",
    "singing": "singing along: a happy moment, a song, a celebration",
    "whistling": "whistling a tune: carefree, impressed, or passing the time",
    "falls-asleep": "falling asleep: very late, something very dull, or saying good night",
    "wakes-up": "waking up: good morning, or coming back after a long quiet",
    "play-dead": "playing dead, in fun: a terrible joke, or a pretend defeat",
}
# When the action plays: before the words (at what the person said), during them, or after them (at Hiro's own)
WHEN_BEFORE = "before"
ACTION_WHEN: tuple[str, ...] = (WHEN_BEFORE, "during", "after")
# These come after the words whatever was picked (Michel, Dec 18, 2026): Hiro can't talk while it sleeps or plays dead,
# and the decision model said "during" for a good night each time
AFTER_WORDS: frozenset[str] = frozenset({"falls-asleep", "play-dead"})


def _action_words() -> str:
    """The action field's description: every action with its meaning, and none. Pure."""
    listed = ", ".join(f'"{key}" ({meaning})' for key, meaning in ACTIONS.items())
    return f'An action on your face that goes with this message, only when the moment truly calls for it: {listed}; ' \
           'or "" for none'


ACTION_WORDS = _action_words()
ACTION_WHEN_WORDS = 'When the action plays, if there is one: "before" your words (at what the person said), "during" them, ' \
                    'or "after" them (at your own words)'
# A reply's action plays during its words or after them: what comes before them is the reaction's (phase 10)
REPLY_WHEN = ("during", "after")
REPLY_WHEN_WORDS = 'When the action plays, if there is one: "during" your words, or "after" them'
STRENGTH_WORDS = "How strongly you feel it, from 0 (barely) to 1 (fully)"


class ReplyForm(BaseModel):
    """A reply's final answer when the character's feelings are on: the reply, and the feeling beside it. The
    descriptions are the prompt's ("Output format", ``{name}`` filled in)."""

    reply: str = Field(description="Your reply to {name}, exactly as {name} reads it")
    feeling: str = Field(default="", description=REPLY_FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=REPLY_WHEN[0], description=REPLY_WHEN_WORDS)


class WordedForm(BaseModel):
    """The character's wording of a reminder or a check-in when its feelings are on: the message, and the feeling
    beside it. The call carries the form (structured output), so the prompt doesn't list it."""

    message: str = Field(description="The message, exactly as it is sent")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=WHEN_BEFORE, description=ACTION_WHEN_WORDS)


def _form_in(text: str) -> dict[str, Any] | None:
    """The JSON object in a final answer, or None. Pure."""
    first, last = text.find("{"), text.rfind("}")
    if first < 0 or last <= first:
        return None
    try:
        found = json.loads(text[first:last + 1])
    except ValueError:  # not JSON after all: the model wrote plain words that hold braces
        return None
    return found if isinstance(found, dict) else None


def says_nothing(text: str) -> bool:
    """Whether a final answer holds no words for the person: nothing at all, or the form of :class:`ReplyForm` with
    an empty reply. Pure."""
    if not text.strip():
        return True
    words = (_form_in(text) or {}).get("reply")
    return isinstance(words, str) and not words.strip()


def read_reply(text: str) -> tuple[str, dict[str, Any] | None]:
    """A reply's words and its expression, out of a final answer asked for in :class:`ReplyForm`: the JSON object in
    it (a model may put a code fence or a word of its own around it). An answer that can't be read as the form is
    plain words with no expression; one whose reply is empty is the whole text. Pure."""
    found = _form_in(text)
    if found is None:
        return text, None
    words = found.get("reply")
    if not isinstance(words, str) or not words.strip():
        return text, None
    # A reply's action plays during its words or after them; any other "when" is during them (phase 10)
    when = str(found.get("action_when") or "").strip().lower()
    return words.strip(), expression_of(found.get("feeling"), found.get("strength"), strip=found.get("strip"),
                                        action=found.get("action"),
                                        action_when=when if when in REPLY_WHEN else REPLY_WHEN[0])


def when_of(action: str, when: Any) -> str:
    """When ``action`` plays beside a message's words, from what was picked: after them for one of
    :data:`AFTER_WORDS`; a ``when`` outside :data:`ACTION_WHEN` is before them. An action picked with no ``when`` is a
    reaction's, which plays while Hiro thinks: before. Pure."""
    picked = str(when or "").strip().lower()
    if picked and action in AFTER_WORDS:
        return "after"
    return picked if picked in ACTION_WHEN else WHEN_BEFORE


def expression_of(feeling: Any, strength: Any = None, *, by: str = BY_MIND, strip: Any = None, action: Any = None,
                  action_when: Any = None) -> dict[str, Any] | None:
    """The expression to keep for a feeling and a strength as a model gave them; None when the feeling is no name of
    the standard (the message then has no expression, and the face stays at rest). A strength that isn't a number is
    full strength; one outside 0 to 1 is brought inside. A strip's sign of the standard rides with it (``strip``);
    any other, or none, is left out. So does an action of the standard (``action``), kept as ``{"name", "when"}``
    (:func:`when_of`). Pure."""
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
        kept["action"] = {"name": act, "when": when_of(act, action_when)}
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


def why_not(why: str, **details: Any) -> dict[str, Any]:
    """One part's reason, as :data:`NOT_SHOWN_KEY` keeps it: ``{"why": ...}`` with what the words need (a name, a
    chance, a time limit), left out when empty. Pure."""
    return {"why": why, **{key: value for key, value in details.items() if value not in (None, "")}}


def not_shown(shown: Mapping[str, Any] | None, reasons: Mapping[str, Mapping[str, Any]], parts: tuple[str, ...],
              otherwise: str) -> dict[str, dict[str, Any]]:
    """Every one of ``parts`` that ``shown`` (an expression or a reaction, None for none) doesn't carry, with its
    reason: the one in ``reasons``, else ``otherwise``. Pure."""
    return {part: dict(reasons.get(part) or why_not(otherwise)) for part in parts if not (shown or {}).get(part)}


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


__all__ = ["ACTIONS", "ACTION_PART", "ACTION_WHEN", "ACTION_WHEN_WORDS", "ACTION_WORDS", "AFTER_WORDS", "BY_MIND", "BY_MODEL",
           "EXPRESSION_KEY", "FEELINGS", "FEELINGS_FILE", "FEELING_PART", "FEELING_WORDS", "NEUTRAL", "NOT_SHOWN_KEY",
           "REACTION_KEY", "REACTION_PARTS", "REPLY_FEELING_WORDS", "REPLY_PARTS", "REPLY_WHEN", "REPLY_WHEN_WORDS",
           "ReplyForm", "SIGN_PART", "STRENGTH_WORDS", "STRIP_SIGNS", "STRIP_WORDS", "WHEN_BEFORE",
           "WHY_ACTION_HAS_ONE", "WHY_CHARACTER_OFF", "WHY_FAILED", "WHY_LATE", "WHY_LATELY", "WHY_LIMIT",
           "WHY_MIND_NONE", "WHY_NONE", "WHY_NO_FEELING", "WHY_NO_PROFILE", "WHY_NO_WORDS", "WHY_OFF", "WHY_PLAIN",
           "WHY_REFUSED", "WHY_TIME", "WHY_UNSURE", "WordedForm", "expression_in", "expression_of", "not_shown",
           "read_reply", "switched", "when_of", "why_not"]
