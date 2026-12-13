"""Hiro's chat thinks at high by default (Hiro Row 1 - Mind B, phase 15): at its model's own default, a reply did no
thinking and asked again a question the person had left unanswered."""

from __future__ import annotations

from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.model_factory import _anthropic_thinking_kwargs
from hirocli.domain.preferences import JOB_PRESETS
from hirocli.domain.preferences.jobs import preset_profile, restore_preset_tuning


def test_a_chat_profile_made_by_default_thinks_at_high_and_a_wakes_keeps_its_own() -> None:
    assert JOB_PRESETS["chat"].thinking == "high"
    profile = preset_profile("chat", "anthropic:claude-sonnet-5-5")
    assert profile.thinking == "high"
    # Restore default puts it back on a profile the owner changed
    assert restore_preset_tuning(profile.model_copy(update={"thinking": "low"})).thinking == "high"
    # The initiation turn has a preset of its own, and never chat's
    assert JOB_PRESETS["initiation"].thinking == "off" and JOB_PRESETS["initiation"].when_empty == "background"


def test_high_reaches_claude_as_adaptive_thinking_at_effort_high() -> None:
    spec = get_model_catalog().get_model("anthropic:claude-sonnet-5-5")
    assert spec is not None
    assert _anthropic_thinking_kwargs("high", spec) == {"thinking": {"type": "adaptive"}, "effort": "high"}
