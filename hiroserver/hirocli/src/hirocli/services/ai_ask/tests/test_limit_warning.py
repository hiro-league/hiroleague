"""The warning before an AI profile's daily limit (services/ai_ask/limit_warning.py): when it is said, and its words."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hirocli.domain.events import DomainEvent, DomainEventType
from hirocli.domain.preferences import AiProfile
from hirocli.domain.preferences.jobs import preset_profile
from hirocli.domain.tests.test_preferences import _fixture_workspace, _key, _patch_catalog, _with_profiles
from hirocli.services.ai_ask import gate, limit_warning, usage
from hirocli.services.ai_ask.limit_warning import warning_for, warnings_now
from hirocli.services.ai_usage.store import UsageCall

CHAT = {"label": "Hiro's chat", "model": "openai:gpt-test", "max_cost_day": 5.0, "fallback": "neon", "preset": "chat"}
NEON = {"label": "Neon", "model": "openai:gpt-other", "max_cost_day": 2.0}


@pytest.fixture
def said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[DomainEvent]:
    """What went on the bus, in a workspace whose key is set."""
    _fixture_workspace(tmp_path, monkeypatch)
    _patch_catalog(tmp_path, monkeypatch)
    _key(tmp_path)
    limit_warning.forget_said()
    usage.forget_meters()
    events: list[DomainEvent] = []
    monkeypatch.setattr(limit_warning, "get_domain_event_bus", lambda: SimpleNamespace(publish=events.append))
    return events


def _live(monkeypatch: pytest.MonkeyPatch, profiles: dict[str, Any]) -> None:
    from hirocli.runtime import preferences_runtime

    prefs = _with_profiles(profiles, llm__chat_profile="hiro-chat")
    monkeypatch.setattr(preferences_runtime, "preferences_runtime_for", lambda _path: SimpleNamespace(current=prefs))


def _spend(path: Path, cost: float, profile_id: str = "hiro-chat", kind: str = "ai") -> None:
    """One call the gate checks first, as every call is, then counts."""
    usage.meter_for(path).seen(kind, profile_id)
    gate.count(path, UsageCall(kind="question", source="hiro", use="chat", profile_id=profile_id, provider="openai",
                               model="gpt-test", billing="api", cost=cost), kind)


def test_hiros_chat_warns_unless_switched_off_and_no_other_profile_does(said) -> None:
    assert AiProfile.model_validate(CHAT).warn_near_limit
    assert not AiProfile.model_validate({**CHAT, "warn_near_limit": False}).warn_near_limit
    assert not AiProfile.model_validate(NEON).warn_near_limit
    assert preset_profile("chat", "openai:gpt-test").warn_near_limit  # onboarding's, and Restore default's


def test_it_is_said_once_when_the_limit_comes_close(tmp_path: Path, monkeypatch, said) -> None:
    _live(monkeypatch, {"hiro-chat": CHAT, "neon": NEON})
    _spend(tmp_path, 3.9)
    assert said == [] and warning_for(tmp_path, "hiro-chat") is None
    _spend(tmp_path, 0.2)
    _spend(tmp_path, 0.2)
    assert [(e.type, e.payload) for e in said] == [(DomainEventType.AI_LIMIT_CLOSE, {"profile_id": "hiro-chat"})]
    # Raised, then close again the same day: said again
    _live(monkeypatch, {"hiro-chat": {**CHAT, "max_cost_day": 10.0}, "neon": NEON})
    _spend(tmp_path, 1.0)
    assert len(said) == 1
    _spend(tmp_path, 3.0)
    assert len(said) == 2


def test_a_profile_with_the_option_off_is_never_said(tmp_path: Path, monkeypatch, said) -> None:
    _live(monkeypatch, {"hiro-chat": {**CHAT, "warn_near_limit": False}, "neon": NEON})
    _spend(tmp_path, 4.9)
    _spend(tmp_path, 1.9, "neon")
    assert said == [] and warnings_now(tmp_path) == []


def test_the_words_name_the_fallback_that_can_answer(tmp_path: Path, monkeypatch, said) -> None:
    profiles = {"hiro-chat": {**CHAT, "fallback": "plan"},
                "plan": {"label": "My plan", "model": "claude_code:sonnet", "fallback": "neon"}, "neon": NEON}
    _live(monkeypatch, profiles)
    _spend(tmp_path, 4.1)
    [close] = warnings_now(tmp_path)
    assert close.title == "Hiro's chat is close to its daily limit" and close.spending == "$4.10 of $5 used today"
    assert close.then == "Once it is used, it goes on with Neon until midnight."  # a plan tool can't run Hiro's chat
    _spend(tmp_path, 1.0)
    [used] = warnings_now(tmp_path)
    assert (used.title, used.then) == ("Hiro's chat has used its daily limit", "It goes on with Neon until midnight.")
    # The fallback is at its own limit too: nothing goes on
    _spend(tmp_path, 2.0, "neon")
    [stopped] = warnings_now(tmp_path)
    assert stopped.goes_on_with == "" and stopped.then == "It has stopped until midnight."


def test_a_profile_with_no_fallback_says_it_stops(tmp_path: Path, monkeypatch, said) -> None:
    _live(monkeypatch, {"hiro-chat": {**CHAT, "fallback": None}})
    _spend(tmp_path, 4.0)
    warning = warning_for(tmp_path, "hiro-chat")
    assert warning is not None and warning.then == "Once it is used, it stops until midnight."


def test_a_failure_never_loses_the_call_and_is_logged(tmp_path: Path, monkeypatch, said, caplog) -> None:
    caplog.set_level(logging.ERROR, logger="AI.LIMITS")
    _live(monkeypatch, {"hiro-chat": CHAT, "neon": NEON})

    def broken(_path: Path) -> Any:
        raise OSError("disk gone")

    monkeypatch.setattr(limit_warning, "_preferences", broken)
    _spend(tmp_path, 4.9)
    assert usage.meter_for(tmp_path).seen("ai", "hiro-chat").cost_today == 4.9
    [line] = [r for r in caplog.records if "close to its daily limit" in r.getMessage()]
    assert line.levelno == logging.ERROR and line.exc_info
