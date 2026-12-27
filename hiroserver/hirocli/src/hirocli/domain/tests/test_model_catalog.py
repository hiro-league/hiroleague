"""Tests for bundled LLM catalog loading and queries."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import pytest
import yaml

from hirocli.domain.preferences import VOICE_PROVIDERS
from hirocli.domain.model_catalog import (
    ModelCatalog,
    clear_model_catalog_cache,
    get_model_catalog,
    reload_model_catalog,
)


@pytest.fixture(autouse=True)
def _clear_catalog_cache() -> None:
    clear_model_catalog_cache()
    yield
    clear_model_catalog_cache()


def test_bundled_catalog_loads() -> None:
    root = resources.files("hirocli.catalog_data")
    raw_doc = yaml.safe_load(root.joinpath("catalog.yaml").read_text(encoding="utf-8"))
    expected_version = str(raw_doc["catalog_version"]).strip()
    cat = get_model_catalog()
    assert cat.catalog_version == expected_version
    assert cat.get_provider("openai") is not None
    assert cat.get_model("openai:gpt-6.1-sol") is not None
    assert cat.get_model("openai:gpt-6-astra") is not None
    assert cat.get_model("openai:gpt-image-2.6-sunburst") is not None
    assert cat.get_model("openai:gpt-transcribe") is not None
    # OpenAI's speech models retire on January 6, 2027: Gemini is the one voice provider.
    openai = cat.get_provider("openai")
    assert openai is not None and openai.tts_voices == [] and "tts" not in cat.suggested_defaults("openai")
    assert {m.provider_id for m in cat.list_models(model_kind="tts")} == set(VOICE_PROVIDERS)
    google = cat.get_provider("google")
    assert google is not None and len(google.tts_voices) >= 25
    assert any(v.id == "Kore" for v in google.tts_voices)
    for mid in (
        "google:gemini-4-carbon",
        "google:gemini-4-neon",
        "google:gemini-4-hydrogen",
        "google:gemini-helium",
        "google:gemini-3.8-flash",
        "google:gemini-3.5-flash-lite",
        "google:gemini-transcribe-1",
        "google:gemini-3.8-flash-tts",
        "google:gemini-3.8-flash-lite-tts",
    ):
        assert cat.get_model(mid) is not None

    # Argon is retired: Google answers it with "no longer available".
    assert cat.get_model("google:gemini-4-argon") is None
    # `minimal` is not supported on any gemini-4-* model; only Neon and Hydrogen take `xhigh`.
    gemini4 = {m: cat.get_model(f"google:gemini-4-{m}") for m in ("carbon", "neon", "hydrogen")}
    assert all("minimal" not in spec.reasoning_efforts for spec in gemini4.values())
    assert {m for m, spec in gemini4.items() if "xhigh" in spec.reasoning_efforts} == {"neon", "hydrogen"}

    g38 = cat.get_model("google:gemini-3.8-flash")
    assert g38 is not None
    assert g38.supports_kind("chat")
    assert g38.supports_kind("stt")
    # `minimal` is an error on 3.8 Flash — the catalog must not offer it.
    assert "minimal" not in g38.reasoning_efforts
    assert cat.list_models(model_kind="stt")
    assert any(m.id == "google:gemini-3.8-flash" for m in cat.list_models(model_kind="stt"))

    # Claude 5.x: adaptive thinking + effort; thinking-off support differs per model.
    sonnet = cat.get_model("anthropic:claude-sonnet-5-5")
    assert sonnet is not None and sonnet.thinking_off_type == "between_tools"
    assert "max" in sonnet.reasoning_efforts
    opus = cat.get_model("anthropic:claude-opus-5-5")
    assert opus is not None and opus.thinking_off_type is None
    # 5.6: neither can turn thinking off (Sonnet 5.6 refuses between_tools), at 5.5's prices.
    for name, before in (("opus", opus), ("sonnet", sonnet)):
        newer = cat.get_model(f"anthropic:claude-{name}-5-6")
        assert newer is not None and newer.thinking_off_type is None
        assert newer.model_class == before.model_class and newer.reasoning_efforts == before.reasoning_efforts
        assert newer.pricing is not None and before.pricing is not None
        assert newer.pricing.input_per_1m_tokens == before.pricing.input_per_1m_tokens
        assert newer.pricing.output_per_1m_tokens == before.pricing.output_per_1m_tokens
    anthropic = cat.get_provider("anthropic")
    assert anthropic is not None and (anthropic.recommended_models or {})["chat"] == "anthropic:claude-sonnet-5-6"

    voyage_rr = cat.get_model("voyage:rerank-3")
    assert voyage_rr is not None and voyage_rr.pricing is not None
    assert voyage_rr.pricing.per_1k_tokens == 0.00005
    assert voyage_rr.pricing.input_per_1m_tokens == 0.05
    assert voyage_rr.pricing.estimated_usd_per_request == 0.0025

    # Rerank 5 is priced per token (Rerank 4 was per search unit).
    cohere_rr = cat.get_model("cohere:rerank-v5.0-pro")
    assert cohere_rr is not None and cohere_rr.pricing is not None
    assert cohere_rr.pricing.input_per_1m_tokens == 0.05

    voyage = cat.get_provider("voyage")
    assert voyage is not None and len(voyage.free_offers) == 1
    assert voyage.free_offers[0].label == "Free rerank"
    assert "200" in voyage.free_offers[0].summary
    assert voyage.free_offers[0].updated_at == "2026-11-06"
    assert voyage.free_offers[0].details_url is not None

    cohere = cat.get_provider("cohere")
    assert cohere is not None and len(cohere.free_offers) == 1
    assert cohere.free_offers[0].label == "Trial API"
    assert cohere.free_offers[0].updated_at == "2026-05-30"
    assert "1,000" in cohere.free_offers[0].summary
    assert "10 req/min" in cohere.free_offers[0].summary
    assert cohere.free_offers[0].details_url == "https://docs.cohere.com/docs/rate-limits"


def test_clear_cache_is_robust_when_get_model_catalog_is_monkeypatched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``clear_model_catalog_cache`` must not raise when ``get_model_catalog`` is a plain function.

    Regression for a cross-suite ordering bug: registering an eval test module as a plugin
    (``pytest_plugins = ["...test_retrieval_shim"]``) promotes its autouse ``monkeypatch``-dependent
    fixture to session scope. That reorders ``monkeypatch`` ahead of another module's autouse
    cache-clear fixture, so the teardown calls ``clear_model_catalog_cache()`` while
    ``get_model_catalog`` is still the patched lambda (no ``cache_clear``). The clear must no-op
    rather than ``AttributeError``.
    """
    import hirocli.domain.model_catalog as mc

    sentinel = get_model_catalog()
    monkeypatch.setattr(mc, "get_model_catalog", lambda: sentinel)
    assert not hasattr(mc.get_model_catalog, "cache_clear")
    # Must not raise even though the patched function has no LRU cache to clear.
    clear_model_catalog_cache()


