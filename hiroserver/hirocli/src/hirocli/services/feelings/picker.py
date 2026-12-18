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
feeling (the face stays at rest), with one line that says why. A sign or an action less likely than that is left out
too; an action may go without a feeling, a sign only with one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story

from ...domain.expression import ACTIONS, BY_MODEL, FEELINGS, REPLY_WHEN, STRIP_SIGNS, expression_of, when_of
from ..ai_ask.decisions import DEVELOPER, HIRO, PERSON, Ask, Choice, DecisionError, Score, decide
from ..ai_ask.gate import GateLimitReached, profile_payer
from .context import FeelingContext

log = Logger.get("FEELINGS")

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


def reaction_from(answers: Any, min_probability: float) -> tuple[dict[str, Any] | None, str]:
    """The reaction a decision's answers give (its feeling and strength, and its action as ``{"name"}``: it plays
    while Hiro thinks), and the reason when they give none. Pure."""
    reaction: dict[str, Any] = {}
    why = ""
    if "feeling" in answers:
        felt, why = _felt(answers, min_probability)
        if felt is not None:
            reaction.update(felt)
    act = _chosen(answers, "action", ACTIONS, min_probability)
    if act:
        reaction["action"] = {"name": act}
        reaction["by"] = BY_MODEL
    if not reaction:
        return None, why or "the model named neither a feeling nor an action"
    return reaction, ""


async def pick_reaction(workspace_path: Path, prefs: Any, words: str, context: FeelingContext | None = None, *,
                        feeling: bool = True, action: bool = True) -> dict[str, Any] | None:
    """Hiro's reaction to the person's ``words``, picked by the decision model with the feeling's profile and
    limits (module notes); None when there is none to show. Never raises."""
    settings = prefs.feelings
    profile_id = settings.profile
    profile = prefs.decision.profiles.get(profile_id) if profile_id else None
    if profile is None:
        log.warning("⚠️ Reaction: not picked — no decision profile is set for feelings")
        return None
    payer = profile_payer(prefs, "decision", profile_id, USE)
    limit = float(settings.time_limit_s)
    ask = reaction_ask_for(words, context, feeling=feeling, action=action)
    step = story.step("feelings.react", area="FEELINGS", line=False, model=profile.model) if story.current() \
        else nullcontext()
    with step:
        try:
            decided = await asyncio.wait_for(decide(workspace_path, profile.model, payer, ask, timeout_s=limit),
                                             timeout=limit)
        except TimeoutError:
            log.warning(f"⏱️ Reaction: not picked — no answer within {limit:g} s", model=profile.model, limit_s=limit)
            return None
        except GateLimitReached as exc:
            log.warning(f"⚠️ Reaction: not picked — {exc}", model=profile.model)
            return None
        except DecisionError:
            return None  # decide() logged why, once
        reaction, why = reaction_from(decided.answers, float(settings.min_probability))
    if reaction is None:
        log.info(f"Reaction: none shown — {why}", model=profile.model, elapsed_ms=decided.elapsed_ms)
        return None
    log.info(f"😮 Reaction picked — {reaction.get('feeling', 'no feeling')}"
             f"{' with ' + reaction['action']['name'] if reaction.get('action') else ''}",
             model=profile.model, elapsed_ms=decided.elapsed_ms, tokens_in=decided.tokens_in)
    return reaction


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


def _chosen(answers: Any, name: str, among: Collection[str], min_probability: float) -> str:
    """The option of ``among`` a question's answer names, when it is likely enough; "" for none of them (the usual
    case), a refusal, or a question that wasn't asked. Pure."""
    answer = answers.get(name)
    if answer is None or answer.refused or answer.choice not in among:
        return ""
    return answer.choice if float(answer.probabilities.get(answer.choice, 0.0)) >= min_probability else ""


