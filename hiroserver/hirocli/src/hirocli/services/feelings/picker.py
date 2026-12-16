"""The feeling picker (Hiro Row 1 - Body, phase 5): a decision model picks Hiro's feeling from words Hiro wrote.

The second way to pick a feeling (``prefs.feelings.way == "model"``): the mind writes plain words, and the one way to
speak (``runtime/speak.py``) asks here for the feeling before it keeps and sends them. The picker reads the same list
the mind names from (``domain/expression.FEELINGS``, each feeling with its one-line meaning), never a list of its own.

One decision request a message, through the decision profile ``prefs.feelings.profile`` (``services/ai_ask/
decisions.py``, checked and counted by the AI gate): which feeling fits Hiro's words, and how strongly. A reply is
read with the person's message it answers; a message Hiro starts (a reminder, a check-in, a conversation it opens)
alone, since the last thing a person wrote isn't what it answers (the trial: a cheerful reminder read against an older
complaint came out "annoyed").

The message never waits past ``feelings.time_limit_s`` for it, and never fails for it: no profile, the profile at its
limit, a late or failed answer, or a feeling less likely than ``feelings.min_probability`` leave the message with no
feeling (the face stays at rest), with one line that says why.
"""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story

from ...domain.expression import BY_MODEL, FEELINGS, expression_of
from ..ai_ask.decisions import DEVELOPER, HIRO, PERSON, Ask, Choice, DecisionError, Score, decide
from ..ai_ask.gate import GateLimitReached, profile_payer

log = Logger.get("FEELINGS")

USE = "feelings"  # the AI usage page's use: "Picking a feeling"

# The request's words (shown whole to Michel before first use; the trial's, with the person's message only for a reply)
OBJECTIVE = (
    "Hiro is a household assistant with an animated face. While Hiro says a message, its face shows how Hiro feels "
    "about what it says. You are given Hiro's message{context}, and you decide the face for that message."
)
CONTEXT_REPLY = ", with the person's message it answers"
FEELING_QUESTION = (
    "Which feeling fits Hiro's message as a whole? Judge what the words say and how they say it{context}."
)
FEELING_CONTEXT_REPLY = ", with the person's message as context"
STRENGTH_QUESTION = "How strongly does Hiro's message carry that feeling?"
LEVELS: tuple[tuple[str, str], ...] = (
    ("barely", "a faint touch of it"),
    ("a little", "present, but light"),
    ("clearly", "plain to see"),
    ("strongly", "it colours the whole message"),
    ("fully", "the message is all about it"),
)


def ask_for(words: str, answers: str = "", *, person: str = "", hiro: str = "Hiro") -> Ask:
    """The decision request for Hiro's ``words``, read with the person's message ``answers`` when they reply to one.
    Pure."""
    context = CONTEXT_REPLY if answers else ""
    turns: list[tuple[str, str]] = [(DEVELOPER, OBJECTIVE.format(context=context))]
    if answers:
        turns.append((PERSON, answers))
    turns.append((HIRO, words))
    return Ask(
        turns=tuple(turns),
        questions=(
            Choice("feeling", FEELING_QUESTION.format(context=FEELING_CONTEXT_REPLY if answers else ""), FEELINGS),
            Score("strength", STRENGTH_QUESTION, LEVELS),
        ),
        speakers={PERSON: person or "The person", HIRO: hiro or "Hiro"},
    )


def expression_from(answers: Any, min_probability: float) -> tuple[dict[str, Any] | None, str]:
    """The expression a decision's answers give, and the reason when they give none. Pure."""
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
                       hiro: str = "Hiro") -> dict[str, Any] | None:
    """Hiro's feeling for ``words``, picked by the decision model (module notes); None when there is none to show."""
    settings = prefs.feelings
    profile_id = settings.profile
    profile = prefs.decision.profiles.get(profile_id) if profile_id else None
    if profile is None:
        log.warning("⚠️ Feeling: not picked — a decision model picks feelings, but no decision profile is set")
        return None
    payer = profile_payer(prefs, "decision", profile_id, USE)
    limit = float(settings.time_limit_s)
    ask = ask_for(words, answers, person=person, hiro=hiro)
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
        log.info(f"Feeling: none shown — {why}", model=profile.model, elapsed_ms=decided.elapsed_ms)
        return None
    log.info(f"🙂 Feeling picked — {expression['feeling']} ({expression['probability']:.0%}), strength "
             f"{expression['strength']:g}", model=profile.model, elapsed_ms=decided.elapsed_ms,
             tokens_in=decided.tokens_in)
    return expression


__all__ = ["LEVELS", "USE", "ask_for", "expression_from", "pick_feeling"]
