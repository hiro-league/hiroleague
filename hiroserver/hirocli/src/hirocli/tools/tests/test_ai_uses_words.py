"""`hiro ai uses set` with a profile that doesn't exist answers in words, not pydantic's whole dump (the runtime's
write validates through domain/preferences' validated_preferences)."""

from __future__ import annotations

from pathlib import Path

import pytest

from hirocli.domain.preferences import save_preferences
from hirocli.domain.preferences.models import WorkspacePreferences
from hirocli.tools import ai as ai_tools
from hirocli.tools.ai import AiUsesSetTool


def test_a_wrong_profile_name_is_refused_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_tools, "_workspace", lambda workspace: ("w", tmp_path))
    save_preferences(tmp_path, WorkspacePreferences())
    with pytest.raises(ValueError) as refused:
        AiUsesSetTool().execute(key="home:ask", profile_id="nope")
    assert str(refused.value) == "AI use 'home:ask' points at an unknown profile 'nope'"
