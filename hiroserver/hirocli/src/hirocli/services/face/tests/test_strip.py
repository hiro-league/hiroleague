"""When the strip's sign goes with a message (Hiro Row 1 - Body, phase 6): at most one message in ``every``."""

from __future__ import annotations

from hirocli.services.face.strip import strip_shows

SIGN = {"feeling": "happy", "strength": 1.0, "by": "mind", "strip": "yes"}
PLAIN = {"feeling": "happy", "strength": 1.0, "by": "mind"}


def test_a_sign_shows_when_the_last_messages_had_none() -> None:
    assert strip_shows([PLAIN, None, PLAIN], every=4)
    assert strip_shows([], every=4)


def test_never_two_in_a_row_and_at_most_one_in_every() -> None:
    assert not strip_shows([SIGN], every=4)
    assert not strip_shows([PLAIN, None, SIGN], every=4)
    # the fourth message back is out of the window: one in four
    assert strip_shows([PLAIN, None, PLAIN, SIGN], every=4)


def test_every_one_lets_each_message_have_its_sign() -> None:
    assert strip_shows([SIGN, SIGN], every=1)
