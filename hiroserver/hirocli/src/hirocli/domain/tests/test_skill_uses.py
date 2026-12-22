"""The skills' record of uses (the harness plan, phase 1): domain/skill_uses.py.

- A reply opens the uses it read and ends those it left, together; a use of a skill already in use is not opened twice.
- A use is one person's, with one character, in one chat; clearing a person's memories removes theirs and nobody
  else's, and a deleted chat keeps them.
- What a use's line says is short and one line.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hiro_commons.sqlite import opened

from hirocli.domain import skill_records, skill_uses
from hirocli.domain.conversation_channel import create_channel, delete_channel
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.message_store import _sync_save
from hirocli.domain.skill_uses import MOST_STANDS, Leave

AT = "2026-12-10T18:00:00+00:00"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _chat(ws: Path, name: str, *messages: str) -> int:
    chat = int(create_channel(ws, name=name, character_id="hiro").id)
    for message_id in messages:
        _sync_save(ws, external_id=message_id, channel_id=chat, user_id=None, sender_type="user", sender_id="x",
                   content_type="text", body="hello", metadata=None, created_at=AT)
    return chat


def _reply(ws: Path, message_id: str, read: tuple[str, ...] = (), left: dict[str, Leave] | None = None) -> bool:
    return skill_uses.write_reply(ws, character_id="hiro", message_id=message_id, read=read, left=left or {})


def test_a_reply_opens_what_it_read_and_ends_what_it_left(ws: Path) -> None:
    chat = _chat(ws, "Kitchen", "m-1", "m-2")
    assert _reply(ws, "m-1", ("about_you", "media"))
    assert _reply(ws, "m-1", ("about_you", "media"))  # written again, nothing changes
    assert _reply(ws, "m-2", ("media",), {"about_you": Leave("nothing_left", "All  is\n said. " + "x" * 900)})
    about, media = skill_uses.of_person(ws, get_default_user_id(ws), "hiro")
    assert (about.began, about.open, about.how, about.why, about.ended_in) == (AT, False, "left", "nothing_left", "m-2")
    assert about.stands.startswith("All is said. xxx") and len(about.stands) == MOST_STANDS
    assert (media.read_at, media.open) == ("m-1", True)
    assert skill_uses.open_in(ws, chat) == [media]


def test_a_reply_to_a_message_that_is_gone_writes_nothing(ws: Path) -> None:
    assert not _reply(ws, "m-1", ("about_you",))
    assert skill_uses.of_person(ws, get_default_user_id(ws), "hiro") == []


def test_the_uses_that_touch_a_stretch_of_a_chat_and_where_they_stand(ws: Path) -> None:
    chat, me = _chat(ws, "Kitchen", "m-1"), get_default_user_id(ws)
    _reply(ws, "m-1", ("about_you",))
    [use] = skill_uses.touching(ws, chat, "hiro", AT, AT)
    assert skill_uses.touching(ws, chat, "hiro", "2026-12-01", "2026-12-02") == []  # it began later
    assert skill_uses.touching(ws, chat, "mira", AT, AT) == []
    with opened(str(data_db_path(ws))) as conn:
        assert skill_uses.stands_in(conn, me, "hiro", use.id, "his work") == "about_you"
        assert skill_uses.stands_in(conn, me + 1, "hiro", use.id, "another person's") is None
        conn.commit()
    assert skill_uses.open_in(ws, chat)[0].stands == "his work"


def test_a_deleted_chat_keeps_its_uses_ended_and_clearing_the_person_removes_theirs(ws: Path) -> None:
    chat, me = _chat(ws, "Kitchen", "m-1"), get_default_user_id(ws)
    _chat(ws, "Second", "o-1")
    _reply(ws, "m-1", ("about_you",))
    _reply(ws, "o-1", ("about_you",))  # the same skill in another chat is a use of its own
    delete_channel(ws, chat)
    assert [(u.read_at, u.how) for u in skill_uses.of_person(ws, me, "hiro")] == [("m-1", "quiet"), ("o-1", "")]
    skill_records.clear(ws, me, "mira")
    assert len(skill_uses.of_person(ws, me, "hiro")) == 2
    skill_records.clear(ws, me)
    assert skill_uses.of_person(ws, me, "hiro") == []
