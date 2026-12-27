"""The core's setup items (Onboarding, phase 3): each item's done is read from what is stored; a value is saved only
after its check passes; the AI key is checked with its provider (a fake here) and picks Hiro's chat and memory's
models; the owner's one name reaches their memory; a secret never comes back or reaches a log."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest
from hiro_channel_sdk.offers import options_for, recommended
from hiro_commons import switchboard

from hirocli.domain import credential_store
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.people import OWNER_ROLE, list_people
from hirocli.domain.preferences import load_preferences, save_preferences
from hirocli.services.setup import core_items, key_check
from hirocli.services.setup.core_items import Context, SetupError, fill, read_items

GOOD_KEY = "sk-good-key-for-the-fake"
BAD_KEY = "sk-typo-in-the-key"


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Context:
    """A workspace of the test's own, its secrets in memory (never this machine's keyring), every system real (as
    live) unless a test says otherwise."""
    secrets: dict[tuple[str, str], str] = {}

    def store(path: Path, wid: str, **kw: object) -> CredentialStore:
        return CredentialStore(path, wid, _test_secrets=secrets)

    monkeypatch.setattr(core_items, "CredentialStore", store)
    monkeypatch.setattr(credential_store, "CredentialStore", store, raising=False)
    monkeypatch.setattr(switchboard, "_board", switchboard.Switchboard(live=True))
    path = tmp_path / "ws"
    path.mkdir()
    return Context(workspace_id="wid", path=path)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, str]]]:
    """A fake provider: it knows one key, and records what it was asked (never a real call)."""
    asked: list[tuple[str, dict[str, str]]] = []

    def get(url: str, headers: dict[str, str]) -> httpx.Response:
        asked.append((url, headers))
        good = any(GOOD_KEY in v for v in headers.values())
        return httpx.Response(200 if good else 401)

    monkeypatch.setattr(key_check, "_get", get)
    return asked


def by_id(ctx: Context) -> dict[str, object]:
    return {i.id: i for i in read_items(ctx)}


# --- reading ----------------------------------------------------------------------------------------------------


def test_a_fresh_workspace_has_its_two_needed_items_open(ctx: Context) -> None:
    items = by_id(ctx)
    assert [i for i in items] == ["owner", "ai", "memory", "family", "phone", "whatsapp", "voice", "name"]
    assert {i.id for i in items.values() if i.level == "needed"} == {"owner", "ai"}
    assert not items["owner"].done and not items["ai"].done
    assert items["ai"].next is not None and items["ai"].next.words == "Say hi to Hiro"
    assert items["name"].done  # the core has a name as shipped


def test_spoken_replies_are_done_only_with_a_voice_picked_and_its_providers_key(ctx: Context) -> None:
    from hirocli.domain.preferences import save_preferences
    from hirocli.domain.preferences.models_voice import VoiceProfile

    prefs = load_preferences(ctx.path)
    prefs.voice.profiles["hiro"] = VoiceProfile(label="Hiro", model="google:gemini-3.8-flash-tts", voice="kore")
    prefs.voice.hiro_profile = "hiro"
    save_preferences(ctx.path, prefs)
    assert not by_id(ctx)["voice"].done  # picked, but no Google key: no reply is ever spoken
    core_items.CredentialStore(ctx.path, ctx.workspace_id).set_api_key("google", GOOD_KEY)
    assert by_id(ctx)["voice"].done


def test_reading_never_calls_out(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_call(*_a: object, **_k: object) -> None:
        raise AssertionError("an item's done is read from what is stored")

    monkeypatch.setattr(key_check, "_get", no_call)
    read_items(ctx)


# --- the AI key -------------------------------------------------------------------------------------------------


def test_a_good_key_is_checked_then_saved_and_picks_chat_and_memory(ctx: Context, provider: list) -> None:
    item, saved = fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY})
    assert (saved.saved, saved.done) == (True, True)
    assert provider[0][0] == key_check.CHECKS["openai"].url  # the free model list, the key in a header
    prefs = load_preferences(ctx.path)
    assert prefs.llm.chat_profile is not None
    assert prefs.embedding.profiles[prefs.graph.embedder_profile].model == "openai:text-embedding-3-small"
    assert CredentialStore(ctx.path, ctx.workspace_id).is_configured("openai")
    assert by_id(ctx)["ai"].done and by_id(ctx)["memory"].done
    names = [get_model_catalog().get_model(prefs.ai.profiles[prefs.llm.chat_profile].model).display_name,
             get_model_catalog().get_model(prefs.listen.profiles[prefs.llm.listen_profile].model).display_name]
    assert saved.said.startswith(f"Hiro chats with {names[0]}, listens with {names[1]} and remembers with ")


def test_a_refused_key_saves_nothing_and_is_never_echoed(ctx: Context, provider: list, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    _, saved = fill(ctx, "ai", {"provider": "openai", "api_key": BAD_KEY})
    assert (saved.saved, saved.field) == (False, "api_key") and "refused this key" in saved.fix
    assert not CredentialStore(ctx.path, ctx.workspace_id).is_configured("openai")
    assert load_preferences(ctx.path).llm.chat_profile is None
    assert BAD_KEY not in saved.model_dump_json() and BAD_KEY not in caplog.text


def test_a_provider_with_no_memory_model_finishes_setup_with_long_term_memory_waiting(ctx: Context,
                                                                                      provider: list) -> None:
    # Mind B phase 9: setup is finished with a chat model alone. Memory stays on (what Hiro knows about a person,
    # what is on their mind and the skills need no memory model); only long-term memory waits for one
    memory = next(f for f in by_id(ctx)["ai"].fields if f.key == "memory_model")
    assert recommended(memory, {"provider": "anthropic"}) == "later"  # shown before anything is saved
    _, saved = fill(ctx, "ai", {"provider": "anthropic", "api_key": GOOD_KEY})
    assert (saved.saved, saved.done) == (True, True)
    prefs = load_preferences(ctx.path)
    assert prefs.memory.enabled is True and prefs.graph.embedder_profile is None
    assert not by_id(ctx)["memory"].done  # long-term memory left as an optional item
    assert "Long-term memory is off for now." in saved.said


def test_memory_later_with_a_memory_model_on_offer_leaves_memory_on(ctx: Context, provider: list) -> None:
    _, saved = fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY, "memory_model": "later"})
    assert (saved.saved, saved.done) == (True, True)
    prefs = load_preferences(ctx.path)
    assert prefs.memory.enabled is True and prefs.graph.embedder_profile is None and "remembers" not in saved.said


def test_each_model_is_shown_with_the_recommended_one_marked(ctx: Context) -> None:
    fields = {f.key: f for f in by_id(ctx)["ai"].fields}
    for key, kind in (("chat_model", "chat"), ("listen_model", "stt"), ("memory_model", "embedding")):
        f = fields[key]
        assert (f.kind, f.depends_on, f.required) == ("ai", "provider", False)
        best = get_model_catalog().suggested_defaults("openai")[kind]
        assert options_for(f, {"provider": "openai"})[0].value == best == recommended(f, {"provider": "openai"})
    assert all(o.when == "openai" for o in options_for(fields["chat_model"], {"provider": "openai"}))
    assert options_for(fields["listen_model"], {"provider": "anthropic"}) == []  # nothing to ask


def test_another_model_than_the_recommended_one_is_picked(ctx: Context, provider: list) -> None:
    chat = next(f for f in by_id(ctx)["ai"].fields if f.key == "chat_model")
    other = options_for(chat, {"provider": "openai"})[1]
    _, saved = fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY, "chat_model": other.value})
    prefs = load_preferences(ctx.path)
    assert saved.saved and prefs.ai.profiles[prefs.llm.chat_profile].model == other.value
    assert saved.said.startswith(f"Hiro chats with {other.label}")


def test_picking_hiros_chat_makes_the_background_jobs_profiles_and_they_follow_it(ctx: Context, provider: list) -> None:
    # The default profile and the five jobs it doesn't fit get profiles of their own, made from chat's model. When
    # setup moves chat to another model, those still on chat's old one move with it; one the owner changed stays.
    fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY})
    prefs = load_preferences(ctx.path)
    first = prefs.ai.profiles[prefs.llm.chat_profile or ""].model
    made = {"background": prefs.llm.background_profile, "memory": prefs.memory.retrieval.profile,
            "initiation": prefs.initiation.profile, "knowledge": prefs.knowledge.answering.profile,
            "graph_extraction": prefs.graph.extraction_profile, "graph_small": prefs.graph.small_profile}
    assert all(pid and (prefs.ai.profiles[pid].model, prefs.ai.profiles[pid].preset) == (first, job)
               for job, pid in made.items())
    chat = next(f for f in by_id(ctx)["ai"].fields if f.key == "chat_model")
    other, owners = (o.value for o in options_for(chat, {"provider": "openai"})[1:3])
    prefs.ai.profiles[made["knowledge"] or ""].model = owners
    save_preferences(ctx.path, prefs)

    fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY, "chat_model": other})

    prefs = load_preferences(ctx.path)
    models = {job: prefs.ai.profiles[pid or ""].model for job, pid in made.items()}
    assert models == {"background": other, "memory": other, "initiation": other, "knowledge": owners,
                      "graph_extraction": other, "graph_small": other}
    assert len(prefs.ai.profiles) == 7  # chat's and the six: none made twice


def test_another_providers_model_is_refused_before_the_key_is_checked(ctx: Context, provider: list) -> None:
    _, saved = fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY,
                                "chat_model": get_model_catalog().suggested_defaults("anthropic")["chat"]})
    assert (saved.saved, saved.field) == (False, "chat_model") and provider == []


def test_once_memory_has_its_model_the_item_never_offers_another(ctx: Context, provider: list) -> None:
    fill(ctx, "ai", {"provider": "openai", "api_key": GOOD_KEY})
    keys = [f.key for f in by_id(ctx)["ai"].fields]
    assert "memory_model" not in keys and "chat_model" in keys  # what memory keeps stays readable


def test_an_unreachable_provider_saves_nothing(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    def away(url: str, headers: dict[str, str]) -> httpx.Response:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(key_check, "_get", away)
    _, saved = fill(ctx, "ai", {"provider": "google", "api_key": GOOD_KEY})
    assert (saved.saved, saved.field) == (False, "api_key") and "couldn't be reached" in saved.fix


def test_a_test_environment_never_calls_a_provider(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_call(*_a: object, **_k: object) -> None:
        raise AssertionError("AI is fake here: the stand-in answers")

    monkeypatch.setattr(key_check, "_get", no_call)
    monkeypatch.setattr(switchboard, "_board", switchboard.Switchboard(live=False, place="env9",
                                                                       modes={"ai": "fake"}))
    assert key_check.check_key("openai", "OpenAI", "anything") is None
    monkeypatch.setattr(switchboard, "_board", switchboard.Switchboard(live=False, place="env9", modes={"ai": "off"}))
    assert "AI is off in env9" in (key_check.check_key("openai", "OpenAI", "anything") or "")


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"provider": "openai"}, "api_key"),  # needed, missing
        ({"provider": "cloudflare", "api_key": GOOD_KEY}, "provider"),  # not one of its options
        ({"provider": "openai", "api_key": GOOD_KEY, "colour": "red"}, "colour"),
    ],
)
def test_the_sdks_rules_refuse_before_any_check(ctx: Context, provider: list, values: dict, field: str) -> None:
    _, saved = fill(ctx, "ai", values)
    assert (saved.saved, saved.field) == (False, field) and provider == []


# --- the owner --------------------------------------------------------------------------------------------------


def test_the_owner_is_made_once_and_their_one_name_reaches_memory(ctx: Context) -> None:
    _, saved = fill(ctx, "owner", {"name": "Mira", "sign_in": "mira", "password": "long enough"})
    assert (saved.saved, saved.done) == (True, True)
    owner = next(p for p in list_people(ctx.path) if OWNER_ROLE in p.role_ids)
    assert (owner.name, owner.hiro_calls_them, owner.sign_in) == ("Mira", "Mira", "mira")
    assert load_preferences(ctx.path).memory.user_name == "Mira"
    item = by_id(ctx)["owner"]
    assert item.done and {f.key: f.value for f in item.fields} == {"name": "Mira", "sign_in": "mira", "password": None}

    _, again = fill(ctx, "owner", {"name": "Someone", "sign_in": "someone", "password": "long enough"})
    assert (again.saved, again.field) == (False, "name") and "owner already" in again.fix
    assert [p.name for p in list_people(ctx.path)] == ["Mira"]


def test_a_short_password_is_the_passwords_fault(ctx: Context) -> None:
    _, saved = fill(ctx, "owner", {"name": "Mira", "sign_in": "mira", "password": "short"})
    assert (saved.saved, saved.field) == (False, "password")
    assert load_preferences(ctx.path).memory.user_name == ""


# --- what fill refuses ------------------------------------------------------------------------------------------


def test_an_unknown_item_or_one_set_on_its_page_is_refused(ctx: Context) -> None:
    with pytest.raises(SetupError, match="no setup item"):
        fill(ctx, "nope", {})
    with pytest.raises(SetupError, match="set on its page"):
        fill(ctx, "phone", {})


def test_hiro_setup_offers_a_voice_with_a_key_that_can_speak_off_unless_picked(ctx: Context, provider: list) -> None:
    voice = next(f for f in by_id(ctx)["ai"].fields if f.key == "voice")
    assert (voice.label, voice.required) == ("Hiro speaks with", False)
    assert options_for(voice, {"provider": "openai"}) == []  # nothing to ask
    offered = options_for(voice, {"provider": "google"})
    assert offered[0].value == "off" == recommended(voice, {"provider": "google"}) and len(offered) > 1
    fill(ctx, "ai", {"provider": "google", "api_key": GOOD_KEY, "voice": "off"})
    assert load_preferences(ctx.path).voice.hiro_profile is None
    _, saved = fill(ctx, "ai", {"provider": "google", "api_key": GOOD_KEY, "voice": offered[1].value})
    prefs = load_preferences(ctx.path)
    assert saved.saved and "speaks with" in saved.said
    assert prefs.voice.hiro_profile and prefs.voice.replies_with == "random" and by_id(ctx)["voice"].done
    assert "voice" not in [f.key for f in by_id(ctx)["ai"].fields]  # changed on its own page from here
