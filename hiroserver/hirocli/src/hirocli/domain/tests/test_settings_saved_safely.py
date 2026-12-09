"""Settings saved safely (Row 1 Ground, "The small fixes"): the settings, the list of workspaces, the index of stored
keys and the config are saved by writing a new file and swapping it in, the previous one kept; a broken file is an
error that is shown, never a silent reset to empty (``hiro_commons.files``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hiro_commons import files
from hirocli.constants import ENV_DATA_DIR
from hirocli.domain import workspace
from hirocli.domain.config import Config, load_config, save_config, workspace_config_file
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.preferences import WorkspacePreferences, load_preferences, preferences_file, save_preferences

TORN = '{"version": 5, "llm": {"chat_pro'  # what a save cut in the middle used to leave


def test_a_settings_save_cut_in_the_middle_leaves_the_old_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs = WorkspacePreferences()
    save_preferences(tmp_path, prefs)
    before = preferences_file(tmp_path).read_text(encoding="utf-8")

    def power_cut(src: object, dst: object) -> None:
        raise OSError("power cut")

    monkeypatch.setattr(files.os, "replace", power_cut)
    changed = prefs.model_copy(deep=True)
    changed.voice.clip_cache_mb = 7
    with pytest.raises(OSError):
        save_preferences(tmp_path, changed)
    monkeypatch.undo()

    assert preferences_file(tmp_path).read_text(encoding="utf-8") == before
    assert load_preferences(tmp_path).voice.clip_cache_mb == prefs.voice.clip_cache_mb


def test_each_save_keeps_the_previous_settings(tmp_path: Path) -> None:
    first = WorkspacePreferences()
    save_preferences(tmp_path, first)
    second = first.model_copy(deep=True)
    second.voice.clip_cache_mb = 7
    save_preferences(tmp_path, second)
    kept = json.loads(files.kept_copy(preferences_file(tmp_path)).read_text(encoding="utf-8"))
    assert kept["voice"]["clip_cache_mb"] == first.voice.clip_cache_mb


def test_broken_settings_are_an_error_and_the_file_is_left_alone(tmp_path: Path) -> None:
    save_preferences(tmp_path, WorkspacePreferences())
    save_preferences(tmp_path, WorkspacePreferences())  # the second save keeps the first as preferences.json.bak
    preferences_file(tmp_path).write_text(TORN, encoding="utf-8")
    with pytest.raises(files.BrokenFileError, match="preferences.json can't be read") as caught:
        load_preferences(tmp_path)
    assert "preferences.json.bak" in str(caught.value)
    assert preferences_file(tmp_path).read_text(encoding="utf-8") == TORN  # never reset, never replaced by the copy


def test_a_broken_workspace_list_is_an_error_never_an_empty_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # An empty list used to make a new workspace with a new id, which orphans every stored key.
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    registry = workspace.WorkspaceRegistry()
    workspace.save_registry(registry)
    workspace.save_registry(registry)
    workspace.registry_path().write_text('{"workspaces": {"a', encoding="utf-8")
    with pytest.raises(workspace.WorkspaceError, match="can't be read"):
        workspace.load_registry()
    assert files.kept_copy(workspace.registry_path()).exists()


def test_a_broken_index_of_stored_keys_is_an_error_never_an_empty_one(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path, "wid", _test_secrets={})
    store.set_api_key("openai", "sk-test")
    store.providers_file().write_text('{"providers": [{"provider_id": "op', encoding="utf-8")
    with pytest.raises(files.BrokenFileError, match="credentials_index.json can't be read"):
        CredentialStore(tmp_path, "wid", _test_secrets={})


def test_a_broken_config_names_its_file(tmp_path: Path) -> None:
    save_config(tmp_path, Config())
    save_config(tmp_path, Config())
    workspace_config_file(tmp_path).write_text('{"http_port": ', encoding="utf-8")
    with pytest.raises(files.BrokenFileError, match="config.json can't be read"):
        load_config(tmp_path)
    assert files.kept_copy(workspace_config_file(tmp_path)).exists()


def test_reading_a_workspaces_config_and_state_creates_nothing(tmp_path: Path) -> None:
    # Ground B: the admin's workspace list and `hiro status` made a workspace's folder again after hiro-work set it
    # aside, and the data copy stopped on "file exists". Only a save makes the folder.
    from hirocli.domain.config import load_state, save_state

    gone = tmp_path / "set-aside"
    load_config(gone)
    load_state(gone)
    assert not gone.exists()
    save_state(gone, load_state(gone))
    save_config(gone, load_config(gone))
    assert workspace_config_file(gone).is_file()
