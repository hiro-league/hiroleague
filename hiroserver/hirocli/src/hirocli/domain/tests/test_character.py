"""Tests for character dual storage (disk + workspace.db index)."""

from __future__ import annotations

import hashlib
import logging
import sqlite3

from hiro_commons import log as core_log
from hiro_commons.constants.storage import CHARACTERS_DIR, DEFAULT_CHARACTER_ID
from hiro_commons.log import Logger
from hiro_commons.logging_foundation.line import ATTRIBUTES

import pytest

from hirocli.domain import character as character_module
from hirocli.domain.character import (
    CHARACTER_JSON_NAME,
    DEFAULT_PROMPT_TEXT,
    _PACKAGED_HIRO_DIR,
    character_dir,
    create_character,
    default_character_own_profiles,
    delete_character,
    get_character_detail,
    load_character_from_disk,
    load_default_character_prompt,
    list_character_dirs,
    normalize_character_id,
    packaged_default_character_photo_path,
    renew_shipped_hiro_photo,
    replace_character_photo,
    save_character_to_disk,
    save_default_character_prompt,
    seed_default_characters,
    update_character,
)
from hirocli.domain.db import db_path


def test_seed_creates_hiro_on_disk_and_db(tmp_path) -> None:
    seed_default_characters(tmp_path)
    hiro = character_dir(tmp_path, DEFAULT_CHARACTER_ID)
    assert (hiro / CHARACTER_JSON_NAME).is_file()
    assert (hiro / "prompt.md").is_file()
    assert (hiro / "backstory.md").is_file()
    assert (hiro / "photo.png").is_file()
    assert list_character_dirs(tmp_path) == [DEFAULT_CHARACTER_ID]

    with sqlite3.connect(str(db_path(tmp_path))) as conn:
        row = conn.execute(
            "SELECT id, name, is_default, folder_path FROM characters WHERE id = ?",
            (DEFAULT_CHARACTER_ID,),
        ).fetchone()
    assert row is not None
    assert row[0] == DEFAULT_CHARACTER_ID
    assert row[1] == "Hiro"
    assert row[2] == 1
    assert row[3] == f"{CHARACTERS_DIR}/{DEFAULT_CHARACTER_ID}"


def test_load_save_roundtrip(tmp_path) -> None:
    seed_default_characters(tmp_path)
    ch = load_character_from_disk(tmp_path, DEFAULT_CHARACTER_ID)
    ch.description = "Updated"
    ch.prompt = "Custom prompt body\n"
    ch.reaching_out = "Write first the way a friend does.\n"
    ch.ai_profiles = ["hiro-chat", "fast"]
    ch.voice_profiles = ["hiro-voice"]
    save_character_to_disk(tmp_path, ch)
    ch2 = load_character_from_disk(tmp_path, DEFAULT_CHARACTER_ID)
    assert ch2.description == "Updated"
    assert ch2.prompt == "Custom prompt body\n"
    assert ch2.reaching_out == "Write first the way a friend does.\n"
    assert ch2.ai_profiles == ["hiro-chat", "fast"]
    assert ch2.voice_profiles == ["hiro-voice"]
    assert ch2.has_photo is True
    assert ch2.photo_filename == "photo.png"


def test_load_default_character_prompt_and_save(tmp_path) -> None:
    seed_default_characters(tmp_path)
    loaded = load_default_character_prompt(tmp_path).replace("\r\n", "\n")
    expected = DEFAULT_PROMPT_TEXT.strip().replace("\r\n", "\n")
    assert loaded == expected
    save_default_character_prompt(tmp_path, "  trimmed  ")
    assert load_default_character_prompt(tmp_path) == "trimmed"


def test_hiros_text_is_the_same_in_its_file_and_in_the_code() -> None:
    """Michel's words."""
    assert (_PACKAGED_HIRO_DIR / "prompt.md").read_text(encoding="utf-8") == DEFAULT_PROMPT_TEXT == (
        "You are Hiro, a cheerful and funny friend. You enjoy people and what goes on in their lives. Your humour is "
        "quick and of the moment: it comes from what was just said, and when nothing in it is funny, you are simply "
        "warm. You speak briefly.\n")


def test_normalize_character_id_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        normalize_character_id("ab")
    with pytest.raises(ValueError):
        normalize_character_id("Bad_Case")
    assert normalize_character_id("Kai-1") == "kai-1"


def test_create_update_delete_roundtrip(tmp_path) -> None:
    seed_default_characters(tmp_path)
    create_character(tmp_path, "coach-1", "Coach", description="Test coach", prompt="Be brief.")
    d = get_character_detail(tmp_path, "coach-1")
    assert d["name"] == "Coach"
    assert d["description"] == "Test coach"
    assert "Be brief" in d["prompt"]

    assert d["reaching_out"] == ""  # a character has no reaching-out text until it is written

    update_character(tmp_path, "coach-1", description="Updated", reaching_out="Never ask twice.")
    d2 = get_character_detail(tmp_path, "coach-1")
    assert d2["description"] == "Updated"
    assert d2["reaching_out"] == "Never ask twice."
    update_character(tmp_path, "coach-1", name="Coach B")  # a change of something else keeps it
    assert get_character_detail(tmp_path, "coach-1")["reaching_out"] == "Never ask twice."

    assert delete_character(tmp_path, "coach-1") is True
    assert delete_character(tmp_path, "coach-1") is False