def test_every_embedding_model_says_its_real_vector_size() -> None:
    """A store is made for the size the catalog says: Gemini's once said 768 and its vectors came back 3072 long."""
    catalog = reload_model_catalog()
    sized = {m.id: m.embedding_dimensions for m in catalog.list_models() if m.supports_kind("embedding")}
    assert all(sized.values()), sized
    assert sized["google:gemini-embedding-001"] == 3072
    assert sized["ollama:nomic-embed-text"] == 768
    assert sized["openai:text-embedding-3-small"] == 1536


def test_reload_model_catalog_refreshes_process_cache() -> None:
    """``reload_model_catalog`` must clear LRU cache so a new singleton is loaded."""
    first = get_model_catalog()
    reloaded = reload_model_catalog()
    again = get_model_catalog()
    assert reloaded is again
    assert reloaded.catalog_version == first.catalog_version


def test_list_models_filter_hosting() -> None:
    cat = get_model_catalog()
    cloud = cat.list_models(hosting="cloud")
    local = cat.list_models(hosting="local")
    assert all(
        cat.get_provider(m.provider_id) and cat.get_provider(m.provider_id).hosting == "cloud"
        for m in cloud
    )
    assert all(
        cat.get_provider(m.provider_id) and cat.get_provider(m.provider_id).hosting == "local"
        for m in local
    )
    assert len(cloud) > 0 and len(local) > 0


