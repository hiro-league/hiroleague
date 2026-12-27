"""What speaking needs to know (Phase 7b): the sound tags, the length limit, what a clip is, prices.

A text carries its sound tags as Gemini writes them (``<sigh>``); a provider that writes them another way turns them
into its own. Prices come from the catalog
(``estimate_tts_usage_cost``), the same as Hiro's own spoken replies in the graph ledger.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from ...domain.model_catalog import get_model_catalog

MAX_CHARS = 4096  # below what each provider takes; it keeps a clip short and its cost known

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


class Word(NamedTuple):
    """One word as it is said, and where it is in the clip."""

    text: str
    start_ms: int
    end_ms: int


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
    chars: int = 0  # the letters paid for, tags included; 0 from a provider that counts tokens
    words: tuple[Word, ...] = ()  # when each word is said; empty from a provider that doesn't tell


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
