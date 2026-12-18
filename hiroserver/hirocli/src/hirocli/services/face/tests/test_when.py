"""When Hiro's face goes with a WhatsApp message: a feeling as strong as the owner's level, not neutral, not the same
face again soon."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hirocli.domain.preferences.models_feelings import FeelingsPreferences
from hirocli.services.face.when import SAME_FACE_QUIET, Sent, face_for

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
LEVEL = FeelingsPreferences().whatsapp_face_strength


def _feels(feeling: str, strength: float) -> dict:
    return {"feeling": feeling, "strength": strength, "by": "mind"}


def test_a_strong_feeling_sends_its_face() -> None:
    assert face_for(_feels("happy", 0.95), None, NOW, LEVEL) == ("happy", 0.95)


def test_the_level_itself_is_strong_enough() -> None:
    assert face_for(_feels("concerned", LEVEL), None, NOW, LEVEL) == ("concerned", LEVEL)


def test_a_weak_feeling_goes_as_words_only() -> None:
    assert face_for(_feels("happy", LEVEL - 0.01), None, NOW, LEVEL) is None


def test_neutral_never_sends_a_face() -> None:
    assert face_for(_feels("neutral", 1.0), None, NOW, LEVEL) is None


def test_no_feeling_or_an_unknown_one_sends_nothing() -> None:
    assert face_for(None, None, NOW, LEVEL) is None
    assert face_for({}, None, NOW, LEVEL) is None
    assert face_for(_feels("ecstatic", 1.0), None, NOW, LEVEL) is None


def test_the_same_face_isnt_sent_again_soon() -> None:
    # The real test's case (Dec 13): a plain question right after the worry came back concerned 0.8
    last = Sent("concerned", NOW - timedelta(minutes=2))
    assert face_for(_feels("concerned", 0.8), last, NOW, LEVEL) is None


def test_the_same_face_goes_again_after_the_quiet_time() -> None:
    last = Sent("concerned", NOW - SAME_FACE_QUIET)
    assert face_for(_feels("concerned", 0.9), last, NOW, LEVEL) == ("concerned", 0.9)


def test_another_feeling_goes_at_once() -> None:
    last = Sent("concerned", NOW - timedelta(minutes=2))
    assert face_for(_feels("happy", 0.9), last, NOW, LEVEL) == ("happy", 0.9)


def test_the_level_starts_near_strongly() -> None:
    # Michel's pick (Dec 18, 2026): at 0.8 no face went on live in three days; 0.75 is "strongly" on the model's scale
    assert LEVEL == 0.7


def test_the_owners_level_decides() -> None:
    assert face_for(_feels("proud", 0.72), None, NOW, 0.8) is None
    assert face_for(_feels("proud", 0.72), None, NOW, 0.6) == ("proud", 0.72)


def test_an_action_with_no_feeling_sends_no_face() -> None:
    # The decision model may be sure of a laugh and unsure of the feeling, or the feeling's switch is off
    laugh = {"by": "model", "action": {"name": "laughing", "when": "during"}}
    assert face_for(laugh, None, NOW, LEVEL) is None
