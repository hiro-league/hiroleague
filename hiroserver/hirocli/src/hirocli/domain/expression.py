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
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .emoji import one_emoji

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
# Their words live in ``action-words.json`` beside this file: each action's meaning, and how it sounds in a voice.
ACTION_WORDS_FILE = Path(__file__).with_name("action-words.json")


def _actions() -> dict[str, dict[str, str]]:
    """Each action's words, from :data:`ACTION_WORDS_FILE`, in its order (blocking, at import)."""
    return dict(json.loads(ACTION_WORDS_FILE.read_text(encoding="utf-8"))["actions"])


_ACTIONS = _actions()
ACTIONS: dict[str, str] = {name: words["meaning"] for name, words in _ACTIONS.items()}
# How each action sounds, told to the voice when it plays during the words (services/voice/style.py); "" for none
ACTION_VOICES: dict[str, str] = {name: words["voice"] for name, words in _ACTIONS.items()}
# When the action plays: before the words (at what the person said), during them, or after them (at Hiro's own)
WHEN_BEFORE, ACTION_DURING = "before", "during"
ACTION_WHEN: tuple[str, ...] = (WHEN_BEFORE, ACTION_DURING, "after")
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
REPLY_WHEN = (ACTION_DURING, "after")
REPLY_WHEN_WORDS = 'When the action plays, if there is one: "during" your words, or "after" them'
STRENGTH_WORDS = "How strongly you feel it, from 0 (barely) to 1 (fully)"


class ReplyForm(BaseModel):
    """A reply's final answer: the reply, the emoji Hiro puts on the person's message and the earlier message he quotes;
    and the feeling beside them (:data:`FEELING_FIELDS`), asked for only while the mind names it. The descriptions are
    the prompt's ("Output format", ``{name}`` filled in)."""

    reply: str = Field(description="Your reply to {name}, exactly as {name} reads it; empty when the emoji says it all")
    emoji: str = Field(default="", description="The emoji you put on {name}'s message; empty when you put none")
    quote: str = Field(default="", description=(
        "The earlier message your reply goes back to, so {name} sees which one you mean: a few words of it, exactly as "
        "they stand in the conversation; empty when there is none"))
    feeling: str = Field(default="", description=REPLY_FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=REPLY_WHEN[0], description=REPLY_WHEN_WORDS)


# The fields of :class:`ReplyForm` that give its feeling: left out while the mind doesn't name one
FEELING_FIELDS = ("feeling", "strength", "strip", "action", "action_when")


class WordedForm(BaseModel):
    """The character's wording of a reminder or a check-in when its feelings are on: the message, and the feeling
    beside it. The call carries the form (structured output), so the prompt doesn't list it."""

    message: str = Field(description="The message, exactly as it is sent")
    feeling: str = Field(default="", description=FEELING_WORDS)
    strength: float = Field(default=1.0, description=STRENGTH_WORDS)
    strip: str = Field(default="", description=STRIP_WORDS)
    action: str = Field(default="", description=ACTION_WORDS)
    action_when: str = Field(default=WHEN_BEFORE, description=ACTION_WHEN_WORDS)


@dataclass(frozen=True)
class Answer:
    """A reply's final answer, read: the words the person gets ("" for none), the emoji Hiro puts on their message, the
    few words of an earlier message he quotes, and the expression beside them. ``in_form`` is False for one that wasn't
    in the form (its words are then the whole text), and ``mended`` True for a form that was broken."""

    words: str = ""
    emoji: str = ""
    quote: str = ""
    expression: dict[str, Any] | None = None
    in_form: bool = True
    mended: bool = False

    @property
    def says_nothing(self) -> bool:
        return not self.words and not self.emoji


_FORM_FIELDS = frozenset(ReplyForm.model_fields)
_FIELD_NAMES = "|".join(ReplyForm.model_fields)
_QUOTE_MARK = "[\"'\u201c\u201d\u2018\u2019]"
# Where the reply starts in a form that can't be read as JSON, and where it ends: at the next field, or the form's end
_BROKEN_START = re.compile(rf"(?:\{{[^{{}}]*?|\A\s*){_QUOTE_MARK}?\breply{_QUOTE_MARK}?\s*:\s*{_QUOTE_MARK}")
_BROKEN_END = re.compile(rf"{_QUOTE_MARK}\s*(?:,\s*{_QUOTE_MARK}?(?:{_FIELD_NAMES}){_QUOTE_MARK}?\s*:|"
                         rf",\s*{_QUOTE_MARK}?[a-z_]*{_QUOTE_MARK}?\s*\Z|\}}\s*`*\s*(?:\{{|\Z))")
_CUT_END = re.compile(rf"(?:\\|{_QUOTE_MARK}?\s*,?\s*\}}?\s*`*)\s*\Z")
_ESCAPED = re.compile(r'(?:\\u[0-9a-fA-F]{4})+|\\["\\/bfnrt]')