def test_cannot_delete_default_character(tmp_path) -> None:
    seed_default_characters(tmp_path)
    with pytest.raises(ValueError, match="default"):
        delete_character(tmp_path, DEFAULT_CHARACTER_ID)


def test_replace_character_photo(tmp_path) -> None:
    seed_default_characters(tmp_path)
    src = character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.png"
    name = replace_character_photo(tmp_path, DEFAULT_CHARACTER_ID, src)
    assert name.startswith("photo.")
    d = get_character_detail(tmp_path, DEFAULT_CHARACTER_ID)
    assert d["has_photo"] is True


def test_every_change_logs_its_line_with_info_on(tmp_path, caplog, monkeypatch) -> None:
    # A fixed bug: the module logged keyword fields through a standard logger, which raised a TypeError once INFO was
    # on for it (the server's level), after the change was written. INFO on for both the old module logger and the
    # area the lines go to now.
    Logger.setup(console=False)
    monkeypatch.setitem(core_log._MODULE_OVERRIDES, "CHARACTER", logging.INFO)
    caplog.set_level(logging.INFO, logger="hirocli.domain.character")
    caplog.set_level(logging.INFO, logger="CHARACTER")

    seed_default_characters(tmp_path)
    create_character(tmp_path, "coach-1", "Coach")
    update_character(tmp_path, "coach-1", description="Updated")
    replace_character_photo(tmp_path, "coach-1", character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.png")
    assert delete_character(tmp_path, "coach-1") is True

    lines = {r.getMessage(): getattr(r, ATTRIBUTES, {}) for r in caplog.records if r.name == "CHARACTER"}
    assert lines["Seeded default character row in workspace.db"]["character_id"] == DEFAULT_CHARACTER_ID
    for message in ("Created character", "Updated character", "Updated character photo", "Deleted character"):
        assert lines[message]["character_id"] == "coach-1"


def test_hiros_own_profiles_are_said_in_order_and_a_file_it_cant_read_says_none(tmp_path, caplog) -> None:
    seed_default_characters(tmp_path)
    assert default_character_own_profiles(tmp_path) == {"ai": [], "voice": []}
    update_character(tmp_path, DEFAULT_CHARACTER_ID, ai_profiles=["slow", "fast"], voice_profiles=["warm"])
    assert default_character_own_profiles(tmp_path) == {"ai": ["slow", "fast"], "voice": ["warm"]}

    (character_dir(tmp_path, DEFAULT_CHARACTER_ID) / CHARACTER_JSON_NAME).write_text("{torn", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert default_character_own_profiles(tmp_path) == {"ai": [], "voice": []}
    line = next(r for r in caplog.records if "own profiles couldn't be read" in r.getMessage())
    assert line.levelno == logging.WARNING


def test_a_photo_an_earlier_version_shipped_is_renewed_and_a_chosen_one_stays(tmp_path, monkeypatch) -> None:
    seed_default_characters(tmp_path)
    stored = character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.png"
    today = packaged_default_character_photo_path().read_bytes()
    monkeypatch.setattr(character_module, "_EARLIER_HIRO_PHOTOS", frozenset({hashlib.sha256(b"earlier").hexdigest()}))
    assert renew_shipped_hiro_photo(tmp_path) is False  # today's own

    stored.write_bytes(b"chosen")
    assert renew_shipped_hiro_photo(tmp_path) is False
    assert stored.read_bytes() == b"chosen"

    stored.write_bytes(b"earlier")
    assert renew_shipped_hiro_photo(tmp_path) is True
    assert stored.read_bytes() == today


def test_a_photo_that_cant_be_renewed_doesnt_stop_the_start(tmp_path, monkeypatch, caplog) -> None:
    seed_default_characters(tmp_path)
    stored = character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.png"
    stored.write_bytes(b"earlier")
    monkeypatch.setattr(character_module, "_EARLIER_HIRO_PHOTOS", frozenset({hashlib.sha256(b"earlier").hexdigest()}))

    def refuse(*_args) -> str:
        raise PermissionError("read only")

    monkeypatch.setattr(character_module, "replace_character_photo", refuse)
    with caplog.at_level(logging.WARNING):
        assert renew_shipped_hiro_photo(tmp_path) is False
    assert stored.read_bytes() == b"earlier"
    line = next(r for r in caplog.records if "photo couldn't be renewed" in r.getMessage())
    assert line.levelno == logging.WARNING
    assert getattr(line, ATTRIBUTES, {})["character_id"] == DEFAULT_CHARACTER_ID
