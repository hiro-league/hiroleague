"""What of a written reply is said aloud (services/voice/spoken.py)."""

from __future__ import annotations

import pytest

from hirocli.services.voice.spoken import EMOJI_LAUGH, EMOJI_WRITTEN, pieces, sentences, spoken


@pytest.mark.parametrize(("written", "said"), [
    ("Here it is:\nhttps://www.example.com/watch?v=a1B2\n\nTell me what you think.",
     "Here it is:\nTell me what you think."),
    ("اتفضل النسخة دي:\nhttps://example.com/x\nقولي رأيك 😄", "اتفضل النسخة دي:\nقولي رأيك."),
    ("The trailer (https://example.com/t) is out.", "The trailer is out."),
    ("Look at https://example.com/a, then call me.", "Look at, then call me."),
    ("Read [the review](https://example.com/r) first.", "Read the review first."),
    ("It's all in https://example.com/Mercury_(planet), I think.", "It's all in, I think."),
    ("See www.example.com/menu tonight", "See tonight."),
    ("[https://example.com](https://example.com)\nDone.", "Done."),
    ("https://example.com/only", ""),
    ("It's on bbc.com tonight.", "It's on bbc.com tonight."),
])
def test_web_addresses_are_not_said(written: str, said: str) -> None:
    assert spoken(written) == said


@pytest.mark.parametrize(("written", "said"), [
    ("**Tuesday** at *6 PM*\n\n- milk\n- `bread`", "Tuesday at 6 PM.\nmilk.\nbread."),
    ("## The plan\n1. Pack\n2. Leave", "The plan.\n1. Pack.\n2. Leave."),
    ("Set snake_case to 3*4", "Set snake_case to 3*4."),
    ('He said "go"', 'He said "go".'),
])
def test_marks_go_and_a_line_ends(written: str, said: str) -> None:
    assert spoken(written) == said


@pytest.mark.parametrize(("written", "said"), [
    ("The boat is ours 🎉 Bring a jacket", "The boat is ours. Bring a jacket."),
    ("القهوة جاهزة ☕ تعالى بسرعة 😄", "القهوة جاهزة. تعالى بسرعة."),
    ("I love 🍕 and salad", "I love and salad."),
    ("Done! ✅", "Done!"),
    ("Look 👀, a boat", "Look, a boat."),
    ("Hers 🤦🏽‍♀️❤️ now", "Hers now."),
    ("❤️🎉", ""),
])
def test_emoji_are_silent(written: str, said: str) -> None:
    assert spoken(written) == said


def test_the_first_laughing_emoji_is_a_laugh() -> None:
    assert spoken("It fell 😂 twice 😂😂\nReally 🤣", EMOJI_LAUGH) == "It fell. <laugh> twice.\nReally."
    assert spoken("😂😂", EMOJI_LAUGH) == ""


def test_emoji_as_written() -> None:
    assert spoken("**Here** 😄\nhttps://example.com", EMOJI_WRITTEN) == "Here. 😄"
    assert spoken("Ready? 🎉🎉\nCome ☕ now", EMOJI_WRITTEN) == "Ready? 🎉🎉\nCome ☕ now."


def test_emoji_stay_with_the_sentence_they_close() -> None:
    assert sentences('He said "go!" 😂 ❤️ Then he left. 🎬\n🎉\nBye. 👋🏽') == [
        'He said "go!" 😂 ❤️', "Then he left. 🎬 🎉", "Bye. 👋🏽"]


def test_sentences() -> None:
    assert sentences("Hi! See e.g. this one. كيف حالك؟ تمام.\nmilk.") == [
        "Hi!", "See e.g. this one.", "كيف حالك؟", "تمام.", "milk."]


def test_pieces_are_whole_sentences() -> None:
    assert pieces("One. Two. Three.") == ["One. Two. Three."]
    long = "This sentence alone is long enough to be a piece of its own, surely it is."
    assert pieces(f"Hi. {long} {long} Bye.") == [f"Hi. {long}", f"{long} Bye."]
    said = f"Hi. {long}\nmilk.\nbread. {long}"
    assert " ".join(pieces(said)) == " ".join(said.split())
    assert pieces("") == []
