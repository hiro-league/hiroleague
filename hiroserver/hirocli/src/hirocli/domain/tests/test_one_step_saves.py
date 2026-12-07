"""Two writers at once never lose a field (Ground B, phase 6): a row's details, an attachment's details and an event's
steps were read, changed and written back, so the second writer's save dropped what the first wrote meanwhile.

- A message's details and an attachment's details are set in the one statement that writes them.
- An event's steps are added in one statement; a write that reads first holds the row from its read.
- Details that aren't a JSON object start again from an empty one, as before.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from hirocli.domain import mind_records
from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.message_attachments import insert_attachment, update_attachment_metadata
from hirocli.domain.message_store import _sync_patch_metadata, _sync_save

WRITERS = 16


def _at_once(work: Callable[[int], None]) -> None:
    """``work(n)`` for each writer, all starting together."""
    gate = threading.Barrier(WRITERS)
    errors: list[BaseException] = []

    def run(n: int) -> None:
        try:
            gate.wait()
            work(n)
        except BaseException as exc:  # recorded for the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(n,)) for n in range(WRITERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []


@pytest.fixture
def message(tmp_path: Path) -> int:
    get_default_user_id(tmp_path)
    channel = _list_channels(tmp_path)[0]
    return _sync_save(tmp_path, external_id="m1", channel_id=int(channel.id), user_id=channel.user_id,
                      sender_type="user", sender_id="dev-1", content_type="text", body="hi",
                      metadata={"kept": "before"}, created_at=None)


def _metadata(path: Path, sql: str, *args: object) -> dict:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        return json.loads(conn.execute(sql, args).fetchone()[0])


def test_writers_at_once_keep_every_field_of_a_message(tmp_path: Path, message: int) -> None:
    _at_once(lambda n: _sync_patch_metadata(tmp_path, message, {f"field_{n}": {"n": n}}))
    details = _metadata(tmp_path, "SELECT metadata FROM messages WHERE id = ?", message)
    assert {f"field_{n}" for n in range(WRITERS)} <= details.keys()
    assert details["field_3"] == {"n": 3} and details["kept"] == "before"


def test_a_patch_replaces_a_top_level_key_whole(tmp_path: Path, message: int) -> None:
    # As before the change: a key's value is replaced, never merged into
    _sync_patch_metadata(tmp_path, message, {"agent": {"status": "received", "current_step": "x"}})
    _sync_patch_metadata(tmp_path, message, {"agent": {"status": "failed"}, "odd key.with [marks]": [1, None]})
    details = _metadata(tmp_path, "SELECT metadata FROM messages WHERE id = ?", message)
    assert details["agent"] == {"status": "failed"} and details["odd key.with [marks]"] == [1, None]


@pytest.mark.parametrize("key", ['a "quoted" key', r"a back\slash"])
def test_a_key_no_json_path_can_name_is_refused_before_any_write(tmp_path: Path, message: int, key: str) -> None:
    # SQLite 3.45 (Simone) refuses an escaped quote in a JSON path that 3.50 (the PC) takes: refused on both alike
    with pytest.raises(ValueError, match="quote or a backslash"):
        _sync_patch_metadata(tmp_path, message, {"agent": {"status": "failed"}, key: 1})
    assert "agent" not in _metadata(tmp_path, "SELECT metadata FROM messages WHERE id = ?", message)


def test_details_that_arent_an_object_start_again_from_an_empty_one(tmp_path: Path, message: int) -> None:
    with sqlite3.connect(str(data_db_path(tmp_path))) as conn:
        conn.execute("UPDATE messages SET metadata = 'not json' WHERE id = ?", (message,))
    _sync_patch_metadata(tmp_path, message, {"a": 1})
    assert _metadata(tmp_path, "SELECT metadata FROM messages WHERE id = ?", message) == {"a": 1}


def test_writers_at_once_keep_every_field_of_an_attachment(tmp_path: Path, message: int) -> None:
    insert_attachment(tmp_path, message_pk=message, slot_index=0, content_type="audio", blob_id="b", media_type="a/m",
                      size=1, media_path="x", metadata={"source": "user_audio"})
    _at_once(lambda n: update_attachment_metadata(tmp_path, message_pk=message, slot_index=0,
                                                  metadata_patch={f"field_{n}": n}))
    details = _metadata(tmp_path, "SELECT metadata FROM message_attachments WHERE message_pk = ?", message)
    assert {f"field_{n}" for n in range(WRITERS)} <= details.keys() and details["source"] == "user_audio"


def test_parts_adding_steps_at_once_keep_every_step(tmp_path: Path) -> None:
    get_default_user_id(tmp_path)
    mind_records.record_event(tmp_path, mind_records.EventRecord(at=datetime.now(UTC), sending_id="s1", kind="k"))
    _at_once(lambda n: mind_records.add_step(tmp_path, "s1", {"part": f"p{n}"}))
    steps = _metadata(tmp_path, "SELECT steps FROM hub_events WHERE sending_id = ?", "s1")
    assert sorted(s["part"] for s in steps) == sorted(f"p{n}" for n in range(WRITERS))


def test_a_review_and_a_retry_at_once_keep_both_judgements(tmp_path: Path) -> None:
    get_default_user_id(tmp_path)
    mind_records.record_event(tmp_path, mind_records.EventRecord(at=datetime.now(UTC), sending_id="s1", kind="k"))
    _at_once(lambda n: mind_records.record_event(tmp_path, mind_records.EventRecord(
        at=datetime.now(UTC), sending_id="s1", kind="k", judgements=[{"n": n}])))
    judgements = _metadata(tmp_path, "SELECT judgements FROM hub_events WHERE sending_id = ?", "s1")
    assert sorted(j["n"] for j in judgements) == list(range(WRITERS))