def expression_from(answers: Any, min_probability: float) -> tuple[dict[str, Any] | None, str]:
    """The expression a decision's answers give for Hiro's message (the feeling, its strength and the strip's sign,
    and the action with when it plays), and the reason when they give none. An action stays without a feeling; a sign
    goes with one only, as the owner's switch has it. Pure."""
    expression: dict[str, Any] = {}
    why = ""
    if "feeling" in answers:
        felt, why = _felt(answers, min_probability)
        if felt is not None:
            expression.update(felt)
            sign = _chosen(answers, "strip", STRIP_SIGNS, min_probability)
            if sign:
                expression["strip"] = sign
    act = _chosen(answers, "action", ACTIONS, min_probability)
    if act:
        # No usable "when" is during the words, as for an answer of the mind's
        when = _chosen(answers, "action_when", REPLY_WHEN, min_probability) or REPLY_WHEN[0]
        expression["action"] = {"name": act, "when": when_of(act, when)}
        expression["by"] = BY_MODEL
    if not expression:
        return None, why or "the model named no action"
    return expression, ""


def _felt(answers: Any, min_probability: float) -> tuple[dict[str, Any] | None, str]:
    """The feeling and strength a decision's answers give, and the reason when they give none. Pure."""
    feeling = answers.get("feeling")
    if feeling is None or feeling.refused or not feeling.choice:
        return None, "the model gave no feeling"
    probability = float(feeling.probabilities.get(feeling.choice, 0.0))
    if probability < min_probability:
        return None, f"{feeling.choice} was only {probability:.0%} likely (under {min_probability:.0%})"
    strength = answers.get("strength")
    level = None
    if strength is not None and not strength.refused and strength.score is not None:
        level = strength.score / (len(LEVELS) - 1)
    expression = expression_of(feeling.choice, level, by=BY_MODEL)
    if expression is None:
        return None, f"{feeling.choice!r} isn't one of the feelings"
    expression["probability"] = round(probability, 2)
    return expression, ""


async def pick_feeling(workspace_path: Path, prefs: Any, words: str, *, answers: str = "", person: str = "",
                       hiro: str = "Hiro", context: FeelingContext | None = None, feeling: bool = True,
                       strip: bool = True, action: bool = True) -> dict[str, Any] | None:
    """What Hiro expresses with ``words``, picked by the decision model (module notes): its feeling, a sign and an
    action, each only when asked for; None when there is none to show."""
    settings = prefs.feelings
    profile_id = settings.profile
    profile = prefs.decision.profiles.get(profile_id) if profile_id else None
    if profile is None:
        log.warning("⚠️ Feeling: not picked — a decision model picks feelings, but no decision profile is set")
        return None
    payer = profile_payer(prefs, "decision", profile_id, USE)
    limit = float(settings.time_limit_s)
    ask = ask_for(words, answers, person=person, hiro=hiro, context=context, feeling=feeling, strip=strip,
                  action=action)
    asked = ", ".join(q.name for q in ask.questions)
    step = story.step("feelings.pick", area="FEELINGS", line=False, model=profile.model) if story.current() \
        else nullcontext()
    with step:
        try:
            decided = await asyncio.wait_for(decide(workspace_path, profile.model, payer, ask, timeout_s=limit),
                                             timeout=limit)
        except TimeoutError:
            log.warning(f"⏱️ Feeling: not picked — no answer within {limit:g} s; the message goes without one",
                        model=profile.model, limit_s=limit)
            return None
        except GateLimitReached as exc:
            log.warning(f"⚠️ Feeling: not picked — {exc}", model=profile.model)
            return None
        except DecisionError:
            return None  # decide() logged why, once
        expression, why = expression_from(decided.answers, float(settings.min_probability))
    if expression is None:
        log.info(f"Feeling: none shown — {why}", model=profile.model, elapsed_ms=decided.elapsed_ms, asked=asked)
        return None
    log.info(f"🙂 Feeling picked — {_said(expression)}", model=profile.model, elapsed_ms=decided.elapsed_ms,
             tokens_in=decided.tokens_in, asked=asked)
    return expression


def _said(expression: dict[str, Any]) -> str:
    """What was picked, in words, for the log's line. Pure."""
    parts = [f"{expression['feeling']} ({expression['probability']:.0%}), strength {expression['strength']:g}"
             if expression.get("feeling") else "no feeling"]
    if expression.get("strip"):
        parts.append(f"sign {expression['strip']!r}")
    if expression.get("action"):
        parts.append(f"{expression['action']['name']} {expression['action']['when']} the words")
    return ", ".join(parts)


__all__ = ["LEVELS", "NO_ACTION", "NO_SIGN", "USE", "ask_for", "expression_from", "pick_feeling", "pick_reaction",
           "reaction_ask_for", "reaction_from"]
