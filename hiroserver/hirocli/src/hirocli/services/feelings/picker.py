"""The feeling picker (Hiro Row 1 - Body, phase 5): a decision model picks Hiro's feeling from words Hiro wrote.

The second way to pick a feeling (``prefs.feelings.way == "model"``): the mind writes plain words, and the one way to
speak (``runtime/speak.py``) asks here for the feeling before it keeps and sends them. The picker reads the same list
the mind names from (``domain/expression.FEELINGS``, each feeling with its one-line meaning), never a list of its own.
So it does for the strip's sign (``STRIP_SIGNS``) and the action on the face (``ACTIONS``), which either way may name.

One decision request a message, through the decision profile ``prefs.feelings.profile`` (``services/ai_ask/
decisions.py``, checked and counted by the AI gate): which feeling fits Hiro's words, and how strongly; whether a sign
goes with them; whether an action does, and whether it plays during or after them. A question whose answer couldn't
show is left out: its switch is off, or one of its kind went lately (``runtime/speak.py``). A reply is
read with the person's message it answers; a message Hiro starts (a reminder, a check-in, a conversation it opens)
alone, since the last thing a person wrote isn't what it answers (the trial: a cheerful reminder read against an older
complaint came out "annoyed").

The message never waits past ``feelings.time_limit_s`` for it, and never fails for it: no profile, the profile at its
limit, a late or failed answer, or a feeling less likely than ``feelings.min_probability`` leave the message with no
feeling (the face stays at rest), with one line that says why. A sign or an action less likely than
``feelings.min_probability_extras`` is left out too: a floor of its own, since a feeling's share is spread over 35 near
names and theirs over 8. An action may go without a feeling, a sign only with one. Each part that doesn't show comes
back with its reason (:class:`Picked`), which its message keeps (``domain/expression.NOT_SHOWN_KEY``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story

from ...domain.expression import (
    ACTION_PART,
    ACTIONS,
    BY_MODEL,
    FEELING_PART,
    FEELINGS,
    REPLY_WHEN,
    SIGN_PART,
    STRIP_SIGNS,
    WHY_FAILED,
    WHY_LIMIT,
    WHY_NO_FEELING,
    WHY_NO_PROFILE,
    WHY_NONE,
    WHY_REFUSED,
    WHY_TIME,
    WHY_UNSURE,
    expression_of,
    when_of,
    why_not,
)
from ..ai_ask.decisions import (
    DEVELOPER,
    HIRO,
    PERSON,
    Ask,
    Choice,
    Decided,
    DecisionError,
    DecisionTimedOut,
    Score,
    decide,
)
from ..ai_ask.gate import GateLimitReached, profile_payer
from .context import FeelingContext

log = Logger.get("FEELINGS")


@dataclass(frozen=True)
class Picked:
    """What a decision gave for one message: what shows (None for nothing), and the reason of each part that was asked
    for and doesn't (``domain/expression.why_not``, by part)."""

    shown: dict[str, Any] | None = None
    reasons: dict[str, dict[str, Any]] = field(default_factory=dict)


USE = "feelings"  # the AI usage page's use: "Picking a feeling"

# The request's words (shown whole to Michel before first use; the trial's, with the person's message only for a reply)
OBJECTIVE = (
    "Hiro is a household assistant with an animated face. While Hiro says a message, its face shows how Hiro feels "
    "about what it says. You are given Hiro's message{context}, and you decide the face for that message."
)
CONTEXT_REPLY = ", with the person's message it answers"
FEELING_QUESTION = (
    "Which feeling fits Hiro's message as a whole? Judge what the words say and how they say it."
)
# A reply's own feeling (phase 10): its face already reacted to the person's message while it thought
REPLY_FEELING_QUESTION = (
    "Which feeling does Hiro show as it says this message? Judge how Hiro feels in its own words as it answers, "
    "which can differ from how the person's message first struck it."
)
STRENGTH_QUESTION = "How strongly does Hiro's message carry that feeling?"
LEVELS: tuple[tuple[str, str], ...] = (
    ("barely", "a faint touch of it"),
    ("a little", "present, but light"),
    ("clearly", "plain to see"),
    ("strongly", "it colours the whole message"),
    ("fully", "the message is all about it"),
)
# The sign, the action and when it plays (phase 11), beside the feeling: the meanings are the mind's own. Shown whole
# to Michel before first use; the action's question is the reaction's (below), asked of Hiro's message
NO_SIGN = "none"
NO_SIGN_MEANING = "no sign: the usual case"
NO_ACTION = "none"
NO_ACTION_MEANING = "no action: the usual case"
STRIP_QUESTION = (
    "Does Hiro's message call for a sign on the strip above Hiro's face? Choose none unless one fits the message "
    "strongly."
)
ACTION_QUESTION = (
    "Does Hiro's message call for an action on Hiro's face while it says the message? Choose none unless the moment "
    "truly calls for one."
)
# The model's to judge, as it is the mind's: code can't tell (Michel, Dec 17, 2026), but for the actions that always
# come after the words (``expression.AFTER_WORDS``)
WHEN_QUESTION = "If an action goes with Hiro's message, when does it play?"
WHEN_MEANINGS: dict[str, str] = dict(zip(
    REPLY_WHEN, ("while Hiro says the words", "once Hiro has said them"), strict=True))


