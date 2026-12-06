"""Characters, their photo and the master key saved safely, and the core's folders closed to other accounts
(Ground B): a power cut in the middle of a save left a torn file, and a torn Hiro character file stopped the core in a
loop; the old photo was deleted before the new one was written; the key was written readable, then chmodded."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hiro_commons import files
from hiro_commons.constants.storage import DEFAULT_CHARACTER_ID

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain import workspace
from hirocli.domain.character import (
    CHARACTER_JSON_NAME,
    character_dir,
    load_character_from_disk,
    replace_character_photo,
    save_character_to_disk,
    seed_default_characters,
)
from hirocli.domain.crypto import load_or_create_master_key
from hirocli.domain.workspace_layout import master_key_path

POSIX = pytest.mark.skipif(os.name != "posix", reason="file modes: Linux and the Mac")


def test_a_character_save_keeps_the_file_saved_before(tmp_path: Path) -> None:
    seed_default_characters(tmp_path)
    hiro = load_character_from_disk(tmp_path, DEFAULT_CHARACTER_ID)
    hiro.description = "Edited once"
    save_character_to_disk(tmp_path, hiro)
    saved = character_dir(tmp_path, DEFAULT_CHARACTER_ID) / CHARACTER_JSON_NAME
    assert files.kept_copy(saved).is_file()
    assert load_character_from_disk(tmp_path, DEFAULT_CHARACTER_ID).description == "Edited once"


def test_a_torn_hiro_file_no_longer_stops_the_start(tmp_path: Path) -> None:
    seed_default_characters(tmp_path)
    torn = character_dir(tmp_path, DEFAULT_CHARACTER_ID) / CHARACTER_JSON_NAME
    torn.write_text('{"id": "hiro", "na', encoding="utf-8")
    seed_default_characters(tmp_path)  # what every start runs: seeded once, so it reads no file
    with pytest.raises(files.BrokenFileError, match="can't be read"):
        load_character_from_disk(tmp_path, DEFAULT_CHARACTER_ID)


def test_a_new_photo_is_written_before_the_old_one_goes(tmp_path: Path) -> None:
    seed_default_characters(tmp_path)
    new = tmp_path / "new.jpg"
    new.write_bytes(b"jpeg bytes")
    assert replace_character_photo(tmp_path, DEFAULT_CHARACTER_ID, new) == "photo.jpg"
    photos = sorted(p.name for p in character_dir(tmp_path, DEFAULT_CHARACTER_ID).glob("photo.*"))
    assert photos == ["photo.jpg"]
    assert (character_dir(tmp_path, DEFAULT_CHARACTER_ID) / "photo.jpg").read_bytes() == b"jpeg bytes"


def test_the_master_key_is_saved_with_no_copy(tmp_path: Path) -> None:
    load_or_create_master_key(tmp_path)
    key = master_key_path(tmp_path)
    assert key.is_file() and not files.kept_copy(key).exists()


@POSIX
def test_the_master_key_is_its_owners_alone(tmp_path: Path) -> None:
    load_or_create_master_key(tmp_path)
    assert (master_key_path(tmp_path).stat().st_mode & 0o777) == 0o600


@POSIX
def test_the_data_folder_and_the_workspace_are_closed_to_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "hiro"
    monkeypatch.setenv(ENV_DATA_DIR, str(data))
    entry, _ = workspace.create_workspace("home")
    assert (Path(entry.path).stat().st_mode & 0o777) == 0o700
    data.chmod(0o755)
    Path(entry.path).chmod(0o755)
    workspace.close_core_folders(Path(entry.path))  # what every start runs
    assert (data.stat().st_mode & 0o777) == 0o700
    assert (Path(entry.path).stat().st_mode & 0o777) == 0o700
