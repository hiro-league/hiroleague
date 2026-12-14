"""When Hiro's face goes with a WhatsApp message: a strong feeling, not neutral, not the same face again soon."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hirocli.services.face.when import SAME_FACE_QUIET, STRENGTH_AT_LEAST, Sent, face_for

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _feels(feeling: str, strength: float) -> dict:
    return {"feeling": feeling, "strength": strength, "by": "mind"}


def test_a_strong_feeling_sends_its_face() -> None:
    assert face_for(_feels("happy", 0.95), None, NOW) == ("happy", 0.95)


def test_the_level_itself_is_strong_enough() -> None:
    assert face_for(_feels("concerned", STRENGTH_AT_LEAST), None, NOW) == ("concerned", STRENGTH_AT_LEAST)


def test_a_weak_feeling_goes_as_words_only() -> None:
    assert face_for(_feels("happy", STRENGTH_AT_LEAST - 0.01), None, NOW) is None


def test_neutral_never_sends_a_face() -> None:
    assert face_for(_feels("neutral", 1.0), None, NOW) is None


def test_no_feeling_or_an_unknown_one_sends_nothing() -> None:
    assert face_for(None, None, NOW) is None
    assert face_for({}, None, NOW) is None
    assert face_for(_feels("ecstatic", 1.0), None, NOW) is None


def test_the_same_face_isnt_sent_again_soon() -> None:
    # The real test's case (Dec 13): a plain question right after the worry came back concerned 0.8
    last = Sent("concerned", NOW - timedelta(minutes=2))
    assert face_for(_feels("concerned", 0.8), last, NOW) is None


def test_the_same_face_goes_again_after_the_quiet_time() -> None:
    last = Sent("concerned", NOW - SAME_FACE_QUIET)
    assert face_for(_feels("concerned", 0.9), last, NOW) == ("concerned", 0.9)


def test_another_feeling_goes_at_once() -> None:
    last = Sent("concerned", NOW - timedelta(minutes=2))
    assert face_for(_feels("happy", 0.9), last, NOW) == ("happy", 0.9)
