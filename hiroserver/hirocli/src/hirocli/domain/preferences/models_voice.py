"""Voice profiles and the uses that point at them (``prefs.voice``, Phase 7b).

A voice profile is a named way to speak: a speech model from the catalog (``google:…-tts``, ``elevenlabs:eleven_v4``),
one of its provider's voices, a speaking style in plain words, the prompt the style, the reply's feeling and its action
go in (``services/voice/style.py``), and the profile that speaks when this one can't (``fallback``). The providers are
those with a prompt here (``VOICE_PROMPTS``); OpenAI's speech models retire on January 6, 2027 (a profile on one is
moved to Gemini by ``convert_v6``). It is the speech counterpart of an AI profile (``models_ai.py``).

- ``profiles`` and ``uses`` are edited by the Catalog's Profiles tab (``save_skip``: the Preferences
  page never sends them), like ``ai.profiles`` / ``ai.uses``.
- ``uses``: ``"<extension name>:<use id>"`` → profile id, for the speech uses an extension declares
  (HomeHiro's ``home:speak``). A speak request names a use, or a profile directly (an alert's or a
  Speak node's own pick).
- ``hiro_profile``: the voice Hiro's spoken replies use (Phase 7b step 5), after the character's own.
- ``replies_with``: how Hiro replies to whoever chose nothing of their own (``domain/reply_ways.py``).
- ``emoji``: what becomes of a reply's emoji in its voice (``services/voice/spoken.py``).
- ``clip_cache_mb``: spoken clips are kept on disk (``<workspace>/data/voice-clips``) so the same
  words in the same voice aren't paid for twice; Preferences → General → Logs. 0 keeps none.

The speaking itself runs in ``services/voice``.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from ..reply_ways import SAME, ReplyWay
from .defaults import daily_limit_field, pref_field
from .fallbacks import check_fallbacks

VOICE_PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# No dots: a use key is one segment of a preferences PATCH path ("voice.uses.home:speak").
# "<extension key>:<use id>"; a publisher's key has one dot (acme.weather:summary), domain/extension_keys.py
_USE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}(?:\.[A-Za-z0-9][A-Za-z0-9_-]{0,63})?:[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# The prompt of a profile that has none of its own, by the provider that speaks it (catalog provider ids). With no
# feeling and no action, the voice is told the style alone.
VOICE_PROMPTS: dict[str, str] = {
    "google": "{style}\n\n# Feeling\n{feeling}\n\n# Action\n{action}",
    # Tags, spoken by no voice; a tag with nothing in it is left out. One the owner adds with words of its own
    # ("[slow, relaxed pace]") is always there.
    "elevenlabs": "[{style}]\n[{feeling}, {action}]",
    "audio_cpp": "({style})",
}
VOICE_PROVIDERS: tuple[str, ...] = tuple(VOICE_PROMPTS)


class VoiceProfile(BaseModel):
    """One voice profile (module notes)."""

    label: str = Field(min_length=1, max_length=80)
    # A catalog speech model, "provider:model" (e.g. google:gemini-3.8-flash-tts).
    model: str
    # The provider's id for the voice ("kore", "ar-eg-advisor-11", "4LXLPtN8h7vwuOYF8BI7").
    voice: str = Field(min_length=1, max_length=128)
    # What the voice is called on the page; kept so a voice its provider dropped still reads by name.
    voice_label: str = Field(default="", max_length=128)
    # Tone, pace, accent, emotion in plain words; never read aloud.
    style: str = Field(default="", max_length=2000)
    # All the voice is told before the words, with places for {style}, {feeling} and {action}. A feeling takes the
    # style's place; what is empty is left out with its heading or its brackets. Blank = the provider's own.
    prompt: str = Field(default="", max_length=4000, validate_default=True)
    # The profile that speaks when this one can't (no letters left, its limit reached, its server off).
    fallback: str | None = None
    max_cost_day: float = daily_limit_field()

    @field_validator("label")
    @classmethod
    def _clean_label(cls, value: str) -> str:
        label = " ".join(value.split())
        if not label:
            raise ValueError("a voice profile needs a name")
        return label

    @field_validator("model")
    @classmethod
    def _model_is_speech(cls, value: str) -> str:
        model = value.strip()
        check_voice_model_id(model)
        return model

    @field_validator("voice")
    @classmethod
    def _clean_voice(cls, value: str) -> str:
        voice = value.strip()
        if not voice:
            raise ValueError("a voice profile needs a voice")
        return voice

    @field_validator("prompt")
    @classmethod
    def _prompt_or_default(cls, value: str, info: ValidationInfo) -> str:
        # No model here when it was refused: its own error is the one to show
        return value if value.strip() else VOICE_PROMPTS.get(str(info.data.get("model", "")).partition(":")[0], "")

    @field_validator("fallback")
    @classmethod
    def _blank_fallback_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @property
    def provider(self) -> str:
        return self.model.partition(":")[0]

    @property
    def model_name(self) -> str:
        return self.model.partition(":")[2]


def check_voice_model_id(model: str) -> None:
    """Raise ValueError unless ``model`` is a catalog speech model of a provider the core speaks with."""
    provider, sep, name = model.partition(":")
    if not sep or not name.strip():
        raise ValueError(f"model must be provider:model, got {model!r}")
    if provider not in VOICE_PROVIDERS:
        raise ValueError(f"the core speaks with {', '.join(VOICE_PROVIDERS)} models, not {provider!r}")
    from ..model_catalog import get_model_catalog

    spec = get_model_catalog().get_model(model)
    if spec is None:
        raise ValueError(f"model {model!r} is not in the catalog")
    if not spec.supports_kind("tts"):
        raise ValueError(f"model {model!r} is not a speech model (kind={spec.model_kind})")


class VoicePreferences(BaseModel):
    """``prefs.voice``: the voice profiles, which profile each speech use speaks with, and the clip cache."""

    profiles: dict[str, VoiceProfile] = pref_field(save_skip=True, default_factory=dict)
    # "<extension name>:<use id>" → profile id; None = declared, no profile picked yet.
    uses: dict[str, str | None] = pref_field(save_skip=True, default_factory=dict)
    # Phase 7b step 5: Hiro's own spoken replies use voice profiles (``llm.default_tts`` and the
    # character's voice-per-provider map are gone). A character's own voice profiles come first.
    hiro_profile: str | None = pref_field(
        voice_profile_ref=True,
        default=None,
        title="Hiro's voice",
        description="The voice profile Hiro speaks its voice replies with. Empty = no voice replies.",
    )
    # "same" as shipped, so a home that has a voice already keeps being answered as it is; the first voice picked in
    # setup makes it "random" (services/setup/core_items.py)
    replies_with: ReplyWay = pref_field(
        default=SAME,
        title="Hiro replies with",
        description="Same as the message, text, voice, both, or random. A person's own choice comes first.",
    )
    emoji: Literal["silent", "laugh", "written"] = pref_field(
        default="written",
        title="Emojis in voice",
        description="Silent, one laugh for the laughing ones, or handed to the voice as written.",
    )
    clip_cache_mb: int = pref_field(
        default=200,
        ge=0,
        le=5000,
        title="Keep spoken clips up to (MB)",
        description=(
            "Clips Hiro and the extensions had spoken, kept so the same words in the same voice are not paid "
            "for again. Once full, the oldest go first. 0 keeps none."
        ),
    )

    @model_validator(mode="after")
    def _validate_links(self) -> "VoicePreferences":
        for pid in self.profiles:
            if not VOICE_PROFILE_ID.match(pid):
                raise ValueError(
                    f"voice profile id {pid!r} must be lowercase letters, digits, '-' or '_' (1–64 characters)"
                )
        check_fallbacks(self.profiles, "voice profile")
        for key, pid in self.uses.items():
            if not _USE_KEY.match(key):
                raise ValueError(f"voice use {key!r} must be '<extension>:<use id>'")
            if pid is not None and pid not in self.profiles:
                raise ValueError(f"voice use {key!r} points at an unknown profile {pid!r}")
        return self
