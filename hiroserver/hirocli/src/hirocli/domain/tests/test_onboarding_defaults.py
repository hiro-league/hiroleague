"""Tests for Phase 3c onboarding default suggestions."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from hirocli.domain.available_models import AvailableModelsService
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import ModelCatalog, clear_model_catalog_cache
from hirocli.domain.onboarding_defaults import (
    pick_listen_model,
    apply_suggested_defaults,
    compute_suggested_defaults,
    fill_onboarding_defaults,
    recommended_job_models,
)
from hirocli.domain.preferences import WorkspacePreferences


@pytest.fixture(autouse=True)
def _clear_catalog_cache() -> None:
    clear_model_catalog_cache()
    yield
    clear_model_catalog_cache()


def _minimal_catalog(tmp_path: Path) -> ModelCatalog:
    doc = {
        "catalog_version": "99.0.0",
        "providers": [
            {
                "id": "a",
                "display_name": "A",
                "hosting": "cloud",
                "credential_env_keys": ["KA"],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "a:chat1"},
            },
            {
                "id": "b",
                "display_name": "B",
                "hosting": "cloud",
                "credential_env_keys": ["KB"],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "b:chat1"},
            },
        ],
        "models": [
            {
                "id": "a:chat1",
                "provider_id": "a",
                "display_name": "A1",
                "model_kind": "chat",
            },
            {
                "id": "b:chat1",
                "provider_id": "b",
                "display_name": "B1",
                "model_kind": "chat",
            },
        ],
    }
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return ModelCatalog.load_from_path(p)


def test_compute_first_provider_wins_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _minimal_catalog(tmp_path)
    monkeypatch.setattr(
        "hirocli.domain.credential_store.get_model_catalog",
        lambda: cat,
    )
    store = CredentialStore(
        tmp_path / "ws",
        "wid",
        _test_secrets={("hiroleague:wid:a", "api_key"): "k", ("hiroleague:wid:b", "api_key"): "k"},
    )
    store.set_api_key("a", "x")
    store.set_api_key("b", "y")
    ams = AvailableModelsService(cat, store)
    prefs = WorkspacePreferences()
    suggestions = compute_suggested_defaults(["a", "b"], cat, ams, prefs)
    assert len(suggestions) == 1
    assert suggestions[0].model_id == "a:chat1"


def test_compute_skips_filled_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _minimal_catalog(tmp_path)
    monkeypatch.setattr(
        "hirocli.domain.credential_store.get_model_catalog",
        lambda: cat,
    )
    store = CredentialStore(
        tmp_path / "ws",
        "wid",
        _test_secrets={("hiroleague:wid:a", "api_key"): "k"},
    )
    store.set_api_key("a", "x")
    ams = AvailableModelsService(cat, store)
    prefs = WorkspacePreferences()
    prefs.llm.chat_profile = "manual"  # Phase 7b step 5: the chat slot is Hiro's chat AI profile
    suggestions = compute_suggested_defaults(["a"], cat, ams, prefs)
    assert suggestions == []


def test_apply_sets_chat_default_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _minimal_catalog(tmp_path)
    monkeypatch.setattr(
        "hirocli.domain.credential_store.get_model_catalog",
        lambda: cat,
    )
    # The AI profile validator checks the model against the catalog.
    monkeypatch.setattr("hirocli.domain.model_catalog.get_model_catalog", lambda: cat)
    store = CredentialStore(
        tmp_path / "ws",
        "wid",
        _test_secrets={("hiroleague:wid:a", "api_key"): "k"},
    )
    store.set_api_key("a", "x")
    ams = AvailableModelsService(cat, store)
    prefs = WorkspacePreferences()
    suggestions = compute_suggested_defaults(["a"], cat, ams, prefs)
    applied = apply_suggested_defaults(prefs, suggestions, recommended_job_models(cat, ams))
    assert len(applied) == 1
    # Phase 7b step 5: a hiro-chat AI profile with the chat preset tuning, picked for Hiro's chat.
    assert prefs.llm.chat_profile == "hiro-chat"
    profile = prefs.ai.profiles["hiro-chat"]
    assert (profile.model, profile.preset, profile.temperature, profile.max_tokens) == ("a:chat1", "chat", 0.3, 8192)
    # Only Hiro's chat starts with the warning before its daily limit, and no profile starts with a fallback: a person
    # may have one provider only
    assert [pid for pid, p in prefs.ai.profiles.items() if p.warn_near_limit] == ["hiro-chat"]
    assert [pid for pid, p in prefs.ai.profiles.items() if p.fallback] == []
    # With it, the background jobs' profiles on the same model: the default profile, and the five jobs it doesn't
    # fit with their own (Michel's settings). The other jobs are left empty: they run on the default profile.
    made = {
        job: prefs.ai.profiles[pid] for job, pid in (
            ("background", prefs.llm.background_profile), ("memory", prefs.memory.retrieval.profile),
            ("initiation", prefs.initiation.profile), ("knowledge", prefs.knowledge.answering.profile),
            ("graph_extraction", prefs.graph.extraction_profile), ("graph_small", prefs.graph.small_profile),
        )
    }
    tuning = {job: (p.model, p.temperature, p.max_tokens, p.thinking, p.preset, p.max_cost_day) for job, p in made.items()}
    limit = profile.max_cost_day  # chat's daily limit: background jobs used to share chat's budget
    assert tuning == {
        "background": ("a:chat1", 0.0, 4096, "low", "background", limit),
        "memory": ("a:chat1", 0.0, 8192, "low", "memory", 2.0),  # it searches before every reply
        "initiation": ("a:chat1", 0.3, 4096, "low", "initiation", limit),
        "knowledge": ("a:chat1", 0.2, 4096, "off", "knowledge", limit),
        "graph_extraction": ("a:chat1", 0.0, 16000, "medium", "graph_extraction", limit),
        "graph_small": ("a:chat1", 0.0, 16000, "medium", "graph_small", limit),
    }
    assert limit == 1.0
    assert prefs.reminders.agent_profile is None and prefs.memory.person.profile is None
    assert prefs.llm.vision_profile is None


def test_onboarding_defaults_are_saved_through_the_preferences_one_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _minimal_catalog(tmp_path)
    monkeypatch.setattr(
        "hirocli.domain.credential_store.get_model_catalog",
        lambda: cat,
    )
    monkeypatch.setattr(
        "hirocli.domain.onboarding_defaults.get_model_catalog",
        lambda: cat,
    )
    monkeypatch.setattr("hirocli.domain.model_catalog.get_model_catalog", lambda: cat)
    ws = tmp_path / "ws"
    store = CredentialStore(
        ws,
        "wid",
        _test_secrets={("hiroleague:wid:a", "api_key"): "k"},
    )
    store.set_api_key("a", "x")
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    applied = preferences_runtime_for(ws).change(lambda prefs: fill_onboarding_defaults(prefs, ws, "wid", ["a"]))
    assert applied
    from hirocli.domain.preferences import load_preferences

    prefs2 = load_preferences(ws)
    assert prefs2.llm.chat_profile == "hiro-chat"
    assert prefs2.ai.profiles["hiro-chat"].model == "a:chat1"
    assert prefs2.ai.profiles[prefs2.llm.background_profile or ""].model == "a:chat1"


@pytest.mark.parametrize("provider", ["google"])  # Gemini is the one provider that recommends a speech model
def test_a_key_never_picks_hiros_voice(tmp_path: Path, provider: str) -> None:
    """Spoken replies wait until the person sets them up: with the catalog as shipped, a key of a provider that
    recommends a speech model picks Hiro's chat and listening, and no voice."""
    from hirocli.domain.model_catalog import get_model_catalog

    cat = get_model_catalog()
    assert "tts" in cat.suggested_defaults(provider)  # the provider does recommend a speech model
    store = CredentialStore(tmp_path / "ws", "wid", _test_secrets={(f"hiroleague:wid:{provider}", "api_key"): "k"})
    store.set_api_key(provider, "not-a-real-key")
    prefs = WorkspacePreferences()

    suggestions = compute_suggested_defaults([provider], cat, AvailableModelsService(cat, store), prefs)
    applied = apply_suggested_defaults(prefs, suggestions, {})

    assert "chat" in {s.catalog_kind for s in applied}
    assert "tts" not in {s.catalog_kind for s in suggestions}
    assert prefs.llm.chat_profile == "hiro-chat"
    assert prefs.voice.hiro_profile is None and prefs.voice.profiles == {}


