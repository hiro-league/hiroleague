"""How Hiro replies, text or voice: each way, and the words a wrong one gets."""

from __future__ import annotations

import pytest

from hirocli.domain.reply_ways import REPLY_WAYS, ReplyAs, reply_as, way_words

ALONE, WITH_WORDS, NO_VOICE = ReplyAs(voice=True, alone=True), ReplyAs(voice=True), ReplyAs(voice=False)


@pytest.mark.parametrize(("way", "to_text", "to_voice"), [
    ("same", NO_VOICE, ALONE), ("text", NO_VOICE, NO_VOICE), ("voice", ALONE, ALONE), ("both", WITH_WORDS, WITH_WORDS)])
def test_each_way(way: str, to_text: ReplyAs, to_voice: ReplyAs) -> None:
    assert (reply_as(way, to_voice=False), reply_as(way, to_voice=True)) == (to_text, to_voice)


def test_random_is_text_or_voice_evenly_whatever_the_person_wrote() -> None:
    for spoken in (False, True):
        assert (reply_as("random", to_voice=spoken, coin=0.49), reply_as("random", to_voice=spoken, coin=0.5)) == (ALONE, NO_VOICE)
        voices = sum(reply_as("random", to_voice=spoken).voice for _ in range(2000))
        assert 850 < voices < 1150


def test_a_way_is_read_as_typed_and_a_wrong_one_names_them() -> None:
    assert (way_words(" Voice "), way_words("")) == ("voice", "")
    with pytest.raises(ValueError, match=", ".join(REPLY_WAYS)):
        way_words("song")