def test_hidden_provider_excluded_from_listings_but_resolvable(tmp_path: Path) -> None:
    """``hidden: true`` removes a provider (and its models) from every listing surface,
    while direct lookups / validation keep resolving so existing configs still work."""
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p1",
                "display_name": "P1 (hidden)",
                "hosting": "cloud",
                "hidden": True,
                "credential_env_keys": ["P1_KEY"],
                "metadata_updated_at": "2026-01-01",
            },
            {
                "id": "p2",
                "display_name": "P2",
                "hosting": "cloud",
                "credential_env_keys": ["P2_KEY"],
                "metadata_updated_at": "2026-01-01",
            },
        ],
        "models": [
            {
                "id": "p1:chat",
                "provider_id": "p1",
                "display_name": "Hidden chat",
                "model_kind": "chat",
            },
            {
                "id": "p2:chat",
                "provider_id": "p2",
                "display_name": "Visible chat",
                "model_kind": "chat",
            },
        ],
    }
    path = tmp_path / "cat.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)

    assert [p.id for p in cat.list_providers()] == ["p2"]
    assert [m.id for m in cat.list_models()] == ["p2:chat"]
    assert cat.list_models(provider_id="p1") == []
    # scan-env / setup checks derive env keys from listings — hidden keys are not offered
    assert cat.list_credential_env_keys() == ["P2_KEY"]
    # lookups, validation, and pricing paths still resolve the hidden provider
    assert cat.get_provider("p1") is not None
    assert cat.get_model("p1:chat") is not None
    assert cat.validate_model_ids(["p1:chat"]).known == ["p1:chat"]


def test_bundled_hidden_providers_do_not_list() -> None:
    """jan is hidden in the bundled catalog (lm_studio un-hidden for Phase 7a; cloudflare listed for its decision
    models, Hiro Row 1 - Body phase 5)."""
    cat = get_model_catalog()
    hidden_ids = {"jan"}
    listed = {p.id for p in cat.list_providers()}
    assert listed.isdisjoint(hidden_ids)
    assert all(m.provider_id not in hidden_ids for m in cat.list_models())
    for pid in hidden_ids:
        assert cat.get_provider(pid) is not None
    # Cloudflare lists: its decision models are picked for the feeling picker, its image model resolves as before
    assert "cloudflare" in listed
    assert cat.get_model("cloudflare:clef-flash") is not None
    assert cat.get_model("cloudflare:flux-1-schnell") is not None
    # Phase 7a: LM Studio lists again, so AI profiles can point at the models it reports.
    assert "lm_studio" in listed


def test_list_credential_env_keys_unique_sorted() -> None:
    cat = get_model_catalog()
    keys = cat.list_credential_env_keys()
    assert keys == sorted(set(keys))
    assert "OPENAI_API_KEY" in keys


def test_validate_model_ids_buckets(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "99.0.0",
        "providers": [
            {
                "id": "p1",
                "display_name": "P1",
                "hosting": "cloud",
                "credential_env_keys": ["K1"],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "p1:old",
                "provider_id": "p1",
                "display_name": "Old",
                "model_kind": "chat",
                "deprecated_since": "2026-01-01",
                "replacement_id": "p1:new",
            },
            {
                "id": "p1:new",
                "provider_id": "p1",
                "display_name": "New",
                "model_kind": "chat",
            },
        ],
    }
    path = tmp_path / "cat.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)
    vr = cat.validate_model_ids(["p1:new", "p1:old", "missing:foo"])
    assert vr.known == ["p1:new"]
    assert vr.unknown == ["missing:foo"]
    assert len(vr.deprecated) == 1
    assert vr.deprecated[0].model_id == "p1:old"
    assert vr.deprecated[0].replacement_id == "p1:new"