# The reaction's request (Hiro Row 1 - Body, phase 10): how Hiro feels on reading the person's message, before it
# answers. Shown whole to Michel before first use
# (Michel, Dec 18, 2026: with who Hiro and the person are, and the conversation so far; ``context.py``)
REACTION_OBJECTIVE = (
    "Hiro is a household assistant with an animated face.{about}\n"
    "{person} has just sent {hiro} a message, and {hiro} hasn't answered yet. While {hiro} reads it and thinks of its "
    "answer, its face reacts to what {person} said. You are given the conversation so far and {person}'s new message, "
    "and you decide {hiro}'s first reaction to the new message."
)
REACTION_FEELING_QUESTION = (
    "Which feeling shows on {hiro}'s face as it reads {person}'s new message? Judge what {person} says and how it "
    "lands on {hiro}: news, a joke, a worry, a request, a kind word."
)
REACTION_STRENGTH_QUESTION = "How strongly does {person}'s new message move {hiro}?"
REACTION_ACTION_QUESTION = (
    "Does {person}'s new message call for an action on {hiro}'s face while it thinks? Choose none unless the moment "
    "truly calls for one."
)


def _history(context: FeelingContext) -> list[tuple[str, str]]:
    """The conversation before the words being judged, as the request's turns. Pure."""
    return [(PERSON if mine else HIRO, words) for mine, words in context.turns]


def reaction_ask_for(words: str, context: FeelingContext | None = None, *, feeling: bool = True,
                     action: bool = True) -> Ask:
    """The decision request for Hiro's reaction to the person's new ``words``, read with who Hiro and the person are
    and the conversation so far (``context``): the feeling and its strength (``feeling``), and an action
    (``action``), each only when its switch is on. Pure."""
    context = context or FeelingContext()
    about = context.about()
    names = {"hiro": context.hiro or "Hiro", "person": context.person or "The person"}
    questions: list[Choice | Score] = []
    if feeling:
        questions += [Choice("feeling", REACTION_FEELING_QUESTION.format(**names), FEELINGS),
                      Score("strength", REACTION_STRENGTH_QUESTION.format(**names), LEVELS)]
    if action:
        questions.append(Choice("action", REACTION_ACTION_QUESTION.format(**names),
                                {NO_ACTION: NO_ACTION_MEANING, **ACTIONS}))
    return Ask(
        turns=((DEVELOPER, REACTION_OBJECTIVE.format(about=f"\n{about}" if about else "", **names)),
               *_history(context), (PERSON, words)),
        questions=tuple(questions),
        speakers={PERSON: names["person"], HIRO: names["hiro"]},
    )


def reaction_from(answers: Any, floor: float, extras_floor: float) -> Picked:
    """The reaction a decision's answers give (its feeling and strength, and its action as ``{"name"}``: it plays
    while Hiro thinks), a feeling kept from ``floor`` up and an action from ``extras_floor``. Pure."""
    reaction: dict[str, Any] = {}
    reasons: dict[str, dict[str, Any]] = {}
    if FEELING_PART in answers:
        felt, reason = _felt(answers, floor)
        reaction.update(felt)
        if reason:
            reasons[FEELING_PART] = reason
    if ACTION_PART in answers:
        act, reason = _chosen(answers, ACTION_PART, ACTIONS, extras_floor)
        if act:
            reaction.update(action={"name": act}, by=BY_MODEL)
        else:
            reasons[ACTION_PART] = reason
    return Picked(reaction or None, reasons)


async def pick_reaction(workspace_path: Path, prefs: Any, words: str, context: FeelingContext | None = None, *,
                        feeling: bool = True, action: bool = True) -> Picked:
    """Hiro's reaction to the person's ``words``, picked by the decision model with the feeling's profile and
    limits (module notes). Never raises."""
    decided, why = await _decided(workspace_path, prefs, reaction_ask_for(words, context, feeling=feeling,
                                                                          action=action), "Reaction", "feelings.react")
    if decided is None:
        return Picked(None, why)
    settings = prefs.feelings
    picked = reaction_from(decided.answers, float(settings.min_probability), float(settings.min_probability_extras))
    model = prefs.decision.profiles[settings.profile].model
    if picked.shown is None:
        log.info(f"Reaction: none shown — {_why_said(picked)}", model=model, elapsed_ms=decided.elapsed_ms)
        return picked
    log.info(f"😮 Reaction picked — {_said(picked)}", model=model, elapsed_ms=decided.elapsed_ms,
             tokens_in=decided.tokens_in)
    return picked


