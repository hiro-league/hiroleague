"""A preference write that doesn't validate is refused in words a person reads, never pydantic's whole dump."""

from __future__ import annotations

import pytest

from hirocli.domain.preferences import validated_preferences


class _Refused(ValueError):
    pass


def test_a_validators_own_words_come_alone() -> None:
    data = {"ai": {"profiles": {"mine": {"label": "Mine", "model": "openai:gpt-6-luna"}}, "uses": {"home:ask": "nope"}}}
    with pytest.raises(_Refused) as refused:
        validated_preferences(data, error=_Refused)
    assert str(refused.value) == "AI use 'home:ask' points at an unknown profile 'nope'"


def test_a_field_of_the_wrong_kind_says_where_and_what() -> None:
    with pytest.raises(ValueError) as refused:
        validated_preferences({"ai": {"uses": {"home:ask": 5}}})
    words = str(refused.value)
    assert words.startswith("ai.uses.home:ask: ") and "validation error" not in words and "errors.pydantic" not in words


def test_valid_preferences_pass() -> None:
    assert validated_preferences({}).ai.uses == {}