def test_estimate_token_usage_cost_uses_catalog_pricing(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p1",
                "display_name": "P1",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "p1:chat",
                "provider_id": "p1",
                "display_name": "Chat",
                "model_kind": "chat",
                "pricing": {
                    "input_per_1m_tokens": 2.0,
                    "cached_input_per_1m_tokens": 0.5,
                    "output_per_1m_tokens": 10.0,
                    "pricing_updated_at": "2026-01-01",
                },
            },
        ],
    }
    path = tmp_path / "cat.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)

    estimate = cat.estimate_token_usage_cost(
        model_id="p1:chat",
        input_tokens=1_000,
        cached_input_tokens=250,
        output_tokens=2_000,
    )

    assert estimate.currency == "USD"
    assert estimate.pricing_available is True
    assert estimate.estimated_total == pytest.approx(0.021625)
    assert estimate.reason is None


def test_pricing_version_is_stable_and_changes_with_pricing(tmp_path: Path) -> None:
    base_doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p1",
                "display_name": "P1",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "p1:chat",
                "provider_id": "p1",
                "display_name": "Chat",
                "model_kind": "chat",
                "pricing": {
                    "input_per_1m_tokens": 2.0,
                    "output_per_1m_tokens": 10.0,
                    "pricing_updated_at": "2026-01-01",
                },
            },
        ],
    }
    path = tmp_path / "cat.yaml"
    path.write_text(yaml.safe_dump(base_doc), encoding="utf-8")
    first = ModelCatalog.load_from_path(path)
    second = ModelCatalog.load_from_path(path)

    changed_doc = dict(base_doc)
    changed_doc["models"] = [dict(base_doc["models"][0])]
    changed_doc["models"][0]["pricing"] = dict(base_doc["models"][0]["pricing"])
    changed_doc["models"][0]["pricing"]["input_per_1m_tokens"] = 3.0
    path.write_text(yaml.safe_dump(changed_doc), encoding="utf-8")
    changed = ModelCatalog.load_from_path(path)

    assert first.pricing_version == second.pricing_version
    assert first.pricing_version != changed.pricing_version


def test_gemini_flash_cost_uses_cached_input_rate() -> None:
    cat = get_model_catalog()

    first = cat.estimate_token_usage_cost(
        model_id="google:gemini-3.8-flash",
        input_tokens=7_466,
        cached_input_tokens=5_931,
        output_tokens=73,
    )
    second = cat.estimate_token_usage_cost(
        model_id="google:gemini-3.8-flash",
        input_tokens=7_750,
        cached_input_tokens=5_931,
        output_tokens=88,
    )

    assert first.pricing_available is True
    # $0.75 uncached / $0.075 cached / $3.75 output per MTok.
    assert first.estimated_total == pytest.approx(0.001869825)
    assert second.estimated_total == pytest.approx(0.002139075)
    assert first.estimated_total + second.estimated_total == pytest.approx(0.0040089)


