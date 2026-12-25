"""Unit tests for ``ledger.pricing.price_row``."""

from __future__ import annotations


import pytest

from hirocli.domain.model_catalog import get_model_catalog
from hiro_memory.ledger.pricing import price_row


@pytest.fixture
def catalog():
    return get_model_catalog()


def test_rerank_branch_uses_input_tokens(catalog) -> None:
    priced = price_row(
        {
            "provider": "voyage",
            "model": "voyage:rerank-3",
            "input_tokens": 500,
        },
        catalog,
    )
    assert priced["cost_usd"] not in ("", None)
    assert priced["pricing_version"]


def test_stt_duration_fallback(catalog) -> None:
    priced = price_row(
        {
            "provider": "openai",
            "model": "openai:gpt-transcribe",
            "stt_audio_seconds": 12.5,
        },
        catalog,
    )
    assert priced["cost_usd"] == "0.0009375"
    assert priced["pricing_version"]


def test_stt_token_path(catalog) -> None:
    priced = price_row(
        {
            "provider": "google",
            "model": "google:gemini-3.8-flash",
            "stt_audio_seconds": 8.4,
            "stt_audio_tokens": 1200,
            "output_tokens": 80,
        },
        catalog,
    )
    assert priced["cost_usd"] == "0.0021"
    assert priced["pricing_version"]


def test_tts_gemini_with_audio_tokens(catalog) -> None:
    priced = price_row(
        {
            "provider": "gemini",
            "model": "gemini-3.8-flash-tts",
            "tts_chars": 80,
            "tts_text_tokens": 18,
            "tts_audio_tokens": 240,
            "tts_audio_seconds": 4.0,
            "input_tokens": 18,
        },
        catalog,
    )
    assert priced["cost_usd"] not in ("", None)
    assert float(priced["cost_usd"]) > 0
    assert priced["pricing_version"]


def test_tts_gemini_without_audio_tokens_unpriced(catalog) -> None:
    priced = price_row(
        {
            "provider": "gemini",
            "model": "gemini-3.8-flash-tts",
            "tts_chars": 80,
            "tts_text_tokens": 18,
            "tts_audio_seconds": 4.0,
            "input_tokens": 18,
        },
        catalog,
    )
    assert priced["cost_usd"] == ""
    assert priced["pricing_version"] == ""


def test_token_usage_default_branch(catalog) -> None:
    priced = price_row(
        {
            "provider": "openai",
            "model": "openai:gpt-6.1-sol",
            "input_tokens": 100,
            "output_tokens": 20,
            "cached_input_tokens": 10,
        },
        catalog,
    )
    assert priced["cost_usd"] not in ("", None)
    assert priced["pricing_version"]


def test_what_claude_is_asked_to_keep_is_priced_on_its_row(catalog) -> None:
    row = {"provider": "anthropic", "model": "anthropic:claude-sonnet-5-6", "input_tokens": 10_000,
           "output_tokens": 0, "cached_input_tokens": 6_000, "cache_write_5m_tokens": 2_000,
           "cache_write_1h_tokens": 1_000}
    # 1,000 plain at $2, 6,000 read at $0.10, 2,000 kept 5 minutes at $2.50, 1,000 kept an hour at $4 a million
    assert float(price_row(row, catalog)["cost_usd"]) == pytest.approx(0.0116)


def test_no_model_skips_pricing(catalog) -> None:
    priced = price_row({"provider": "openai", "input_tokens": 10}, catalog)
    assert priced["cost_usd"] == ""
    assert priced["pricing_version"] == ""
