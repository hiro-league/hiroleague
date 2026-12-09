"""Skill records (Hiro Row 1 - Mind B): domain/skill_records.py.

- A thing a skill started is one open entry: started twice, it is kept once, however it is spaced or cased.
- An entry ends once, with how it ended; ending it again, or one that isn't there, is refused in words.
- Entries are kept per person and character; clearing a person's removes theirs and nobody else's.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from hiro_commons.sqlite import opened

from hirocli.domain import skill_records
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.skill_records import SkillRecordError


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _another_user(ws: Path, name: str) -> int:
    with opened(data_db_path(ws)) as conn:
        user_id = conn.execute("INSERT INTO users (name, created_at) VALUES (?, '')", (name,)).lastrowid
        conn.commit()
    return int(user_id)


def test_a_thing_started_twice_is_kept_once_while_it_is_open(ws: Path) -> None:
    me = get_default_user_id(ws)
    first = skill_records.start(ws, me, "hiro", "about_you", "his age", at=datetime(2026, 12, 3, 9, 0, tzinfo=UTC))
    again = skill_records.start(ws, me, "hiro", "about_you", "  His   AGE ")
    assert again == first and first.open and first.started_at.startswith("2026-12-03T09:00")
    assert [e.what for e in skill_records.entries(ws, me, "hiro", "about_you")] == ["his age"]


def test_an_entry_ends_once_with_how_it_ended(ws: Path) -> None:
    me = get_default_user_id(ws)
    asked = skill_records.start(ws, me, "hiro", "about_you", "his age")
    ended = skill_records.end(ws, asked.id, "refused", at=datetime(2026, 12, 4, 8, 0, tzinfo=UTC))
    assert (ended.ended, ended.open, ended.ended_at[:10]) == ("refused", False, "2026-12-04")
    with pytest.raises(SkillRecordError, match="has ended already"):
        skill_records.end(ws, asked.id, "answered")
    with pytest.raises(SkillRecordError, match="No skill entry 999"):
        skill_records.end(ws, 999, "answered")
    # ended, the same thing may be started again: only an open entry is unique
    assert skill_records.start(ws, me, "hiro", "about_you", "his age").id != asked.id


def test_an_entry_needs_its_skill_what_it_did_and_how_it_ended(ws: Path) -> None:
    me = get_default_user_id(ws)
    with pytest.raises(SkillRecordError):
        skill_records.start(ws, me, "hiro", "about_you", "   ")
    with pytest.raises(SkillRecordError):
        skill_records.end(ws, skill_records.start(ws, me, "hiro", "about_you", "his age").id, " ")


def test_entries_are_kept_per_person_and_character_and_cleared_with_the_persons(ws: Path) -> None:
    me, kid = get_default_user_id(ws), _another_user(ws, "Joe")
    skill_records.start(ws, me, "hiro", "about_you", "his age")
    skill_records.end(ws, skill_records.start(ws, me, "hiro", "about_you", "his work").id, "answered")
    skill_records.start(ws, me, "mira", "about_you", "his age")
    skill_records.start(ws, kid, "hiro", "about_you", "his school")
    assert [e.what for e in skill_records.entries(ws, me, "hiro")] == ["his age", "his work"]
    assert [e.what for e in skill_records.entries(ws, me, "hiro", "about_you", open_only=True)] == ["his age"]
    assert skill_records.entries(ws, me, "hiro", "another_skill") == []
    assert skill_records.clear(ws, me, "mira") == 1
    assert skill_records.clear(ws, me) == 2
    assert skill_records.entries(ws, me, "hiro") == []
    assert [e.what for e in skill_records.entries(ws, kid, "hiro")] == ["his school"]