async def _decided(workspace_path: Path, prefs: Any, ask: Ask, what: str, step_name: str
                   ) -> tuple[Decided | None, dict[str, dict[str, Any]]]:
    """The decision for ``ask`` through the feelings' profile, within their time limit; or None and why, the same
    reason for every part it asked for. Logged once, here or in ``decide()``. Never raises."""
    settings = prefs.feelings
    parts = [q.name for q in ask.questions if q.name in (FEELING_PART, SIGN_PART, ACTION_PART)]

    def none(why: str, **details: Any) -> tuple[None, dict[str, dict[str, Any]]]:
        return None, {part: why_not(why, **details) for part in parts}

    profile_id = settings.profile
    profile = prefs.decision.profiles.get(profile_id) if profile_id else None
    if profile is None:
        log.warning(f"⚠️ {what}: not picked — no decision profile is set for feelings")
        return none(WHY_NO_PROFILE)
    payer = profile_payer(prefs, "decision", profile_id, USE)
    limit = float(settings.time_limit_s)
    step = story.step(step_name, area="FEELINGS", line=False, model=profile.model) if story.current() \
        else nullcontext()
    with step:
        try:
            return await asyncio.wait_for(decide(workspace_path, profile.model, payer, ask, timeout_s=limit),
                                          timeout=limit), {}
        except TimeoutError:
            log.warning(f"⏱️ {what}: not picked — no answer within {limit:g} s; the message goes without one",
                        model=profile.model, limit_s=limit)
            return none(WHY_TIME, limit_s=limit)
        except GateLimitReached as exc:
            log.warning(f"⚠️ {what}: not picked — {exc}", model=profile.model)
            return none(WHY_LIMIT)
        except DecisionTimedOut:
            return none(WHY_TIME, limit_s=limit)  # decide() logged it, once
        except DecisionError:
            return none(WHY_FAILED)  # decide() logged why, once


def ask_for(words: str, answers: str = "", *, person: str = "", hiro: str = "Hiro",
            context: FeelingContext | None = None, feeling: bool = True, strip: bool = True,
            action: bool = True) -> Ask:
    """The decision request for Hiro's ``words``, read with the person's message ``answers`` when they reply to one:
    the feeling and its strength (``feeling``), the strip's sign (``strip``), and an action and when it plays
    (``action``), each only when it is asked for.
    ``context`` adds who Hiro and the person are, and, for a reply, the conversation before the message it answers
    (phase 10). A message Hiro starts is still read without the conversation: the trial read a cheerful reminder
    against an older complaint as annoyed. Pure."""
    about = context.about() if context else ""
    turns: list[tuple[str, str]] = [(DEVELOPER, OBJECTIVE.format(context=CONTEXT_REPLY if answers else "")
                                     + (f"\n{about}" if about else ""))]
    if answers:
        if context:
            turns += _history(context)
        turns.append((PERSON, answers))
    turns.append((HIRO, words))
    questions: list[Choice | Score] = []
    if feeling:
        questions += [Choice("feeling", REPLY_FEELING_QUESTION if answers else FEELING_QUESTION, FEELINGS),
                      Score("strength", STRENGTH_QUESTION, LEVELS)]
    if strip:
        questions.append(Choice("strip", STRIP_QUESTION, {NO_SIGN: NO_SIGN_MEANING, **STRIP_SIGNS}))
    if action:
        questions += [Choice("action", ACTION_QUESTION, {NO_ACTION: NO_ACTION_MEANING, **ACTIONS}),
                      Choice("action_when", WHEN_QUESTION, WHEN_MEANINGS)]
    return Ask(
        turns=tuple(turns),
        questions=tuple(questions),
        speakers={PERSON: person or "The person", HIRO: hiro or "Hiro"},
    )


def _chosen(answers: Any, name: str, among: Collection[str], floor: float) -> tuple[str, dict[str, Any]]:
    """The option of ``among`` a question's answer names, when it is likely enough; else "" and why: the model chose
    none of them (the usual case), it is too unlikely, or it gave no answer. Pure."""
    answer = answers.get(name)
    if answer is None or answer.refused or not answer.choice:
        return "", why_not(WHY_REFUSED)
    if answer.choice not in among:
        return "", why_not(WHY_NONE)
    chance = float(answer.probabilities.get(answer.choice, 0.0))
    if chance < floor:
        return "", why_not(WHY_UNSURE, name=answer.choice, chance=round(chance, 2))
    return answer.choice, {}