def test_claude_input_is_priced_by_what_was_read_kept_5_minutes_and_kept_an_hour() -> None:
    cat = get_model_catalog()

    def cost(**tokens: int) -> float:
        return cat.estimate_token_usage_cost(model_id="anthropic:claude-sonnet-5-6", **tokens).estimated_total

    # A million tokens of each kind: $2 plain, $0.10 read, $2.50 kept 5 minutes, $4 kept an hour, $10 written
    million = 1_000_000
    assert cost(input_tokens=million) == pytest.approx(2.0)
    assert cost(input_tokens=million, cached_input_tokens=million) == pytest.approx(0.10)
    assert cost(input_tokens=million, cache_write_5m_tokens=million) == pytest.approx(2.50)
    assert cost(input_tokens=million, cache_write_1h_tokens=million) == pytest.approx(4.0)
    assert cost(output_tokens=million) == pytest.approx(10.0)
    # One call of every kind: input_tokens is the whole input, 1,000 of it plain
    assert cost(input_tokens=10_000, cached_input_tokens=5_000, cache_write_5m_tokens=3_000,
                cache_write_1h_tokens=1_000, output_tokens=100) == pytest.approx(
        (1_000 * 2 + 5_000 * 0.10 + 3_000 * 2.50 + 1_000 * 4 + 100 * 10) / million)


def test_every_claude_model_has_its_own_price_for_what_it_keeps() -> None:
    claude = [m for m in get_model_catalog().list_models(provider_id="anthropic") if m.pricing is not None]
    assert claude
    for model in claude:
        price = model.pricing
        assert price.cached_input_per_1m_tokens is not None, model.id
        assert price.cache_write_5m_per_1m_tokens == pytest.approx(price.input_per_1m_tokens * 1.25), model.id
        assert price.cache_write_1h_per_1m_tokens == pytest.approx(price.input_per_1m_tokens * 2), model.id


def test_estimate_tts_usage_cost_gemini_uses_text_and_audio_tokens() -> None:
    cat = get_model_catalog()

    estimate = cat.estimate_tts_usage_cost(
        provider_id="gemini",
        model_id="gemini-3.8-flash-tts",
        input_text_tokens=100,
        output_audio_tokens=200,
    )

    # $0.50 text in / $9 audio out per MTok.
    assert estimate.pricing_available is True
    assert estimate.estimated_total == pytest.approx(0.00185)


def test_estimate_tts_usage_cost_of_a_model_the_catalog_lacks_is_unpriced() -> None:
    cat = get_model_catalog()

    for provider, model in (("other", "voice"), ("openai", "tts-1")):
        estimate = cat.estimate_tts_usage_cost(provider_id=provider, model_id=model, input_characters=1_000)
        assert estimate.pricing_available is False
        assert estimate.estimated_total == 0
        assert estimate.reason == "model_not_in_catalog"


def test_a_model_priced_by_the_letter_is_counted_by_its_letters() -> None:
    estimate = get_model_catalog().estimate_tts_usage_cost(
        provider_id="elevenlabs", model_id="eleven_v4_turbo", input_characters=1_000, input_text_tokens=250)
    assert estimate.pricing_available and estimate.estimated_total == pytest.approx(0.04)  # $40 a million letters


def test_estimate_token_usage_cost_reports_missing_pricing(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p1",
                "display_name": "P1",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "p1:chat",
                "provider_id": "p1",
                "display_name": "Chat",
                "model_kind": "chat",
            },
        ],
    }
    path = tmp_path / "cat.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)

    estimate = cat.estimate_token_usage_cost(model_id="p1:chat", input_tokens=1)

    assert estimate.currency == "USD"
    assert estimate.estimated_total == 0
    assert estimate.pricing_available is False
    assert estimate.reason == "pricing_missing"


def test_invalid_provider_reference_rejected(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "only",
                "display_name": "Only",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "other:bad",
                "provider_id": "other",
                "display_name": "Bad",
                "model_kind": "chat",
            }
        ],
    }
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown provider_id"):
        ModelCatalog.load_from_path(path)


def test_model_id_must_match_provider_prefix(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "openai",
                "display_name": "OpenAI",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "wrong:gpt-4",
                "provider_id": "openai",
                "display_name": "X",
                "model_kind": "chat",
            }
        ],
    }
    path = tmp_path / "prefix.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="must start with provider prefix"):
        ModelCatalog.load_from_path(path)


