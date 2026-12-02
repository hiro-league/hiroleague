"""One-time conversion of ``preferences.json`` v5 → v6: every voice profile speaks with Gemini.

OpenAI retires its three speech models (``gpt-4o-mini-tts``, ``tts-1``, ``tts-1-hd``) on January 6, 2027, and the
core drops them: Gemini is the one voice provider (``models_voice``). Runs from ``load_preferences`` on the RAW JSON,
before validation, when ``version < 6`` (after ``convert_v4`` / ``convert_v5`` for an older file); a v6 file is
never touched.

- A voice profile on an OpenAI model moves to Gemini's recommended speech model (the catalog's ``google`` ``tts``)
  with the voice ``kore`` (OpenAI's voice names mean nothing to Gemini). Its id, name and style stay, so the uses,
  ``voice.hiro_profile`` and the characters that point at it keep working; the style is how Gemini is told the tone.
- ``speed`` (OpenAI only) is dropped from every profile.
- Every other profile is left as it is.

The caller validates the result, saves it as version 6 and logs one summary line.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

V6 = 6
GEMINI_VOICE = ("kore", "Kore")  # id, label: one of Gemini's 30 studio voices ("Firm, Middle pitch")
_FALLBACK_MODEL = "google:gemini-3.8-flash-tts"  # when the catalog names no recommended Google speech model


@dataclass
class VoiceConversionSummary:
    """What the conversion did (one INFO line from the caller)."""

    moved: dict[str, str] = field(default_factory=dict)  # profile id → its old model

    def line(self) -> str:
        if not self.moved:
            return "no voice profile was on OpenAI"
        rows = ", ".join(f"{pid} ({old})" for pid, old in self.moved.items())
        return f"moved to Gemini: {rows}"


def gemini_speech_model() -> str:
    """Google's recommended speech model in the catalog."""
    from ..model_catalog import get_model_catalog

    return get_model_catalog().suggested_defaults("google").get("tts") or _FALLBACK_MODEL


def to_gemini(profile: dict[str, Any]) -> dict[str, Any]:
    """A raw voice profile on another provider's model, moved to Gemini (id, label and style kept)."""
    voice, label = GEMINI_VOICE
    moved = {k: v for k, v in profile.items() if k != "speed"}
    moved.update(model=gemini_speech_model(), voice=voice, voice_label=label)
    return moved


def convert_preferences_v5_to_v6(data: dict[str, Any]) -> tuple[dict[str, Any], VoiceConversionSummary]:
    """Convert the raw v5 dict (a copy is returned; ``data`` is not changed). See the module notes."""
    summary = VoiceConversionSummary()
    out: dict[str, Any] = json.loads(json.dumps(data))  # deep copy of plain JSON
    voice = out.get("voice")
    profiles = voice.get("profiles") if isinstance(voice, dict) else None
    if isinstance(profiles, dict):
        for pid, profile in list(profiles.items()):
            if not isinstance(profile, dict):
                continue  # validation reports it
            model = str(profile.get("model") or "")
            if model.partition(":")[0] == "openai":
                profiles[pid] = to_gemini(profile)
                summary.moved[pid] = model
            else:
                profile.pop("speed", None)
    out["version"] = V6
    return out, summary


__all__ = [
    "GEMINI_VOICE",
    "V6",
    "VoiceConversionSummary",
    "convert_preferences_v5_to_v6",
    "gemini_speech_model",
    "to_gemini",
]