def expression_from(answers: Any, floor: float, extras_floor: float) -> Picked:
    """The expression a decision's answers give for Hiro's message (the feeling, its strength and the strip's sign,
    and the action with when it plays), a feeling kept from ``floor`` up, a sign and an action from ``extras_floor``.
    An action stays without a feeling; a sign goes with one only, as the owner's switch has it. Pure."""
    expression: dict[str, Any] = {}
    reasons: dict[str, dict[str, Any]] = {}
    if FEELING_PART in answers:
        felt, reason = _felt(answers, floor)
        expression.update(felt)
        if reason:
            reasons[FEELING_PART] = reason
    if SIGN_PART in answers:
        sign, reason = _chosen(answers, SIGN_PART, STRIP_SIGNS, extras_floor)
        if sign and expression:
            expression[SIGN_PART] = sign
        else:
            reasons[SIGN_PART] = reason or why_not(WHY_NO_FEELING)
    if ACTION_PART in answers:
        act, reason = _chosen(answers, ACTION_PART, ACTIONS, extras_floor)
        if act:
            # No usable "when" is during the words, as for an answer of the mind's
            when = _chosen(answers, "action_when", REPLY_WHEN, extras_floor)[0] or REPLY_WHEN[0]
            expression.update(action={"name": act, "when": when_of(act, when)}, by=BY_MODEL)
        else:
            reasons[ACTION_PART] = reason
    return Picked(expression or None, reasons)


def _felt(answers: Any, floor: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """The feeling and strength a decision's answers give, or an empty one and why. Pure."""
    name, reason = _chosen(answers, FEELING_PART, FEELINGS, floor)
    if not name:
        # "None" is no answer to this question (neutral is one of the feelings): a name outside the list is unusable
        return {}, why_not(WHY_REFUSED) if reason["why"] == WHY_NONE else reason
    strength = answers.get("strength")
    level = None
    if strength is not None and not strength.refused and strength.score is not None:
        level = strength.score / (len(LEVELS) - 1)
    expression = expression_of(name, level, by=BY_MODEL) or {}
    expression["probability"] = round(float(answers[FEELING_PART].probabilities.get(name, 0.0)), 2)
    return expression, {}


async def pick_feeling(workspace_path: Path, prefs: Any, words: str, *, answers: str = "", person: str = "",
                       hiro: str = "Hiro", context: FeelingContext | None = None, feeling: bool = True,
                       strip: bool = True, action: bool = True) -> Picked:
    """What Hiro expresses with ``words``, picked by the decision model (module notes): its feeling, a sign and an
    action, each only when asked for. Never raises."""
    ask = ask_for(words, answers, person=person, hiro=hiro, context=context, feeling=feeling, strip=strip,
                  action=action)
    asked = ", ".join(q.name for q in ask.questions)
    decided, why = await _decided(workspace_path, prefs, ask, "Feeling", "feelings.pick")
    if decided is None:
        return Picked(None, why)
    settings = prefs.feelings
    picked = expression_from(decided.answers, float(settings.min_probability), float(settings.min_probability_extras))
    model = prefs.decision.profiles[settings.profile].model
    if picked.shown is None:
        log.info(f"Feeling: none shown — {_why_said(picked)}", model=model, elapsed_ms=decided.elapsed_ms, asked=asked)
        return picked
    log.info(f"🙂 Feeling picked — {_said(picked)}", model=model, elapsed_ms=decided.elapsed_ms,
             tokens_in=decided.tokens_in, asked=asked)
    return picked


def _why_said(picked: Picked) -> str:
    """Why nothing shows, in words, for the log's line. Pure."""
    said = [f"{part}: {reason['name']} was only {reason['chance']:.0%} likely" if reason["why"] == WHY_UNSURE
            else f"{part}: {'the model named none' if reason['why'] == WHY_NONE else reason['why'].replace('_', ' ')}"
            for part, reason in picked.reasons.items()]
    return "; ".join(said) or "nothing was asked"


def _said(picked: Picked) -> str:
    """What was picked, in words, for the log's line; with no feeling, why. Pure."""
    shown = picked.shown or {}
    unsure = picked.reasons.get(FEELING_PART) or {}
    parts = [f"{shown['feeling']} ({shown['probability']:.0%}), strength {shown['strength']:g}"
             if shown.get("feeling") else
             f"no feeling ({unsure['name']} was only {unsure['chance']:.0%} likely)" if unsure.get("name") else
             "no feeling"]
    if shown.get("strip"):
        parts.append(f"sign {shown['strip']!r}")
    if shown.get("action"):
        when = shown["action"].get("when")
        parts.append(f"{shown['action']['name']} {when} the words" if when else
                     f"{shown['action']['name']} before the reply")
    return ", ".join(parts)


__all__ = ["LEVELS", "NO_ACTION", "NO_SIGN", "USE", "Picked", "ask_for", "expression_from", "pick_feeling", "pick_reaction",
           "reaction_ask_for", "reaction_from"]