def _keys(tmp_path: Path, *providers: str) -> AvailableModelsService:
    """The shipped catalog, with a key for each of ``providers``."""
    from hirocli.domain.model_catalog import get_model_catalog

    store = CredentialStore(tmp_path / "ws", "wid",
                            _test_secrets={(f"hiroleague:wid:{pid}", "api_key"): "k" for pid in providers})
    for pid in providers:
        store.set_api_key(pid, "not-a-real-key")
    return AvailableModelsService(get_model_catalog(), store)


def test_recall_runs_on_geminis_fast_model_only_with_a_google_key(tmp_path: Path) -> None:
    from hirocli.domain.model_catalog import get_model_catalog
    from hirocli.domain.preferences.jobs import OWN_PROFILE_JOBS

    cat = get_model_catalog()
    assert recommended_job_models(cat, _keys(tmp_path / "one", "anthropic")) == {}
    picks = recommended_job_models(cat, _keys(tmp_path / "two", "anthropic", "google"))
    assert picks == {"memory": "google:gemini-helium"}
    # Every job the catalog names has a profile of its own to put the model on
    assert {job for p in cat.list_providers() for job in p.recommended_job_models} <= set(OWN_PROFILE_JOBS)


def _recall(prefs: WorkspacePreferences) -> str:
    return prefs.ai.profiles[prefs.memory.retrieval.profile or ""].model


