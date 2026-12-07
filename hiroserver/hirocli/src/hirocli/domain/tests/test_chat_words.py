"""A chat turn's words read from the chat when the logs keep only ids (Hiro Row 1 - Ground B, phase 4): by the
messages' ids, in one batch, the reply found just after its message in the same channel; a deleted message has none."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from hirocli.domain import chat_words
from hirocli.domain.chat_words import is_size, turn_words
from hirocli.domain.data_store import data_db_path
from hirocli.domain.message_store import _sync_save


def say(workspace: Path, external_id: str, body: str, *, channel: int = 1, reply_to: str | None = None) -> int:
    """Keep one message as the chat keeps it: a person's, or Hiro's reply naming its message."""
    return _sync_save(workspace, external_id=external_id, channel_id=channel, user_id=None,
                      sender_type="agent" if reply_to else "user", sender_id="hiro" if reply_to else "u1",
                      content_type="text", body=body, metadata={"in_reply_to": reply_to} if reply_to else None,
                      created_at=None)


def test_a_size_is_told_from_words() -> None:
    assert is_size("[42 chars]") and is_size("[3 items]") and is_size("[2 fields]")
    assert not is_size("Is the garage closed?") and not is_size("") and not is_size(None)


def test_each_message_gets_its_words_and_its_replys(tmp_path: Path) -> None:
    say(tmp_path, "m1", "Is the garage closed?")
    say(tmp_path, "m2", "Turn on the porch light", channel=2)
    say(tmp_path, "m1-reply", "Yes, it is.", reply_to="m1")
    say(tmp_path, "m2-reply", "Done.", channel=2, reply_to="m2")
    say(tmp_path, "m1-again", "A second answer", reply_to="m1")  # the turn's first reply is the one shown
    got = turn_words(tmp_path, ["m1", "m2", "gone"])
    assert {k: (v.said, v.reply) for k, v in got.items()} == {
        "m1": ("Is the garage closed?", "Yes, it is."),
        "m2": ("Turn on the porch light", "Done."),
    }
    assert turn_words(tmp_path, ["m1"], replies=False)["m1"].reply == ""


def test_a_reply_is_looked_for_only_just_after_its_message(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(chat_words, "REPLY_WINDOW", 2)
    say(tmp_path, "m1", "Hello")
    say(tmp_path, "other-1", "x", channel=2)
    say(tmp_path, "other-2", "y", channel=2)
    say(tmp_path, "m1-reply", "Hi!", reply_to="m1")  # 3 ids after its message: past the window
    assert turn_words(tmp_path, ["m1"])["m1"].reply == ""


def test_a_deleted_message_has_no_words(tmp_path: Path) -> None:
    say(tmp_path, "m1", "Is the garage closed?")
    with sqlite3.connect(data_db_path(tmp_path)) as conn:
        conn.execute("DELETE FROM messages WHERE external_id = 'm1'")
    assert turn_words(tmp_path, ["m1"]) == {}


def test_no_chat_yet_answers_nothing(tmp_path: Path) -> None:
    assert turn_words(tmp_path, ["m1"]) == {}
    assert not data_db_path(tmp_path).exists()  # read-only: a page never makes the chat's database


def test_many_messages_are_read_in_batches(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(chat_words, "_BATCH", 2)
    for n in range(5):
        say(tmp_path, f"m{n}", f"words {n}")
        say(tmp_path, f"r{n}", f"reply {n}", reply_to=f"m{n}")
    got = turn_words(tmp_path, [f"m{n}" for n in range(5)])
    assert [(got[f"m{n}"].said, got[f"m{n}"].reply) for n in range(5)] == [(f"words {n}", f"reply {n}")
                                                                          for n in range(5)]
