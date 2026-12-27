"""The welcome wizard's AI screens (Onboarding, phase 4): the install's scan finds the keys its terminal holds, the
core holds them for setup to pick; the providers picked are kept only once each passes its check (a fake provider
here), and the keys found and not picked are dropped; the models shown are the first kept provider's for each job, and the
save is the AI item's own."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from hiro_commons import switchboard

from hirocli.domain import credential_store, found_keys
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.preferences import load_preferences
from hirocli.runtime.preferences_runtime import preferences_runtime_for
from hirocli.services.setup import core_items, key_check, models, providers
from hirocli.services.setup.core_items import Context

GOOD = "sk-good-key-for-the-fake"
BAD = "sk-typo-in-the-key"


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Context:
    """A workspace of the test's own, its secrets in memory, every system real (as live) and the providers faked
    (key_check._get)."""
    secrets: dict[tuple[str, str], str] = {}

    def store(path: Path, wid: str, **kw: object) -> CredentialStore:
        return CredentialStore(path, wid, _test_secrets=secrets)

    for module in (core_items, providers, models):
        monkeypatch.setattr(module, "CredentialStore", store)
    monkeypatch.setattr(credential_store, "CredentialStore", store, raising=False)
    monkeypatch.setattr(switchboard, "_board", switchboard.Switchboard(live=True))
    monkeypatch.setattr(key_check, "_get", lambda url, headers: httpx.Response(
        200 if any(GOOD in v for v in headers.values()) else 401))
    path = tmp_path / "ws"
    path.mkdir()
    return Context(workspace_id="wid", path=path)


def kept(ctx: Context) -> list[str]:
    return providers.configured(ctx)


def test_the_installs_scan_finds_the_keys_its_terminal_holds() -> None:
    found = providers.found_in({"OPENAI_API_KEY": GOOD, "COHERE_API_KEY": GOOD, "PATH": "x"})
    # Cohere does none of the wizard's jobs (chat, memory, listening): not offered
    assert [(k.provider_id, k.env, k.key) for k in found] == [("openai", "OPENAI_API_KEY", GOOD)]


def test_the_wizard_shows_what_the_install_found_never_the_key(ctx: Context) -> None:
    found_keys.hold(ctx.path, providers.found_in({"OPENAI_API_KEY": GOOD}))
    shown = providers.found(ctx)
    assert [(f.provider_id, f.name, f.env) for f in shown] == [("openai", "OpenAI", "OPENAI_API_KEY")]
    assert GOOD not in repr(shown)
    assert kept(ctx) == []  # held, not kept


def test_only_the_found_keys_picked_are_kept_and_the_rest_dropped(ctx: Context) -> None:
    found_keys.hold(ctx.path, providers.found_in({"OPENAI_API_KEY": GOOD, "ANTHROPIC_API_KEY": GOOD}))
    saved = providers.save(ctx, ["anthropic"], [])
    assert saved.saved and kept(ctx) == ["anthropic"]
    assert found_keys.held(ctx.path) == []  # the unpicked OpenAI key is gone


def test_the_found_keys_stay_held_while_a_pick_is_refused(ctx: Context) -> None:
    found_keys.hold(ctx.path, providers.found_in({"OPENAI_API_KEY": BAD}))
    saved = providers.save(ctx, ["openai"], [])
    assert not saved.saved and "refused this key" in saved.refused["openai"]
    assert [k.provider_id for k in found_keys.held(ctx.path)] == ["openai"]


def test_one_refused_key_keeps_nothing_and_says_which(ctx: Context) -> None:
    found_keys.hold(ctx.path, providers.found_in({"OPENAI_API_KEY": GOOD}))
    saved = providers.save(ctx, ["openai"], [providers.Added(provider_id="anthropic", api_key=BAD)])
    assert not saved.saved and list(saved.refused) == ["anthropic"]
    assert "refused this key" in saved.refused["anthropic"]
    assert kept(ctx) == []


def test_a_key_added_over_a_found_one_is_the_one_kept(ctx: Context) -> None:
    found_keys.hold(ctx.path, providers.found_in({"OPENAI_API_KEY": BAD}))  # it would fail: the person's own replaces it
    saved = providers.save(ctx, ["openai"], [providers.Added(provider_id="openai", api_key=GOOD)])
    assert saved.saved and kept(ctx) == ["openai"]
    assert providers.CredentialStore(ctx.path, "wid").get_api_key("openai") == GOOD  # the test's own store


def test_each_job_goes_to_the_first_kept_provider_that_does_it(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="anthropic", api_key=GOOD),
                             providers.Added(provider_id="openai", api_key=GOOD)])
    picks = models.suggested(ctx)
    assert picks.chat.startswith("anthropic:")
    assert picks.memory.startswith("openai:") and picks.listen.startswith("openai:")


def test_a_job_no_kept_provider_does_stays_off(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="anthropic", api_key=GOOD)])
    picks = models.suggested(ctx)
    assert picks.chat and picks.memory is None and picks.listen is None
    said = models.save(ctx, picks.chat, None, None)
    prefs = load_preferences(ctx.path)
    assert prefs.memory.enabled is True and prefs.graph.embedder_profile is None and prefs.llm.listen_profile is None
    assert "Long-term memory is off for now." in said and "won't understand voice messages" in said


def test_the_picks_are_saved_and_shown_again(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="openai", api_key=GOOD)])
    picks = models.suggested(ctx)
    models.save(ctx, picks.chat, picks.memory, picks.listen)
    again = models.suggested(ctx)
    assert (again.chat, again.memory, again.listen, again.memory_locked) == (picks.chat, picks.memory, picks.listen, True)
    assert core_items.read_items(ctx)[1].done  # the AI item is done


def test_with_claude_and_a_google_key_recall_runs_on_geminis_fast_model_and_the_rest_on_claude(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="anthropic", api_key=GOOD),
                             providers.Added(provider_id="google", api_key=GOOD)])
    picks = models.suggested(ctx)
    models.save(ctx, picks.chat, picks.memory, picks.listen)
    prefs = load_preferences(ctx.path)
    recall = prefs.ai.profiles[prefs.memory.retrieval.profile or ""]
    assert (recall.model, recall.thinking, recall.max_cost_day) == ("google:gemini-helium", "low", 2.0)
    others = (prefs.llm.background_profile, prefs.initiation.profile, prefs.graph.extraction_profile,
              prefs.graph.small_profile)
    assert picks.chat.startswith("anthropic:")
    assert {prefs.ai.profiles[pid or ""].model for pid in others} == {picks.chat}


def test_a_model_of_a_provider_not_kept_is_refused(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="anthropic", api_key=GOOD)])
    with pytest.raises(models.ModelsError, match="isn't one you use"):
        models.save(ctx, "openai:gpt-6.1-sol", None, None)
    with pytest.raises(models.ModelsError, match="Pick the model Hiro chats with"):
        models.save(ctx, "", None, None)


# --- Hiro's voice ---


def test_a_voice_is_offered_when_a_kept_provider_can_speak_and_none_is_picked_unseen(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="anthropic", api_key=GOOD)])
    assert models.suggested(ctx).voices == []
    providers.save(ctx, [], [providers.Added(provider_id="google", api_key=GOOD)])
    picks = models.suggested(ctx)
    presets = get_model_catalog().get_provider("google").tts_voices
    assert [v.value for v in picks.voices] == [f"google:{v.id.lower()}" for v in presets] and picks.voice is None
    said = models.save(ctx, picks.chat, picks.memory, picks.listen, None)
    voice = load_preferences(ctx.path).voice
    assert (voice.hiro_profile, voice.replies_with) == (None, "same") and "speaks" not in said


def test_the_first_voice_picked_makes_hiros_profile_and_hiro_reply_at_random(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="google", api_key=GOOD)])
    picks = models.suggested(ctx)
    said = models.save(ctx, picks.chat, picks.memory, picks.listen, "google:puck")
    voice = load_preferences(ctx.path).voice
    profile = voice.profiles[voice.hiro_profile or ""]
    assert (profile.model, profile.voice, profile.voice_label) == (
        get_model_catalog().suggested_defaults("google")["tts"], "puck", "Puck")
    assert voice.replies_with == "random" and "speaks with Puck" in said
    assert models.suggested(ctx).voice == "google:puck"

    # Another voice moves the same profile; how Hiro replies is the home's own by now
    preferences_runtime_for(ctx.path).change(lambda p: setattr(p.voice, "replies_with", "same"))
    models.save(ctx, picks.chat, picks.memory, picks.listen, "google:kore")
    voice = load_preferences(ctx.path).voice
    assert [p.voice for p in voice.profiles.values()] == ["kore"] and voice.replies_with == "same"
    models.save(ctx, picks.chat, picks.memory, picks.listen, None)
    voice = load_preferences(ctx.path).voice
    assert voice.hiro_profile is None and len(voice.profiles) == 1  # off, its profile kept for later


def test_how_hiro_replies_stays_as_it_was_chosen_before_the_first_voice(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="google", api_key=GOOD)])
    preferences_runtime_for(ctx.path).change(lambda p: setattr(p.voice, "replies_with", "text"))
    models.save(ctx, models.suggested(ctx).chat, None, None, "google:puck")
    assert load_preferences(ctx.path).voice.replies_with == "text"


def test_a_voice_no_kept_provider_has_is_refused(ctx: Context) -> None:
    providers.save(ctx, [], [providers.Added(provider_id="openai", api_key=GOOD)])
    with pytest.raises(models.ModelsError, match="voice"):
        models.save(ctx, models.suggested(ctx).chat, None, None, "google:puck")