def _is_form(found: dict[str, Any]) -> bool:
    return "reply" in found or ("emoji" in found and _FORM_FIELDS.issuperset(found))


def _forms_in(text: str) -> list[dict[str, Any]]:
    """Every form of :class:`ReplyForm` a final answer holds, in order: a model may put a code fence or words of its own
    around it, or write it twice. Pure."""
    reader = json.JSONDecoder(strict=False)  # a real line break inside the words is read as one
    forms: list[dict[str, Any]] = []
    at = text.find("{")
    while at >= 0:
        try:
            found, end = reader.raw_decode(text, at)
        except ValueError:  # words that hold a brace, or a form that is broken
            end = at + 1
        else:
            if isinstance(found, dict) and _is_form(found):
                forms.append(found)
        at = text.find("{", end)
    return forms


def _unescaped(found: re.Match[str]) -> str:
    return str(json.loads(f'"{found.group(0)}"'))


def _broken_field(text: str, name: str) -> str:
    found = re.search(rf"{_QUOTE_MARK}{name}{_QUOTE_MARK}\s*:\s*{_QUOTE_MARK}([^\"\n]*?){_QUOTE_MARK}\s*(?:,|\}}|\Z)", text)
    return found.group(1) if found else ""


def _broken_form(text: str) -> dict[str, Any] | None:
    """The form in an answer that isn't JSON because of a mark inside its words, or because it was cut off before its
    end; None when there is no form in it. Its feeling is left out. Pure."""
    start = _BROKEN_START.search(text)
    if start is None:
        return None
    rest = text[start.end():]
    end = _BROKEN_END.search(rest)
    words = rest[:end.start()] if end else _CUT_END.sub("", rest)
    after = rest[end.start():] if end else ""
    return {"reply": _ESCAPED.sub(_unescaped, words), "emoji": _broken_field(after, "emoji"),
            "quote": _broken_field(after, "quote")}


def _text_of(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_answer(text: str) -> Answer:
    """A reply's final answer, asked for in :class:`ReplyForm`. An answer that isn't the form is plain words; one that
    is, or was meant to be, never reaches the person as a form. Pure."""
    forms = _forms_in(text)
    mended = not forms
    if mended:
        broken = _broken_form(text)
        if broken is None:
            return Answer(words=text.strip(), in_form=False)
        forms = [broken]
    read = [_answer_of(form, mended) for form in forms]
    return next((answer for answer in read if not answer.says_nothing), read[0])


def _answer_of(form: dict[str, Any], mended: bool) -> Answer:
    # A reply's action plays during its words or after them; any other "when" is during them (phase 10)
    when = str(form.get("action_when") or "").strip().lower()
    return Answer(
        words=_text_of(form.get("reply")), emoji=one_emoji(form.get("emoji")), quote=_text_of(form.get("quote")),
        expression=expression_of(form.get("feeling"), form.get("strength"), strip=form.get("strip"),
                                 action=form.get("action"), action_when=when if when in REPLY_WHEN else REPLY_WHEN[0]),
        mended=mended)


def says_nothing(text: str) -> bool:
    """Whether a final answer holds nothing for the person: nothing at all, or the form of :class:`ReplyForm` with no
    words and no emoji. Pure."""
    return read_answer(text).says_nothing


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


__all__ = ["ACTIONS", "ACTION_DURING", "ACTION_PART", "ACTION_VOICES", "ACTION_WHEN", "ACTION_WHEN_WORDS", "ACTION_WORDS",
           "ACTION_WORDS_FILE", "AFTER_WORDS", "BY_MIND", "BY_MODEL",
           "Answer", "EXPRESSION_KEY", "FEELINGS", "FEELINGS_FILE", "FEELING_FIELDS", "FEELING_PART", "FEELING_WORDS", "NEUTRAL", "NOT_SHOWN_KEY",
           "REACTION_KEY", "REACTION_PARTS", "REPLY_FEELING_WORDS", "REPLY_PARTS", "REPLY_WHEN", "REPLY_WHEN_WORDS",
           "ReplyForm", "SIGN_PART", "STRENGTH_WORDS", "STRIP_SIGNS", "STRIP_WORDS", "WHEN_BEFORE",
           "WHY_ACTION_HAS_ONE", "WHY_CHARACTER_OFF", "WHY_FAILED", "WHY_LATE", "WHY_LATELY", "WHY_LIMIT",
           "WHY_MIND_NONE", "WHY_NONE", "WHY_NO_FEELING", "WHY_NO_PROFILE", "WHY_NO_WORDS", "WHY_OFF", "WHY_PLAIN",
           "WHY_REFUSED", "WHY_TIME", "WHY_UNSURE", "WordedForm", "expression_in", "expression_of", "not_shown",
           "read_answer", "says_nothing", "switched", "when_of", "why_not"]
