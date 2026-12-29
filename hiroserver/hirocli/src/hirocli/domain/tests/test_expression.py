"""What Hiro expresses (Hiro Row 1 - Body): the standard's names, the one form a feeling is kept in, and a reply's
answer read as its words and its feeling."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hirocli.domain.expression import (
    ACTION_WHEN_WORDS,
    ACTION_WORDS,
    ACTIONS,
    EXPRESSION_KEY,
    REACTION_KEY,
    REPLY_FEELING_WORDS,
    REPLY_WHEN,
    REPLY_WHEN_WORDS,
    FEELINGS_FILE,
    FEELING_WORDS,
    FEELINGS,
    STRIP_SIGNS,
    STRIP_WORDS,
    Answer,
    FEELING_FIELDS,
    ReplyForm,
    WordedForm,
    expression_in,
    expression_of,
    read_answer,
    says_nothing,
    switched,
)


def test_the_feelings_are_the_faces_35_grouped_from_at_rest_to_firm() -> None:
    assert list(FEELINGS) == [
        "neutral", "calm", "happy", "excited", "amused", "playful", "proud", "grateful", "approving", "affectionate",
        "empathetic", "hopeful", "interested", "curious", "fascinated", "surprised", "amazed", "impressed", "confused",
        "doubtful", "embarrassed", "concerned", "worried", "sorry", "afraid", "scared", "sad", "heartbroken",
        "disappointed", "tired", "bored", "disagreeing", "annoyed", "angry", "determined"]


def test_the_feeling_field_lists_every_name_with_its_meaning() -> None:
    assert FEELING_WORDS.startswith(
        'How you feel about what you say: "neutral" (nothing in particular), "calm" (at ease: a quiet, settled moment), ')
    assert FEELING_WORDS.endswith(
        '"angry" (angry for the person: someone treated them badly, never at them) or "determined" (set on getting '
        'something done)')
    assert all(f'"{name}" ({meaning})' in FEELING_WORDS for name, meaning in FEELINGS.items())


@pytest.mark.parametrize(("feeling", "strength", "expected"), [
    ("happy", 0.7, {"feeling": "happy", "strength": 0.7, "by": "mind"}),
    (" Concerned ", "0.25", {"feeling": "concerned", "strength": 0.25, "by": "mind"}),
    ("neutral", None, {"feeling": "neutral", "strength": 1.0, "by": "mind"}),  # no strength: full strength
    ("happy", "very", {"feeling": "happy", "strength": 1.0, "by": "mind"}),  # a word where a number belongs
    ("happy", 3, {"feeling": "happy", "strength": 1.0, "by": "mind"}),  # brought inside 0 to 1
    ("happy", -1, {"feeling": "happy", "strength": 0.0, "by": "mind"}),
    ("happy", float("nan"), {"feeling": "happy", "strength": 1.0, "by": "mind"}),
])
def test_a_feeling_of_the_standard_is_kept_with_its_strength_inside_0_to_1(feeling, strength, expected) -> None:
    assert expression_of(feeling, strength) == expected


@pytest.mark.parametrize("feeling", ["", None, "jealous", "thinking", 3])
def test_a_name_the_standard_doesnt_have_is_no_expression(feeling) -> None:
    # The message then has none, and the face stays at rest
    assert expression_of(feeling, 0.5) is None


def test_a_kept_expression_reads_back_from_a_messages_metadata() -> None:
    kept = {"feeling": "concerned", "strength": 0.4, "by": "mind"}
    assert expression_in({EXPRESSION_KEY: kept, "said": {}}) == kept
    assert expression_in({"said": {}}) is None
    assert expression_in({EXPRESSION_KEY: "happy"}) is None
    assert expression_in(None) is None


def test_a_reply_in_its_form_is_its_words_and_its_feeling() -> None:
    text = '{"reply": "Well done, Joe!", "feeling": "happy", "strength": 0.8}'
    assert read_answer(text) == Answer("Well done, Joe!", expression={"feeling": "happy", "strength": 0.8, "by": "mind"})


def test_a_reply_wrapped_in_a_code_fence_still_reads() -> None:
    text = '```json\n{"reply": "Line one.\\nLine two.", "feeling": "concerned", "strength": 0.5}\n```'
    assert read_answer(text) == Answer("Line one.\nLine two.",
                                       expression={"feeling": "concerned", "strength": 0.5, "by": "mind"})


def test_a_reply_with_a_feeling_outside_the_list_keeps_its_words_and_no_feeling() -> None:
    assert read_answer('{"reply": "Hmm.", "feeling": "jealous", "strength": 0.3}') == Answer("Hmm.")


@pytest.mark.parametrize("text", [
    "Just plain words.",
    "Plain words with {braces} in them.",
    '{"words": "the wrong field"}',
    '["a", "list"]',
])
def test_an_answer_that_isnt_the_form_goes_as_plain_words_with_no_feeling(text: str) -> None:
    assert read_answer(text) == Answer(text, in_form=False)


def test_the_form_asks_for_the_reply_the_emoji_and_the_quote_in_the_agreed_words() -> None:
    fields = ReplyForm.model_fields
    assert list(fields) == ["reply", "emoji", "quote", *FEELING_FIELDS]
    assert [fields[name].description for name in ("reply", "emoji", "quote")] == [
        "Your reply to {name}, exactly as {name} reads it; empty when the emoji says it all",
        "The emoji you put on {name}'s message; empty when you put none",
        "The earlier message your reply goes back to, so {name} sees which one you mean: a few words of it, exactly as "
        "they stand in the conversation; empty when there is none"]


@pytest.mark.parametrize(("text", "expected"), [
    ('{"reply": "Ha!", "emoji": "😂", "quote": "the duck"}', Answer("Ha!", "😂", "the duck")),
    ('{"reply": "", "emoji": "❤️", "quote": ""}', Answer(emoji="❤️")),
    ('{"emoji": "👍"}', Answer(emoji="👍")),
    ('{"reply": null, "emoji": null}', Answer()),
    ('{"reply": "Yes.", "emoji": "nice one"}', Answer("Yes.")),  # words where an emoji belongs
    ('{"reply": "Yes.", "emoji": "😂😂"}', Answer("Yes.")),
    ('Here it is:\n{"reply": "Yes.", "emoji": "", "quote": ""}\nDone.', Answer("Yes.")),
    ('{"reply": "", "emoji": ""}\n{"reply": "Yes.", "emoji": ""}', Answer("Yes.")),  # written twice
])
def test_an_answer_in_its_form_is_its_words_its_emoji_and_its_quote(text: str, expected: Answer) -> None:
    assert read_answer(text) == expected


@pytest.mark.parametrize(("text", "words", "emoji"), [
    ('{"reply": "She said "no way" and left.", "emoji": "😂", "quote": ""}', 'She said "no way" and left.', "😂"),
    ('{"reply": "It opens at eight, and', "It opens at eight, and", ""),  # cut off inside the words
    ('{"reply": "It opens at eight.", "emo', "It opens at eight.", ""),  # cut off inside the next field's name
    ('{"reply": "It opens at eight.", "emoji": "', "It opens at eight.", ""),
    ('```json\n{"reply": "Line one.\\nHe said "hi".", "emoji": ""}\n```', 'Line one.\nHe said "hi".', ""),
    ('{"reply": "Ha \\ud83d\\ude02 "so" funny", "emoji": ""}', 'Ha 😂 "so" funny', ""),
])
def test_a_broken_form_is_mended_and_never_reaches_the_person_as_a_form(text: str, words: str, emoji: str) -> None:
    answer = read_answer(text)
    assert (answer.words, answer.emoji, answer.mended) == (words, emoji, True)


# The face's own signs file, in the admin (hiro-face/body): what each sign looks like is the body's
_BODY_SIGNS = Path(__file__).resolve().parents[6] / "admin_frontend/src/lib/features/hiro-face/body/strip-signs.json"


def test_the_strips_signs_are_the_bodys_signs_marked_in_hiro() -> None:
    body = json.loads(_BODY_SIGNS.read_text(encoding="utf-8"))
    in_hiro = [key for key, sign in body.items() if not key.startswith("_") and sign.get("where") == "In Hiro"]
    assert list(STRIP_SIGNS) == in_hiro == ["no", "yes", "love", "wow", "haha", "hmm"]


def test_the_strip_field_lists_every_sign_with_its_meaning_and_none() -> None:
    assert ReplyForm.model_fields["strip"].description == STRIP_WORDS
    for key, meaning in STRIP_SIGNS.items():
        assert f'"{key}" ({meaning})' in STRIP_WORDS
    assert STRIP_WORDS.endswith('or "" for none')


def test_a_sign_of_the_standard_rides_with_the_feeling_and_any_other_is_left_out() -> None:
    assert expression_of("amused", 0.8, strip=" HAHA ") == {"feeling": "amused", "strength": 0.8, "by": "mind",
                                                            "strip": "haha"}
    assert "strip" not in expression_of("amused", 0.8, strip="fireworks")
    assert "strip" not in expression_of("amused", 0.8, strip="")
    assert expression_of("nonsense", 0.8, strip="haha") is None  # no feeling, no expression: no sign either


def test_a_reply_in_its_form_reads_its_sign_and_a_kept_one_reads_back() -> None:
    answer = read_answer('{"reply": "No way!", "feeling": "amazed", "strength": 0.9, "strip": "wow"}')
    expression = answer.expression
    assert answer.words == "No way!" and expression is not None and expression["strip"] == "wow"
    assert expression_in({EXPRESSION_KEY: expression}) == expression


# The face's own actions file, in the admin (hiro-face/body): how each action moves is the body's
_BODY_ACTIONS = Path(__file__).resolve().parents[6] / "admin_frontend/src/lib/features/hiro-face/body/actions.json"


def test_the_minds_actions_are_actions_of_the_body_and_turning_off_waits() -> None:
    body = json.loads(_BODY_ACTIONS.read_text(encoding="utf-8"))
    assert set(ACTIONS) <= {key for key in body if not key.startswith("_")}
    assert all(body[key]["where"] == "In Hiro" for key in ACTIONS)
    assert list(ACTIONS) == ["laughing", "crying", "singing", "whistling", "falls-asleep", "wakes-up", "play-dead"]


def test_the_action_fields_list_each_action_with_its_meaning_and_when_it_plays() -> None:
    for form in (ReplyForm, WordedForm):
        assert form.model_fields["action"].description == ACTION_WORDS
    assert WordedForm.model_fields["action_when"].description == ACTION_WHEN_WORDS
    # A reply's action plays during its words or after them: before them is the reaction's (phase 10)
    assert ReplyForm.model_fields["action_when"].description == REPLY_WHEN_WORDS
    assert '"before"' not in REPLY_WHEN_WORDS and all(f'"{w}"' in REPLY_WHEN_WORDS for w in REPLY_WHEN)
    for key, meaning in ACTIONS.items():
        assert f'"{key}" ({meaning})' in ACTION_WORDS
    assert ACTION_WORDS.endswith('or "" for none')
    assert all(f'"{when}"' in ACTION_WHEN_WORDS for when in ("before", "during", "after"))


def test_an_action_of_the_standard_rides_with_the_feeling_with_when_it_plays() -> None:
    assert expression_of("amused", 0.9, action=" Laughing ", action_when="AFTER")["action"] == \
        {"name": "laughing", "when": "after"}
    # a when it doesn't know is before the words
    assert expression_of("amused", 0.9, action="laughing", action_when="later")["action"] == \
        {"name": "laughing", "when": "before"}
    assert "action" not in expression_of("amused", 0.9, action="turns-off")
    assert "action" not in expression_of("amused", 0.9, action="")
    assert expression_of("nonsense", 0.9, action="laughing") is None


def test_a_reply_in_its_form_reads_its_action_and_a_kept_one_reads_back() -> None:
    answer = read_answer('{"reply": "Ha! Outstanding in his field.", "feeling": "amused", "strength": 1, '
                         '"action": "laughing", "action_when": "after"}')
    expression = answer.expression
    assert answer.words == "Ha! Outstanding in his field." and expression is not None
    assert expression["action"] == {"name": "laughing", "when": "after"}
    assert expression_in({EXPRESSION_KEY: expression}) == expression


def test_a_replys_action_named_before_its_words_plays_during_them() -> None:
    expression = read_answer(
        '{"reply": "Ha!", "feeling": "amused", "action": "laughing", "action_when": "before"}').expression
    assert expression is not None and expression["action"]["when"] == "during"


def test_a_replys_feeling_is_how_hiro_feels_as_it_answers_and_the_meanings_come_from_the_file() -> None:
    assert ReplyForm.model_fields["feeling"].description == REPLY_FEELING_WORDS
    assert REPLY_FEELING_WORDS.startswith("How you feel as you give this reply")
    on_file = json.loads(FEELINGS_FILE.read_text(encoding="utf-8"))["feelings"]
    assert list(on_file.items()) == list(FEELINGS.items())


# Phase 10: the reaction on a person's message, and the owner's switches


def test_a_reaction_reads_back_from_its_own_key() -> None:
    reaction = {"feeling": "surprised", "strength": 0.75, "by": "model"}
    assert expression_in({REACTION_KEY: reaction}, REACTION_KEY) == reaction
    assert expression_in({REACTION_KEY: reaction}) is None  # the reply's key is another


def test_the_switches_leave_out_the_feeling_or_the_action() -> None:
    laugh = {"feeling": "amused", "strength": 1.0, "by": "mind", "strip": "haha",
             "action": {"name": "laughing", "when": "during"}}
    assert switched(laugh, feeling=True, action=False) == {"feeling": "amused", "strength": 1.0, "by": "mind",
                                                           "strip": "haha"}
    acted = switched(laugh, feeling=False, action=True)
    assert acted == {"by": "mind", "action": {"name": "laughing", "when": "during"}}
    assert expression_in({EXPRESSION_KEY: acted}) == acted  # an action alone reads back
    assert switched(laugh, feeling=False, action=False) is None
    assert switched({"feeling": "happy", "strength": 1.0, "by": "mind"}, feeling=False, action=True) is None


def test_sleeping_and_playing_dead_come_after_the_words_and_a_reactions_while_hiro_thinks() -> None:
    for name in ("falls-asleep", "play-dead"):
        for when in ("before", "during", "after"):
            kept = expression_of("calm", 1.0, action=name, action_when=when)
            assert kept is not None and kept["action"] == {"name": name, "when": "after"}
        reaction = expression_of("calm", 1.0, action=name)
        assert reaction is not None and reaction["action"]["when"] == "before"
    sung = expression_of("happy", 1.0, action="singing", action_when="during")
    assert sung is not None and sung["action"]["when"] == "during"


def test_an_answer_with_no_words_for_the_person_is_told_from_one_with_some() -> None:
    assert says_nothing("") and says_nothing("  \n") and says_nothing('{"reply": " ", "feeling": "happy"}')
    assert says_nothing('{"reply": "", "emoji": ""}') and not says_nothing('{"reply": "", "emoji": "😂"}')
    assert not says_nothing("Hello") and not says_nothing('{"reply": "Hello", "feeling": "happy"}')
    assert not says_nothing('{"speak": false}')  # a wake's decision to stay quiet is an answer
