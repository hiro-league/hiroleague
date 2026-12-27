"""What a voice is told before a text: its profile's prompt, filled in."""

from __future__ import annotations

from typing import Any

import pytest

from hirocli.domain.expression import FEELINGS
from hirocli.domain.preferences import VoiceProfile
from hirocli.services.voice.style import told

STYLE = "Style: a smile you can hear. Pace: Natural."
PROMPT = """Read the text based on the notes.

# Audio Profile
A helpful assistant.

# General Style
{style}

# Directions
Accent: American (Gen).

# Feeling
{feeling}

#Action
{action}"""
TOP = "Read the text based on the notes.\n\n# Audio Profile\nA helpful assistant."
ACCENT = "# Directions\nAccent: American (Gen)."


def _profile(**fields: Any) -> VoiceProfile:
    return VoiceProfile(**{"label": "Hiro", "model": "google:gemini-3.8-flash-tts", "voice": "kore", "style": STYLE, **fields})


def _felt(feeling: str | None, strength: float = 0.5, action: str = "", when: str = "during") -> dict[str, Any]:
    return {"feeling": feeling, "strength": strength, **({"action": {"name": action, "when": when}} if action else {})}


def test_a_feeling_takes_the_place_of_the_style() -> None:
    assert told(_profile(prompt=PROMPT), _felt("playful", 0.66, "laughing")) == (
        f"{TOP}\n\n{ACCENT}\n\n# Feeling\nplayful, joking or teasing, in fun\n\n#Action\nlaughing as you speak")


@pytest.mark.parametrize("expression", [
    None, {}, _felt("neutral"), _felt("made-up"),
    _felt("neutral", action="laughing", when="after"), _felt("neutral", action="laughing", when="before"),
    _felt("neutral", action="whistling"),  # it has no words for a voice
])
def test_with_no_feeling_the_style_is_used_and_nothing_empty_is_left(expression: dict[str, Any] | None) -> None:
    assert told(_profile(prompt=PROMPT), expression) == f"{TOP}\n\n# General Style\n{STYLE}\n\n{ACCENT}"


@pytest.mark.parametrize("expression", [
    _felt("neutral", action="singing"),
    {"action": {"name": "singing", "when": "during"}},  # the feeling is switched off
])
def test_an_action_with_no_feeling_keeps_the_style(expression: dict[str, Any]) -> None:
    assert told(_profile(prompt=PROMPT), expression) == (
        f"{TOP}\n\n# General Style\n{STYLE}\n\n{ACCENT}\n\n#Action\na sing-song, happy lilt")


@pytest.mark.parametrize(("strength", "words"), [(0.2, "a little sad, down"), (0.5, "sad, down"), (0.9, "very sad, down")])
def test_a_feeling_says_how_strongly_it_is_held(strength: float, words: str) -> None:
    assert told(_profile(), _felt("sad", strength)) == f"# Feeling\n{words}"


def test_a_profile_with_no_prompt_of_its_own_is_told_its_style_alone() -> None:
    assert told(_profile()) == told(_profile(prompt="  ")) == STYLE
    assert told(_profile(style="")) == ""


def test_a_prompt_with_no_place_for_the_feeling_keeps_its_style() -> None:
    assert told(_profile(prompt="Say it so. {style}"), _felt("sad")) == f"Say it so. {STYLE}"


@pytest.mark.parametrize(("expression", "words"), [
    (None, "[bright, sunny, inviting]"),
    (_felt("empathetic", 0.9), "[very empathetic]"),
    (_felt("playful", action="laughing"), "[playful, laughing as you speak]"),
    (_felt("neutral", action="laughing"), "[bright, sunny, inviting] [laughing as you speak]"),
])
def test_elevenlabs_is_told_in_tags_with_the_feelings_name_alone(expression: dict[str, Any] | None, words: str) -> None:
    fields = {"model": "elevenlabs:eleven_v4_turbo", "style": "bright, sunny, inviting"}
    assert told(_profile(**fields), expression) == words
    # A tag the owner adds to the prompt is always there
    owners = _profile(**fields, prompt="[slow, relaxed pace]\n[{style}]\n[{feeling}, {action}]")
    assert told(owners, expression) == f"[slow, relaxed pace] {words}"


def test_a_tag_with_nothing_in_it_is_left_out() -> None:
    assert told(_profile(model="elevenlabs:eleven_v4", style="")) == ""


def test_what_is_filled_in_is_left_as_it_is() -> None:
    once = told(_profile(prompt=PROMPT), _felt("amused", action="laughing"))
    assert told(_profile(prompt=once)) == once  # a reply's prompt is filled once, then handed on


def test_no_feelings_words_say_when_to_pick_it() -> None:
    for name in FEELINGS:
        assert ":" not in told(_profile(style=""), _felt(name))
