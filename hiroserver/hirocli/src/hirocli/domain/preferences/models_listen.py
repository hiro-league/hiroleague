"""Transcription profiles (``prefs.listen``): how the voice messages people send are turned into text.

A transcription profile is the listening counterpart of a voice profile (``models_voice.py``): a catalog
speech-to-text model, the languages it should expect, and its daily limit. Hiro listens with the one
``llm.listen_profile`` names (``listen_profile_ref``); with none, voice messages aren't heard. The languages are here
because each model takes them its own way; the names and words to expect are the house's own, whichever model listens
(``llm.voice_hints``). The Catalog's Profiles tab edits the profiles (``save_skip``: the Preferences page never sends
them). The model is checked for its form only, as the decision profiles' are.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from .defaults import daily_limit_field, pref_field
from .models_search import SEARCH_PROFILE_ID


class ListenProfile(BaseModel):
    """One transcription profile (module notes)."""

    label: str = Field(min_length=1, max_length=80, title="Name")
    # A catalog speech-to-text model ("google:gemini-transcribe-1")
    model: str = Field(min_length=3, title="Model")
    # Codes of ``services/stt/languages.py``; one it doesn't list is ignored
    languages: list[str] = Field(default_factory=list, max_length=20, title="Languages",
                                 description="The languages spoken in voice messages.")
    max_cost_day: float = daily_limit_field()

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        label = " ".join(value.split())
        if not label:
            raise ValueError("a transcription profile needs a name")
        return label

    @field_validator("model")
    @classmethod
    def _model(cls, value: str) -> str:
        model = value.strip()
        provider, sep, name = model.partition(":")
        if not sep or not provider or not name.strip():
            raise ValueError(f"model must be provider:model, got {model!r}")
        return model


class ListenPreferences(BaseModel):
    """``prefs.listen``: the transcription profiles."""

    profiles: dict[str, ListenProfile] = pref_field(save_skip=True, default_factory=dict)

    @model_validator(mode="after")
    def _validate_ids(self) -> "ListenPreferences":
        for pid in self.profiles:
            if not SEARCH_PROFILE_ID.match(pid):
                raise ValueError(
                    f"transcription profile id {pid!r} must be lowercase letters, digits, '-' or '_' (1–64 characters)"
                )
        return self


__all__ = ["ListenPreferences", "ListenProfile"]
