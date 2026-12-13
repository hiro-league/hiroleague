"""The family's words in the logs: kept only when the process keeps them (logging_foundation.words; Ground B, phase 4)."""

from __future__ import annotations

import logging

import pytest

from hiro_commons.logging_foundation import line, words


@pytest.fixture(autouse=True)
def _restore():
    before = words.kept()
    yield
    words.keep(before)


def _record(**fields) -> logging.LogRecord:
    rec = logging.LogRecord("COMM", logging.INFO, "", 0, "Received — Dana · text", (), None)
    setattr(rec, line.ATTRIBUTES, fields)
    return rec


def test_a_process_that_never_says_keeps_the_words():
    # An app and EvalHiro never call keep(): their lines are as they were
    assert words.kept() is True
    assert line.fields_of(_record(text_preview="pick up milk"))["text_preview"] == "pick up milk"


def test_words_left_out_are_written_as_their_size():
    words.keep(False)
    fields = line.fields_of(_record(text_preview="pick up milk", content_hint="a | b", msg_id="m-1", chars=12,
                                    api_key="sk-1"))
    assert fields["text_preview"] == "[12 chars]"
    assert fields["content_hint"] == "[5 chars]"
    assert fields["msg_id"] == "m-1" and fields["chars"] == 12
    assert fields["api_key"] == line.HIDDEN  # the secrets rule still holds


def test_sizes_of_lists_and_dicts_and_nothing_for_empty():
    words.keep(False)
    assert words.size_of(["a", "b"]) == "[2 items]"
    assert words.size_of({"a": 1}) == "[1 fields]"
    assert words.hide_words({"text": "", "body": None}) == {"text": "", "body": None}


def test_shown_follows_the_switch():
    assert words.shown("hello") == "hello"
    words.keep(False)
    assert words.shown("hello") == "[5 chars]"
    assert words.shown("") == ""
    words.keep(True)
    assert line.fields_of(_record(transcript="hello there"))["transcript"] == "hello there"