def test_recalls_model_follows_the_keys_when_chat_moves_and_never_the_owners_own_pick() -> None:
    from hirocli.domain.preferences.jobs import preset_profile, set_background_profiles

    claude, gemini, helium = "anthropic:claude-sonnet-5-6", "google:gemini-3.8-flash", "google:gemini-helium"
    with_google = {"memory": helium}
    prefs = WorkspacePreferences()
    prefs.ai.profiles["hiro-chat"] = preset_profile("chat", claude).model_copy(update={"max_cost_day": 5.0})
    prefs.llm.chat_profile = "hiro-chat"

    set_background_profiles(prefs, claude, job_models=with_google)
    recall = prefs.ai.profiles[prefs.memory.retrieval.profile or ""]
    assert (recall.model, recall.thinking, recall.max_cost_day) == (helium, "low", 5.0)  # chat's limit when it is more
    assert prefs.ai.profiles[prefs.graph.extraction_profile or ""].model == claude

    set_background_profiles(prefs, claude, chat_was=claude, job_models={})
    assert _recall(prefs) == helium  # chat didn't move: nothing does
    set_background_profiles(prefs, gemini, chat_was=claude, job_models=with_google)
    assert _recall(prefs) == helium
    # Google's key gone: recall goes to chat's model, never left on one that can't answer
    set_background_profiles(prefs, claude, chat_was=gemini, job_models={})
    assert _recall(prefs) == claude

    recall.model = "openai:gpt-6.1-sol"  # the owner's own pick stays
    set_background_profiles(prefs, gemini, chat_was=claude, job_models=with_google)
    assert _recall(prefs) == "openai:gpt-6.1-sol"


def test_picking_what_hiro_listens_with_keeps_the_profiles_languages_and_limit() -> None:
    prefs = WorkspacePreferences()
    pick_listen_model(prefs, "google:gemini-transcribe-1")
    assert prefs.llm.listen_profile == "listen"
    profile = prefs.listen.profiles["listen"]
    profile.languages, profile.max_cost_day = ["ar-EG"], 3.0
    # Another model: the same profile moves to it
    pick_listen_model(prefs, "openai:gpt-transcribe")
    assert (profile.model, profile.languages, profile.max_cost_day) == ("openai:gpt-transcribe", ["ar-EG"], 3.0)
    # Off, then on again with the same model: the profile comes back as it was
    pick_listen_model(prefs, None)
    assert prefs.llm.listen_profile is None
    pick_listen_model(prefs, "openai:gpt-transcribe")
    assert prefs.llm.listen_profile == "listen" and prefs.listen.profiles == {"listen": profile}
