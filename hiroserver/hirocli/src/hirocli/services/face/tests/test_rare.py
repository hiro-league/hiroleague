"""What code keeps rare in what Hiro expresses (Hiro Row 1 - Body): the strip's sign and the action on the face, each
at most one message in its ``every``; an action that stays brings its own sign."""

from __future__ import annotations

from hirocli.services.face.rare import ACTION_HAS_ONE, LATELY, action_rows, acts, kept_rare, shows

SIGN = {"feeling": "happy", "strength": 1.0, "by": "mind", "strip": "yes"}
LAUGH = {"feeling": "amused", "strength": 1.0, "by": "mind", "action": {"name": "laughing", "when": "before"}}
PLAIN = {"feeling": "happy", "strength": 1.0, "by": "mind"}
EVERY = {"strip": 4, "action": 6}


def test_a_part_shows_when_the_last_messages_had_none_of_its_kind() -> None:
    assert shows([PLAIN, None, PLAIN], every=4, key="strip")
    assert shows([], every=4, key="strip")
    assert shows([LAUGH], every=4, key="strip")
    assert shows([SIGN], every=6, key="action")


def test_never_two_in_a_row_and_at_most_one_in_every() -> None:
    assert not shows([SIGN], every=4, key="strip")
    assert not shows([PLAIN, None, SIGN], every=4, key="strip")
    # the fourth message back is out of the window: one in four
    assert shows([PLAIN, None, PLAIN, SIGN], every=4, key="strip")
    assert not shows([PLAIN, PLAIN, PLAIN, PLAIN, LAUGH], every=6, key="action")
    assert shows([PLAIN, PLAIN, PLAIN, PLAIN, PLAIN, LAUGH], every=6, key="action")


def test_every_one_lets_each_message_have_one() -> None:
    assert shows([SIGN, SIGN], every=1, key="strip")


def test_a_laugh_kept_takes_the_messages_own_sign_out() -> None:
    expression = {**LAUGH, "strip": "haha"}
    assert kept_rare(expression, [PLAIN], EVERY) == [("strip", ACTION_HAS_ONE)]
    assert expression["action"] == {"name": "laughing", "when": "before"}
    assert "strip" not in expression


def test_a_laugh_too_soon_goes_and_the_sign_then_stays_when_it_may() -> None:
    expression = {**LAUGH, "strip": "haha"}
    assert kept_rare(expression, [PLAIN, LAUGH], EVERY) == [("action", LATELY)]
    assert expression["strip"] == "haha"
    assert "action" not in expression


def test_both_too_soon_both_go() -> None:
    expression = {**LAUGH, "strip": "haha"}
    assert kept_rare(expression, [SIGN, LAUGH], EVERY) == [("action", LATELY), ("strip", LATELY)]
    assert set(expression) == {"feeling", "strength", "by"}


# Actions counted with the reactions (phase 10): one count for both sides, the reaction first

REACTED = {"feeling": "amused", "strength": 1.0, "by": "model", "action": {"name": "laughing"}}


def test_a_reply_whose_reaction_laughed_doesnt_laugh_again() -> None:
    expression = dict(LAUGH)
    assert kept_rare(expression, [], EVERY, acted=[REACTED]) == [("action", LATELY)]
    assert "action" not in expression


def test_a_laugh_in_the_last_exchanges_either_side_keeps_this_one_out() -> None:
    for acted in ([None, None, REACTED], [None, LAUGH]):
        expression = dict(LAUGH)
        kept_rare(expression, [], EVERY, acted=acted)
        assert "action" not in expression


def test_a_laugh_older_than_the_window_lets_this_one_show() -> None:
    expression = dict(LAUGH)
    assert kept_rare(expression, [], EVERY, acted=[None] * action_rows(6) + [REACTED]) == []
    assert action_rows(6) == 11  # the reply's own reaction, then five exchanges


def test_an_action_may_play_when_neither_side_acted_in_the_window() -> None:
    assert acts([], 6) and acts([None, PLAIN, SIGN], 6)
    assert not acts([REACTED], 6) and not acts([None, LAUGH], 6)
    assert acts([None] * action_rows(6) + [LAUGH], 6)
