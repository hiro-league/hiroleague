"""Reading what a memory search's last answer picked."""

from __future__ import annotations

import pytest

from hiro_memory.conversation.agent.picks import Picks, UnreadablePicks, read_picks


@pytest.mark.parametrize("useful", ["[1, 2]", '"1,2"', '["1", "(2)"]', '"(1) (2)"', "[1, 2, 9]"])
def test_numbers_are_read_as_a_list_or_as_text(useful: str) -> None:
    """A number no item has is left out (9 of 3)."""
    assert read_picks(f'{{"useful": {useful}, "note": " Both hold. "}}', found=3) == Picks(frozenset({1, 2}), "Both hold.")


@pytest.mark.parametrize("useful", ["[]", '""'])
def test_naming_none_is_an_answer(useful: str) -> None:
    assert read_picks(f'{{"useful": {useful}, "note": null}}', found=3) == Picks(frozenset(), "")


def test_a_fence_or_a_word_around_the_form_is_read_through() -> None:
    assert read_picks('Here:\n```json\n{"useful": [3]}\n```', found=3) == Picks(frozenset({3}), "")


@pytest.mark.parametrize("text", [
    "", "No relevant memory.", "{useful: 1}", '{"note": "Only a note"}', '{"useful": null}', '{"useful": "the first"}',
    '{"useful": "1-3"}', '{"useful": [true]}', '{"useful": [7, 8]}',
])
def test_anything_else_cant_be_read(text: str) -> None:
    """Numbers that name no item at all are no answer either: the search meant something by them."""
    with pytest.raises(UnreadablePicks):
        read_picks(text, found=3)
