"""Files saved safely (``hiro_commons.files``): a save cut in the middle leaves the old file whole."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from hiro_commons import files


def test_a_save_swaps_in_the_new_file_and_keeps_the_previous_one(tmp_path: Path) -> None:
    path = tmp_path / "settings" / "preferences.json"
    files.write_text(path, '{"v": 1}')
    assert path.read_text(encoding="utf-8") == '{"v": 1}'
    assert not files.kept_copy(path).exists()  # nothing was there before

    files.write_text(path, '{"v": 2}')
    assert path.read_text(encoding="utf-8") == '{"v": 2}'
    assert files.kept_copy(path).read_text(encoding="utf-8") == '{"v": 1}'
    assert sorted(p.name for p in path.parent.iterdir()) == ["preferences.json", "preferences.json.bak"]  # no temp


def test_a_save_cut_in_the_middle_leaves_the_old_file_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "preferences.json"
    files.write_text(path, '{"v": 1}')

    def power_cut(src: object, dst: object) -> None:  # the new file is written; the swap never happens
        raise OSError("power cut")

    monkeypatch.setattr(files.os, "replace", power_cut)
    with pytest.raises(OSError, match="power cut"):
        files.write_text(path, '{"v": 2, "half": ')

    assert path.read_text(encoding="utf-8") == '{"v": 1}'
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]  # the half-written file is cleaned up


def test_no_kept_copy_when_asked_for_none(tmp_path: Path) -> None:
    path = tmp_path / "found_keys.json"
    files.write_text(path, "[1]", keep_previous=False)
    files.write_text(path, "[2]", keep_previous=False)
    assert path.read_text(encoding="utf-8") == "[2]"
    assert not files.kept_copy(path).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_permissions_are_kept_or_set(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    os.chmod(path, 0o640)
    files.write_text(path, '{"a": 1}')
    assert path.stat().st_mode & 0o777 == 0o640
    secret = tmp_path / "found_keys.json"
    files.write_text(secret, "[]", keep_previous=False, mode=0o600)
    assert secret.stat().st_mode & 0o777 == 0o600


def test_a_file_held_open_on_windows_is_swapped_once_it_is_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "preferences.json"
    files.write_text(path, "old")
    real_replace = os.replace
    tries: list[int] = []

    def busy_twice(src: str, dst: str) -> None:
        tries.append(1)
        if len(tries) <= 2:
            raise PermissionError("held open by another program")
        real_replace(src, dst)

    monkeypatch.setattr(files.sys, "platform", "win32")
    monkeypatch.setattr(files, "_REPLACE_WAIT_S", 0.0)
    monkeypatch.setattr(files.os, "replace", busy_twice)
    files.write_text(path, "new")
    assert path.read_text(encoding="utf-8") == "new"


def test_a_broken_file_names_itself_and_its_kept_copy(tmp_path: Path) -> None:
    path = tmp_path / "preferences.json"
    files.write_text(path, "{}")
    files.write_text(path, "{")
    error = files.BrokenFileError(path, "Invalid JSON")
    assert isinstance(error, ValueError)
    assert str(path) in str(error) and "Invalid JSON" in str(error)
    assert str(files.kept_copy(path)) in str(error)
