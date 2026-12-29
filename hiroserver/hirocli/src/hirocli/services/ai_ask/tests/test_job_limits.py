"""An AI profile's limits hold for Hiro's own jobs as for an app's asks (the plan "Hiro Row 1 - Ground", phase 1).

A profile at its limit is passed over for its fallback; a job whose every profile is at its limit stops and says
why; a profile with no limit set runs the job as before, and its usage isn't even read. Each job's calls are counted
under the profile that answered them, so its limit sees them.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES

from hirocli.domain.preferences import resolve_character_llm, resolve_job_model
from hirocli.domain.preferences.jobs import job_profile_chain
from hirocli.domain.tests.test_preferences import _fixture_workspace, _key, _patch_catalog, _with_profiles
from hirocli.services.ai_ask import usage as usage_mod
from hirocli.services.ai_ask.usage import JobLimits
from hirocli.services.ai_ask import gate
from hirocli.services.ai_usage.store import UsageCall, record_strict

PROFILES = {
    "main": {"label": "Main", "model": "openai:gpt-test", "max_cost_day": 1.0, "fallback": "spare"},
    "spare": {"label": "Spare", "model": "openai:gpt-other", "max_cost_day": 5.0},
}


@pytest.fixture(autouse=True)
def _fresh_limit_notes():
    # The "passed over" notes are said once per (workspace, job, profile): each test starts with none.
    usage_mod._PASSED_OVER.clear()
    yield
    usage_mod._PASSED_OVER.clear()


def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fixture_workspace(tmp_path, monkeypatch)
    _patch_catalog(tmp_path, monkeypatch)
    _key(tmp_path)


def _spent(tmp_path: Path, profile_id: str, cost: float) -> None:
    record_strict(
        tmp_path,
        UsageCall(kind="question", source="hiro", use="memory", profile_id=profile_id, provider="openai",
                  model="gpt-test", billing="api", cost=cost),
    )
    # Written behind the meter's back (as another process would): the meter reads it again now, not in 30 s.
    usage_mod.forget_meters()


def _lines(caplog: pytest.LogCaptureFixture, words: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "AI.LIMITS" and words in r.getMessage()]


def test_a_profile_at_its_limit_is_passed_over_for_its_fallback(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AI.LIMITS")
    _workspace(tmp_path, monkeypatch)
    prefs = _with_profiles(PROFILES, memory__retrieval__profile="main")
    _spent(tmp_path, "main", 1.5)

    limits = JobLimits(tmp_path, "memory")
    resolved = resolve_job_model(prefs, tmp_path, "memory", limits=limits)

    assert resolved is not None and resolved.profile_id == "spare"
    assert limits.stopped and "Main: its $1 for today is used" in limits.words()
    line = _lines(caplog, "Hiro's memory passes over Main")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert getattr(line[0], ATTRIBUTES)["profile"] == "main" and getattr(line[0], ATTRIBUTES)["cost_today"] == 1.5

    # Said once while it lasts, not on every call.
    resolve_job_model(prefs, tmp_path, "memory", limits=JobLimits(tmp_path, "memory"))
    assert len(_lines(caplog, "Hiro's memory passes over Main")) == 1

    # Raised the next day (here: a higher limit), the profile runs the job again, and that is said once.
    prefs = _with_profiles({**PROFILES, "main": {**PROFILES["main"], "max_cost_day": 3.0}},
                           memory__retrieval__profile="main")
    again = resolve_job_model(prefs, tmp_path, "memory", limits=JobLimits(tmp_path, "memory"))
    assert again is not None and again.profile_id == "main"
    back = _lines(caplog, "Main runs Hiro's memory")
    assert len(back) == 1 and back[0].levelno == logging.INFO


def test_a_job_whose_every_profile_is_at_its_limit_stops_and_says_why(tmp_path, monkeypatch) -> None:
    _workspace(tmp_path, monkeypatch)
    prefs = _with_profiles(PROFILES, llm__chat_profile="main")
    _spent(tmp_path, "main", 1.0)
    _spent(tmp_path, "spare", 5.0)

    limits = JobLimits(tmp_path, "chat")
    assert resolve_character_llm([], prefs, tmp_path, limits=limits) is None
    assert limits.stopped
    assert limits.words() == (
        "Main: its $1 for today is used (again after midnight); Spare: its $5 for today is used (again after midnight)"
    )
    # Without limits (the admin's views) the job shows what is set, whatever it spent.
    shown = resolve_job_model(prefs, tmp_path, "chat")
    assert shown is not None and shown.profile_id == "main"


def test_a_profile_with_no_limit_runs_as_before_and_its_usage_is_not_read(tmp_path, monkeypatch) -> None:
    _workspace(tmp_path, monkeypatch)
    prefs = _with_profiles({"p": {"label": "P", "model": "openai:gpt-test"}}, llm__chat_profile="p")

    def must_not_read(*a, **k):
        raise AssertionError("usage read for a profile with no limit")

    monkeypatch.setattr(usage_mod, "profile_usage", must_not_read)
    limits = JobLimits(tmp_path, "chat")
    resolved = resolve_job_model(prefs, tmp_path, "chat", limits=limits)
    assert resolved is not None and resolved.profile_id == "p" and not limits.stopped


def test_a_limit_that_cant_be_read_never_stops_the_job(tmp_path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AI.LIMITS")
    _workspace(tmp_path, monkeypatch)
    prefs = _with_profiles(PROFILES, llm__chat_profile="main")

    def broken(*a, **k):
        raise OSError("disk gone")

    monkeypatch.setattr(usage_mod, "profile_usage", broken)
    resolved = resolve_job_model(prefs, tmp_path, "chat", limits=JobLimits(tmp_path, "chat"))
    assert resolved is not None and resolved.profile_id == "main"
    line = _lines(caplog, "AI usage unreadable — Main")
    assert len(line) == 1 and line[0].levelno == logging.ERROR


def test_a_graph_call_is_counted_under_the_profile_its_job_resolved_to(tmp_path, monkeypatch) -> None:
    from graphiti_core.llm_client.config import ModelSize

    from hirocli.services.knowledge import graph_factory

    _workspace(tmp_path, monkeypatch)
    # A fallback on the same model as its first profile: the fallback pays once the first is at its limit (a lookup by
    # model name filed it under the first, which the gate then refused)
    prefs = _with_profiles({**PROFILES, "spare": {**PROFILES["spare"], "model": "openai:gpt-test"}},
                           graph__extraction_profile="main", llm__background_profile="main")
    assert job_profile_chain(prefs, "graph_small") == ["main", "spare"]  # the small steps run on the default profile
    monkeypatch.setattr(
        "hirocli.runtime.preferences_runtime.preferences_runtime_for",
        lambda wp: type("R", (), {"current": prefs})(),
    )
    payers: list[gate.Payer] = []
    monkeypatch.setattr(gate, "chat_model", lambda wp, model_id, payer, **kw: payers.append(payer))
    spec_for = graph_factory._limited_spec_source(tmp_path, None, None, {})
    build = graph_factory._model_builder(tmp_path, None, None)

    build(spec_for(ModelSize.medium))  # its profile, and its backup behind it
    assert [(p.use, p.profile_id, p.profile_name) for p in payers] == [("graph", "main", "Main"),
                                                                      ("graph", "spare", "Spare")]
    payers.clear()
    _spent(tmp_path, "main", 1.0)
    build(spec_for(ModelSize.medium))
    assert [(p.use, p.profile_id, p.profile_name) for p in payers] == [("graph", "spare", "Spare")]


def test_the_graph_checks_its_limit_on_each_call(tmp_path, monkeypatch) -> None:
    from graphiti_core.llm_client.config import ModelSize
    from hiro_memory.graph.graphiti_adapters import GraphitiModelSpec

    from hirocli.domain.preferences import ModelTuning
    from hirocli.services.knowledge.graph_factory import GraphLimitReached, _limited_spec_source, graph_limit_words

    _workspace(tmp_path, monkeypatch)
    current = {"prefs": _with_profiles(PROFILES, graph__extraction_profile="main", llm__background_profile="main")}
    monkeypatch.setattr(
        "hirocli.runtime.preferences_runtime.preferences_runtime_for",
        lambda wp: type("R", (), {"current": current["prefs"]})(),
    )
    built = GraphitiModelSpec("openai:gpt-test", ModelTuning())
    spec_for = _limited_spec_source(tmp_path, None, None, {ModelSize.medium: built, ModelSize.small: built})

    assert spec_for(ModelSize.medium).model_id == "openai:gpt-test"
    _spent(tmp_path, "main", 1.0)
    assert spec_for(ModelSize.medium).model_id == "openai:gpt-other"  # passed over for its fallback
    _spent(tmp_path, "spare", 5.0)
    with pytest.raises(GraphLimitReached, match=r"Main: its \$1 for today is used"):
        spec_for(ModelSize.small)  # the small steps run on the default profile, here the same chain
    assert "Spare" in (graph_limit_words(tmp_path) or "")

    # Nothing set any more (another reason than a limit): the call runs on the model the service was built with.
    current["prefs"] = _with_profiles({})
    assert spec_for(ModelSize.medium) is built
