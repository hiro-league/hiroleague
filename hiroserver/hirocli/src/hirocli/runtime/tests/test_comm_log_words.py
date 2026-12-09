"""A request's params and an answer's data in the core's message lines follow the owner's words switch (Ground B,
phase 4): a phone's history page was logged whole, every message in it."""

from __future__ import annotations

import pytest

from hiro_commons.logging_foundation import words
from hirocli.runtime.comm_log import _shape


@pytest.fixture(autouse=True)
def _restore():
    before = words.kept()
    yield
    words.keep(before)


def test_kept_the_data_is_whole():
    words.keep(True)
    data = {"messages": [{"body": "pick up milk"}], "more": False}
    assert _shape(data) == data


def test_left_out_each_field_is_its_size():
    words.keep(False)
    assert _shape({"messages": [{"body": "a"}, {"body": "b"}], "more": False, "total": 2, "next": "abc"}) == {
        "messages": "[2 items]", "more": False, "total": 2, "next": "[3 chars]"}
    assert _shape("hello") == "[5 chars]"
