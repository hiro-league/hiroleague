"""The logs' preferences (``prefs.logs``; Ground B, phase 4): a new house leaves the words out, a house saved before the
setting existed keeps them, as it did."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hirocli.domain.preferences import WorkspacePreferences
from hirocli.domain.preferences.io import load_preferences
from hirocli.domain.preferences.models_logs import DEFAULT_FOLDER_LIMIT_MB, LEAST_FOLDER_LIMIT_MB


def test_a_new_house_leaves_the_words_out() -> None:
    logs = WorkspacePreferences().logs
    assert logs.keep_conversation_text is False
    assert logs.folder_limit_mb == DEFAULT_FOLDER_LIMIT_MB


def test_a_house_saved_before_the_setting_keeps_the_words(tmp_path: Path) -> None:
    saved = WorkspacePreferences().model_dump(mode="json")
    saved.pop("logs")
    (tmp_path / "preferences.json").write_text(json.dumps(saved), encoding="utf-8")
    assert load_preferences(tmp_path).logs.keep_conversation_text is True


def test_the_owners_choice_is_kept_once_saved(tmp_path: Path) -> None:
    saved = WorkspacePreferences().model_dump(mode="json")
    saved["logs"] = {"keep_conversation_text": False, "folder_limit_mb": 100}
    (tmp_path / "preferences.json").write_text(json.dumps(saved), encoding="utf-8")
    logs = load_preferences(tmp_path).logs
    assert logs.keep_conversation_text is False and logs.folder_limit_mb == 100


def test_a_new_house_file_starts_with_the_words_left_out(tmp_path: Path) -> None:
    assert load_preferences(tmp_path).logs.keep_conversation_text is False
    assert load_preferences(tmp_path).logs.keep_conversation_text is False  # the file it wrote holds the choice


def test_the_limit_has_a_floor() -> None:
    with pytest.raises(ValidationError):
        WorkspacePreferences.model_validate({"logs": {"folder_limit_mb": LEAST_FOLDER_LIMIT_MB - 1}})
