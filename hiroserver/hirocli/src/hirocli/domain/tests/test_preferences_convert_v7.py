"""The one-time preferences v6 → v7 conversion: every profile has a daily limit (``convert_v7``, Ground B phase 5).

A profile with no limit stopped nothing. An upgrade gives each one the default, or twice its busiest day of the last
month when that is more, so nothing that runs today stops the day the house upgrades.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hirocli.domain.preferences import load_preferences, preferences_file
from hirocli.domain.preferences.convert_v7 import busiest_days, convert_preferences_v6_to_v7, starting_limit
from hirocli.services.ai_usage.store import UsageCall, record_strict

GEMINI = "google:gemini-3.8-flash"

V6 = {
    "version": 6,
    "ai": {
        "profiles": {
            "chat": {"label": "Chat", "model": GEMINI},
            "kept": {"label": "Kept", "model": GEMINI, "max_cost_day": 3.5},
            "claude": {"label": "Claude", "model": "claude_code:sonnet", "max_per_hour": 30},
        },
    },
    "voice": {"profiles": {"hiro": {"label": "Hiro", "model": "google:gemini-3.8-flash-tts", "voice": "kore"}}},
}


def _spent(ws: Path, *, kind: str = "question", profile: str, provider: str = "google", billing: str = "api",
           cost: float = 0.0, estimate: float = 0.0, days_ago: int = 0) -> None:
    record_strict(
        ws,
        UsageCall(kind=kind, source="home", profile_id=profile, provider=provider, model="m", billing=billing,
                  cost=cost, estimate=estimate),
        now=datetime.now(UTC) - timedelta(days=days_ago),
    )


def test_a_new_profile_starts_at_the_default_and_a_busy_one_at_twice_its_busiest_day() -> None:
    assert starting_limit(0.0) == 1.0
    assert starting_limit(0.3) == 1.0  # twice is still under the default
    assert starting_limit(2.6) == 6.0  # 5.2, rounded up to a whole dollar


def test_a_plan_call_counts_at_its_plans_price_and_an_old_day_is_left_out(tmp_path: Path) -> None:
    _spent(tmp_path, profile="claude", provider="claude_code", billing="plan", estimate=119.0, days_ago=1)
    _spent(tmp_path, profile="chat", cost=0.4)
    _spent(tmp_path, profile="chat", cost=0.3)
    _spent(tmp_path, profile="chat", cost=9.0, days_ago=40)  # older than the month looked at
    _spent(tmp_path, kind="transcription", profile="", provider="openai", cost=0.2)

    busiest = busiest_days(tmp_path, {"claude_code": 200 / 9000})

    assert busiest[("ai", "claude")] == pytest.approx(119.0 * 200 / 9000)
    assert busiest[("ai", "chat")] == pytest.approx(0.7)
    assert busiest[("listen", "listen")] == pytest.approx(0.2)


def test_an_upgrade_sets_every_missing_limit_and_keeps_the_ones_set(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    _spent(ws, profile="claude", provider="claude_code", billing="plan", estimate=119.0)
    preferences_file(ws).write_text(json.dumps(V6), encoding="utf-8")

    prefs = load_preferences(ws)

    assert prefs.version == 7
    assert prefs.ai.profiles["chat"].max_cost_day == 1.0
    assert prefs.ai.profiles["kept"].max_cost_day == 3.5
    assert prefs.ai.profiles["claude"].max_cost_day == 6.0  # $2.64 at the plan's price, twice, rounded up
    assert prefs.voice.profiles["hiro"].max_cost_day == 1.0
    assert prefs.image_profiles["image_playground"].max_cost_day == 1.0
    assert prefs.llm.stt_max_cost_day == 1.0
    saved = json.loads(preferences_file(ws).read_text(encoding="utf-8"))
    assert saved["version"] == 7 and saved["ai"]["profiles"]["claude"]["max_cost_day"] == 6.0


def test_a_workspace_with_no_database_gets_the_default_and_the_input_is_not_changed(tmp_path: Path) -> None:
    before = json.dumps(V6, sort_keys=True)
    out, summary = convert_preferences_v6_to_v7(tmp_path, V6)
    assert json.dumps(V6, sort_keys=True) == before
    assert out["ai"]["profiles"]["claude"]["max_cost_day"] == 1.0
    assert "kept" not in str(summary.limits)  # a limit already set isn't touched
    assert summary.line().startswith("4 daily limit(s) set")  # chat, claude, the voice, speech to text
