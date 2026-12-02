"""What speaking needs to know (Phase 7b): Gemini's sound tags, the length limit, prices.

Gemini's voices are fetched from its API (``gemini_speech.voices``). Prices come from the catalog
(``estimate_tts_usage_cost``), the same as Hiro's own spoken replies in the graph ledger.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.model_catalog import get_model_catalog

MAX_CHARS = 4096  # Gemini publishes no character limit; this keeps a clip short and its cost known

# Gemini 3.8's inline sound tags, grouped as Google's docs group them (they stay in English whatever the
# language of the text).
TAG_GROUPS: dict[str, list[str]] = {
    "Pauses": ["short pause", "long pause"],
    "Laughter": ["laugh", "laughter", "chuckle", "chuckles", "giggle", "cackle", "snicker"],
    "Breath": ["breath", "heavy breath", "exhales", "cough", "throat-clearing"],
    "Other": [
        "sigh", "sighs", "whispers", "whispering", "cheer", "shout", "phew", "pff", "tsk", "hiss", "grr", "sneeze",
        "snort",
    ],
    "Distress": [
        "gasp", "cry", "sob", "whimper", "groan", "moan", "grunt", "growl", "pant", "yawn", "scream", "shriek",
        "argh",
    ],
}
COMMON_TAGS = ["short pause", "long pause", "laugh", "chuckle", "sigh", "breath", "gasp", "whispers"]


@dataclass(frozen=True)
class Speech:
    """What a provider said: PCM (16-bit mono) and what it cost."""

    pcm: bytes
    rate: int
    seconds: float
    cost_usd: float | None  # None: the catalog has no price for the model (counted as unpriced)
    cost_exact: bool  # False = estimated
    tokens_in: int = 0
    tokens_out: int = 0


def speech_cost(
    provider: str,
    model: str,
    *,
    characters: int = 0,
    text_tokens: int = 0,
    audio_seconds: float = 0.0,
    audio_tokens: int = 0,
) -> float | None:
    """USD from the catalog's prices; None when the catalog has no price for this model."""
    estimate = get_model_catalog().estimate_tts_usage_cost(
        provider_id=provider,
        model_id=model,
        input_characters=characters,
        input_text_tokens=text_tokens,
        generated_audio_seconds=audio_seconds,
        output_audio_tokens=audio_tokens,
    )
    return estimate.estimated_total if estimate.pricing_available else None