def test_recommended_models_validated(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "other",
                "display_name": "Other",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            },
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "other:x"},
            },
        ],
        "models": [
            {
                "id": "other:x",
                "provider_id": "other",
                "display_name": "X",
                "model_kind": "chat",
            },
            {
                "id": "p:y",
                "provider_id": "p",
                "display_name": "Y",
                "model_kind": "chat",
            },
        ],
    }
    path = tmp_path / "rec.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="belongs to provider"):
        ModelCatalog.load_from_path(path)


def test_recommended_models_wrong_kind(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "p:tts1"},
            }
        ],
        "models": [
            {
                "id": "p:tts1",
                "provider_id": "p",
                "display_name": "T",
                "model_kind": "tts",
            },
        ],
    }
    path = tmp_path / "rec2.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="does not support kind"):
        ModelCatalog.load_from_path(path)


def test_suggested_defaults_empty_and_populated(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "p:one"},
            }
        ],
        "models": [
            {
                "id": "p:one",
                "provider_id": "p",
                "display_name": "One",
                "model_kind": "chat",
            },
        ],
    }
    path = tmp_path / "sd.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)
    assert cat.suggested_defaults("missing") == {}
    assert cat.suggested_defaults("p") == {"chat": "p:one"}


def test_replacement_id_must_exist(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            }
        ],
        "models": [
            {
                "id": "p:old",
                "provider_id": "p",
                "display_name": "Old",
                "model_kind": "chat",
                "deprecated_since": "2026-01-01",
                "replacement_id": "p:missing",
            },
        ],
    }
    path = tmp_path / "repl.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="replacement_id"):
        ModelCatalog.load_from_path(path)


def test_recommended_models_accepts_extra_kinds_stt(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
                "recommended_models": {"chat": "p:chatstt", "stt": "p:chatstt"},
            },
        ],
        "models": [
            {
                "id": "p:chatstt",
                "provider_id": "p",
                "display_name": "Both",
                "model_kind": "chat",
                "extra_kinds": ["stt"],
            },
        ],
    }
    path = tmp_path / "rec_stt.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cat = ModelCatalog.load_from_path(path)
    spec = cat.get_model("p:chatstt")
    assert spec is not None
    assert spec.supports_kind("stt")


def test_extra_kinds_must_not_repeat_primary(tmp_path: Path) -> None:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "p",
                "display_name": "P",
                "hosting": "cloud",
                "credential_env_keys": [],
                "metadata_updated_at": "2026-01-01",
            },
        ],
        "models": [
            {
                "id": "p:x",
                "provider_id": "p",
                "display_name": "X",
                "model_kind": "chat",
                "extra_kinds": ["chat"],
            },
        ],
    }
    path = tmp_path / "dup_primary.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="extra_kinds must not repeat"):
        ModelCatalog.load_from_path(path)


def test_a_jobs_recommended_model_is_a_chat_model_of_its_own_provider(tmp_path: Path) -> None:
    def load(job_model: str) -> ModelCatalog:
        provider = {"display_name": "P", "hosting": "cloud", "credential_env_keys": [], "metadata_updated_at": "2026-01-01"}
        doc = {
            "catalog_version": "1.0.0",
            "providers": [{"id": "other", **provider}, {"id": "p", **provider, "recommended_job_models": {"memory": job_model}}],
            "models": [
                {"id": "other:x", "provider_id": "other", "display_name": "X", "model_kind": "chat"},
                {"id": "p:y", "provider_id": "p", "display_name": "Y", "model_kind": "chat"},
                {"id": "p:voice", "provider_id": "p", "display_name": "V", "model_kind": "tts"},
            ],
        }
        path = tmp_path / "jobs.yaml"
        path.write_text(yaml.safe_dump(doc), encoding="utf-8")
        return ModelCatalog.load_from_path(path)

    assert load("p:y").list_providers()[1].recommended_job_models == {"memory": "p:y"}
    for wrong in ("other:x", "p:voice", "p:missing"):
        with pytest.raises(ValueError, match="not a chat model of its own"):
            load(wrong)
