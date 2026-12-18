"""The feeling picker (Hiro Row 1 - Body, phase 5): a decision model picks Hiro's feeling from words Hiro wrote.

It asks with the mind's own list of feelings; a reply is read with the person's message, a message Hiro starts alone;
a feeling less likely than the owner's floor is left out; a late, failed or refused pick leaves the message with no
feeling and says why in one line.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.expression import ACTIONS, FEELINGS, REPLY_WHEN, STRIP_SIGNS
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.services.ai_ask.decisions import HIRO, PERSON, Answer, Choice, Decided, DecisionError
from hirocli.services.ai_ask.gate import GateLimitReached
from hirocli.services.feelings import picker
from hirocli.services.feelings.picker import ask_for, expression_from, pick_feeling


def _prefs(**feelings: Any) -> WorkspacePreferences:
    return WorkspacePreferences.model_validate({
        "decision": {"profiles": {"picker": {"label": "Feeling picker", "model": "openai:gpt-6-luna"}}},
        "feelings": {"way": "model", "profile": "picker", **feelings},
    })


def _answers(feeling: str = "happy", probability: float = 0.6, score: float | None = 3.0) -> dict[str, Answer]:
    return {"feeling": Answer("feeling", choice=feeling, probabilities={feeling: probability}),
            "strength": Answer("strength", score=score)}


def test_a_reply_is_read_with_the_persons_message_and_the_minds_own_feelings() -> None:
    ask = ask_for("Well done!", "I passed!", person="Joe")
    assert [who for who, _ in ask.turns][1:] == [PERSON, HIRO]
    assert "the person's message it answers" in ask.turns[0][1]
    choice = ask.questions[0]
    assert isinstance(choice, Choice) and dict(choice.options) == FEELINGS  # one list, never a second
    assert ask.speakers[PERSON] == "Joe"


def test_a_message_hiro_starts_is_read_alone() -> None:
    ask = ask_for("Time for your vitamins!")
    assert [who for who, _ in ask.turns][1:] == [HIRO]
    assert "answers" not in ask.turns[0][1] and "context" not in ask.questions[0].instructions


def test_the_feeling_and_its_strength_from_the_answers() -> None:
    expression, why = expression_from(_answers("happy", 0.6, 3.0), 0.2)
    assert expression == {"feeling": "happy", "strength": 0.75, "by": "model", "probability": 0.6} and why == ""


def test_a_feeling_under_the_floor_is_left_out_with_its_reason() -> None:
    expression, why = expression_from(_answers("annoyed", 0.1), 0.2)
    assert expression is None and "annoyed was only 10% likely" in why


def test_a_refused_feeling_or_a_name_not_in_the_list_gives_none() -> None:
    assert expression_from({"feeling": Answer("feeling", refused=True)}, 0.2)[0] is None
    assert expression_from(_answers("giddy", 0.9), 0.2)[0] is None


def test_a_strength_the_model_didnt_give_is_full_strength() -> None:
    expression, _ = expression_from(_answers("sad", 0.5, None), 0.2)
    assert expression is not None and expression["strength"] == 1.0


def _decide(result: Any) -> Any:
    async def decide(workspace_path: Path, model_id: str, payer: Any, ask: Any, *, timeout_s: float) -> Decided:
        if isinstance(result, BaseException):
            raise result
        if result == "slow":
            await asyncio.sleep(5)
        return Decided(_answers(), 900, 370)
    return decide


def test_a_pick_goes_through_the_feelings_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, Any]] = []

    async def decide(workspace_path: Path, model_id: str, payer: Any, ask: Any, *, timeout_s: float) -> Decided:
        seen.append((model_id, payer))
        return Decided(_answers(), 900, 370)

    monkeypatch.setattr(picker, "decide", decide)
    expression = asyncio.run(pick_feeling(tmp_path, _prefs(), "Well done!", answers="I passed!"))
    assert expression is not None and expression["feeling"] == "happy" and expression["by"] == "model"
    model_id, payer = seen[0]
    assert model_id == "openai:gpt-6-luna"
    assert (payer.use, payer.profile_kind, payer.profile_id) == ("feelings", "decision", "picker")


@pytest.mark.parametrize("result, line", [
    ("slow", "no answer within 0.5 s"),
    (GateLimitReached("The AI limit is used — Feeling picker: its $1 for today is used"), "limit is used"),
    (DecisionError("google:gemini-decision-2 gave no answer: 400"), None),
])
def test_a_late_failed_or_limited_pick_gives_no_feeling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                        caplog: pytest.LogCaptureFixture, result: Any,
                                                        line: str | None) -> None:
    monkeypatch.setattr(picker, "decide", _decide(result))
    caplog.set_level(logging.INFO, logger="FEELINGS")
    assert asyncio.run(pick_feeling(tmp_path, _prefs(time_limit_s=0.5), "Well done!")) is None
    if line:
        assert any(line in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_no_decision_profile_gives_no_feeling_and_says_so(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="FEELINGS")
    prefs = WorkspacePreferences.model_validate({"feelings": {"way": "model"}})
    assert asyncio.run(pick_feeling(tmp_path, prefs, "Well done!")) is None
    assert any("no decision profile is set" in r.getMessage() for r in caplog.records)


# The reaction (phase 10): how Hiro feels on reading the person's message, before it answers


def test_the_reaction_reads_who_is_who_and_the_conversation_before_the_new_message() -> None:
    from hirocli.services.feelings.context import FeelingContext

    context = FeelingContext(hiro="Hiro", description="the family's assistant", personality="Warm and playful.",
                             person="Joe", roles=("Kid",), turns=((False, "Did you finish your homework?"),))
    ask = picker.reaction_ask_for("yes!", context)
    assert [who for who, _ in ask.turns][1:] == [HIRO, PERSON]  # Hiro's question, then the new message
    instructions = ask.turns[0][1]
    assert "Hiro: the family's assistant" in instructions and "How Hiro is: Warm and playful." in instructions
    assert "Joe is the house's kid." in instructions and "Joe has just sent Hiro a message" in instructions
    assert "Joe's new message" in ask.questions[0].instructions
    assert ask.speakers[PERSON] == "Joe"
    feeling, _strength, action = ask.questions
    assert isinstance(feeling, Choice) and dict(feeling.options) == FEELINGS
    assert isinstance(action, Choice) and list(action.options) == [picker.NO_ACTION, *ACTIONS]


def test_a_reaction_switch_off_leaves_its_question_out() -> None:
    assert [q.name for q in picker.reaction_ask_for("Hi", action=False).questions] == ["feeling", "strength"]
    assert [q.name for q in picker.reaction_ask_for("Hi", feeling=False).questions] == ["action"]


def test_a_reaction_is_its_feeling_and_an_action_that_plays_while_hiro_thinks() -> None:
    answers = {**_answers("amused", 0.7, 4.0),
               "action": Answer("action", choice="laughing", probabilities={"laughing": 0.6})}
    reaction, why = picker.reaction_from(answers, 0.2)
    assert reaction == {"feeling": "amused", "strength": 1.0, "by": "model", "probability": 0.7,
                        "action": {"name": "laughing"}} and why == ""


def test_no_action_or_an_unsure_one_leaves_the_reaction_its_feeling_only() -> None:
    for acted in (Answer("action", choice="none", probabilities={"none": 0.9}),
                  Answer("action", choice="laughing", probabilities={"laughing": 0.1})):
        reaction, _ = picker.reaction_from({**_answers("surprised", 0.5), "action": acted}, 0.2)
        assert reaction is not None and "action" not in reaction


def test_a_reaction_with_neither_a_feeling_nor_an_action_is_none() -> None:
    reaction, why = picker.reaction_from({"action": Answer("action", choice="none", probabilities={"none": 1.0})},
                                         0.2)
    assert reaction is None and "neither" in why


def test_a_late_reaction_gives_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                    caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(picker, "decide", _decide("slow"))
    caplog.set_level(logging.INFO, logger="FEELINGS")
    assert asyncio.run(picker.pick_reaction(tmp_path, _prefs(time_limit_s=0.5), "Guess what!")) is None
    assert any("Reaction: not picked" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_a_reply_is_read_after_the_conversation_and_a_message_hiro_starts_without_it() -> None:
    from hirocli.services.feelings.context import FeelingContext

    context = FeelingContext(person="Joe", roles=("Kid",), turns=((True, "Can I go out?"), (False, "Homework first.")))
    reply = ask_for("Well done!", "Finished it!", person="Joe", context=context)
    assert [who for who, _ in reply.turns][1:] == [PERSON, HIRO, PERSON, HIRO]
    assert "Joe is the house's kid." in reply.turns[0][1]
    started = ask_for("Time for your vitamins!", context=context)
    assert [who for who, _ in started.turns][1:] == [HIRO]


# The sign and the action of Hiro's message (phase 11): the same request asks for them


def _picked(name: str, choice: str, probability: float = 0.8) -> dict[str, Answer]:
    return {name: Answer(name, choice=choice, probabilities={choice: probability})}


@pytest.mark.parametrize("answers", ["I passed!", ""])  # a reply, and a message Hiro starts
def test_one_request_asks_for_the_sign_and_the_action_with_the_minds_own_meanings(answers: str) -> None:
    ask = ask_for("Well done!", answers)
    assert [q.name for q in ask.questions] == ["feeling", "strength", "strip", "action", "action_when"]
    strip, action, when = ask.questions[2:]
    assert isinstance(strip, Choice) and isinstance(action, Choice) and isinstance(when, Choice)
    assert {k: v for k, v in strip.options.items() if k != picker.NO_SIGN} == STRIP_SIGNS
    assert {k: v for k, v in action.options.items() if k != picker.NO_ACTION} == ACTIONS
    assert next(iter(strip.options)) == picker.NO_SIGN and next(iter(action.options)) == picker.NO_ACTION
    assert tuple(when.options) == REPLY_WHEN  # before the words is the reaction's


@pytest.mark.parametrize("feeling, strip, action, names", [
    (True, True, False, ["feeling", "strength", "strip"]),
    (True, False, True, ["feeling", "strength", "action", "action_when"]),
    (True, False, False, ["feeling", "strength"]),
    (False, False, True, ["action", "action_when"]),
])
def test_only_what_is_asked_for_is_a_question(feeling: bool, strip: bool, action: bool, names: list[str]) -> None:
    ask = ask_for("Well done!", "I passed!", feeling=feeling, strip=strip, action=action)
    assert [q.name for q in ask.questions] == names


def test_the_sign_and_the_action_are_read_back_beside_the_feeling() -> None:
    answers = {**_answers("amused", 0.7, 4.0), **_picked("strip", "haha"), **_picked("action", "laughing"),
               **_picked("action_when", "after")}
    expression, why = expression_from(answers, 0.2)
    assert expression == {"feeling": "amused", "strength": 1.0, "by": "model", "probability": 0.7, "strip": "haha",
                          "action": {"name": "laughing", "when": "after"}} and why == ""


@pytest.mark.parametrize("extra", [
    {**_picked("strip", "none"), **_picked("action", "none"), **_picked("action_when", "during")},
    {**_picked("strip", "wow", 0.1), **_picked("action", "singing", 0.1)},  # under the floor
    {"strip": Answer("strip", refused=True), "action": Answer("action", refused=True)},
    {**_picked("strip", "boo"), **_picked("action", "dancing")},  # not of the standard
])
def test_no_sign_and_no_action_leave_the_feeling_alone(extra: dict[str, Answer]) -> None:
    expression, _ = expression_from({**_answers(), **extra}, 0.2)
    assert expression == {"feeling": "happy", "strength": 0.75, "by": "model", "probability": 0.6}


def test_an_action_with_no_usable_when_plays_during_the_words() -> None:
    for when in ({}, {"action_when": Answer("action_when", refused=True)}, _picked("action_when", "before")):
        expression, _ = expression_from({**_answers(), **_picked("action", "crying"), **when}, 0.2)
        assert expression is not None and expression["action"] == {"name": "crying", "when": "during"}


def test_a_sure_action_stays_without_a_feeling_and_a_sign_doesnt() -> None:
    from hirocli.domain.expression import EXPRESSION_KEY, expression_in

    unsure = {**_answers("amused", 0.1), **_picked("strip", "haha"), **_picked("action", "laughing"),
              **_picked("action_when", "during")}
    for answers in (unsure, {**_picked("action", "laughing"), **_picked("action_when", "during")}):
        expression, why = expression_from(answers, 0.2)
        assert expression == {"by": "model", "action": {"name": "laughing", "when": "during"}} and why == ""
        assert expression_in({EXPRESSION_KEY: expression}) == expression  # kept, it reads back the same


def test_no_action_when_only_the_action_was_asked_gives_none_and_says_so() -> None:
    expression, why = expression_from({**_picked("action", "none"), **_picked("action_when", "after")}, 0.2)
    assert expression is None and "no action" in why


def test_the_picks_line_names_the_sign_the_action_and_what_was_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    async def decide(*_: Any, **__: Any) -> Decided:
        return Decided({**_answers(), **_picked("strip", "yes"), **_picked("action", "singing"),
                        **_picked("action_when", "during")}, 1500, 400)

    monkeypatch.setattr(picker, "decide", decide)
    caplog.set_level(logging.INFO, logger="FEELINGS")
    assert asyncio.run(pick_feeling(tmp_path, _prefs(), "Well done!", answers="I passed!")) is not None
    assert any("happy (60%), strength 0.75, sign 'yes', singing during the words" in r.getMessage()
               for r in caplog.records)


@pytest.mark.parametrize("action", ["falls-asleep", "play-dead"])
def test_an_action_hiro_cant_talk_through_comes_after_the_words(action: str) -> None:
    # The real picks (Dec 18, 2026) said "during" for a good night: Hiro slept while it said it
    for when in (_picked("action_when", "during"), {}):
        expression, _ = expression_from({**_answers(), **_picked("action", action), **when}, 0.2)
        assert expression is not None and expression["action"] == {"name": action, "when": "after"}
