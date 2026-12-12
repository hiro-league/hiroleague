"""The writes on a message's path take turns and wait longer for data.db (``data_store.writing``).

Before: a person's first chat user, a message's save and its turn's marks each opened data.db with Python's 5 s busy
wait and no order among them; only a reply's changes of state took a turn and waited 30 s. In the lab run of December
10, 2026 a person's first message was dropped at admission on a Windows 11 and a reply's save failed on a Windows 10,
both on "database is locked".
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
from hiro_commons.sqlite import Busy, busy, opened

from hirocli.domain import conversation_channel, data_store, message_store, reply_delivery
from hirocli.domain.data_store import data_db_path, ensure_data_db, writing


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _save(workspace: Path, external_id: str = "m-1") -> int:
    return message_store._sync_save(workspace, external_id=external_id, channel_id=1, user_id=None, sender_type="user",
                                    sender_id="dev-1", content_type="text", body="hi", metadata=None, created_at=None)


def test_a_write_on_a_messages_path_waits_longer_than_a_read(workspace: Path) -> None:
    with writing(workspace) as conn:
        waits_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert waits_ms == data_store.WRITE_WAIT_S * 1000 == 30_000


# Each write on a message's path, by what it does
_WRITES: dict[str, Callable[[Path], object]] = {
    "a person's first chat user": lambda w: data_store.chat_user_id(w, "person-1", owner=False),
    "a person's first conversation": lambda w: conversation_channel.create_channel(w, name="Theirs", character_id="c"),
    "the message's save": _save,
    "the conversation's last time": lambda w: conversation_channel.update_last_message_at(w, 1),
    "the turn's mark": lambda w: message_store._sync_patch_metadata(w, 1, {"agent": {"status": "processing"}}),
    "a voice message's words": lambda w: message_store._sync_update_body(w, 1, "what was said"),
    "a reply's change of state": lambda w: reply_delivery.move(w, 1, "devices", reply_delivery.SENT),
}


@pytest.mark.parametrize("write", _WRITES.values(), ids=_WRITES.keys())
def test_each_write_on_a_messages_path_takes_the_one_turn(workspace: Path, monkeypatch: pytest.MonkeyPatch,
                                                         write: Callable[[Path], object]) -> None:
    monkeypatch.setattr(data_store, "WRITE_WAIT_S", 0.05)
    with writing(workspace), pytest.raises(Busy) as refused:  # another write has the turn for longer than the wait
        write(workspace)
    assert busy(refused.value)
    write(workspace)  # the turn is free again: it goes


def test_a_read_needs_no_turn(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    known = data_store.chat_user_id(workspace, "person-1", owner=False)
    monkeypatch.setattr(data_store, "WRITE_WAIT_S", 0.05)
    with writing(workspace):
        assert data_store.chat_user_id(workspace, "person-1", owner=False) == known  # a person Hiro knows: a read


def test_a_database_held_past_the_longer_wait_reads_as_busy_and_the_turn_is_given_back(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_store, "WRITE_WAIT_S", 0.05)
    with opened(data_db_path(workspace), isolation_level=None) as holder:
        holder.execute("BEGIN IMMEDIATE")  # another process writing, for longer than the wait
        with pytest.raises(sqlite3.OperationalError) as locked:
            _save(workspace)
        holder.execute("ROLLBACK")
    assert busy(locked.value) and not isinstance(locked.value, Busy)  # SQLite's own "database is locked"
    assert _save(workspace) > 0  # the failed write gave its turn back
