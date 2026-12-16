"""Decision profiles (``prefs.decision``): named decision models (Hiro Row 1 - Body, phase 5).

A decision model answers typed questions about a text (a choice among labelled options, a score on levels) with a
probability for every option, never free text: OpenAI's Decisions API, Google's Gemini Decision, Cloudflare's Clef,
the deciders OpenRouter serves, Ollama's on a home server. Its catalog kind is ``decision``.

A decision profile is the counterpart of a reranker profile (``models_search.py``): a model and its daily limit, and
nothing else, since a decision model takes no temperature, token limit or thinking. A use points at one through a
field marked ``decision_profile_ref`` (the feeling picker: ``feelings.profile``). The Catalog's Profiles tab edits
them (``save_skip``: the Preferences page never sends them). The model is checked for its form only, as the search
profiles' are.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from .defaults import daily_limit_field, pref_field
from .models_search import SEARCH_PROFILE_ID


class DecisionProfile(BaseModel):
    """One decision profile (module notes)."""

    label: str = Field(min_length=1, max_length=80, title="Name")
    # A catalog decision model ("openai:gpt-6-luna", "google:gemini-decision-2", "cloudflare:clef-flash")
    model: str = Field(min_length=3, title="Model")
    max_cost_day: float = daily_limit_field()  # a model on a home server is free

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        label = " ".join(value.split())
        if not label:
            raise ValueError("a decision profile needs a name")
        return label

    @field_validator("model")
    @classmethod
    def _model(cls, value: str) -> str:
        model = value.strip()
        provider, sep, name = model.partition(":")
        if not sep or not provider or not name.strip():
            raise ValueError(f"model must be provider:model, got {model!r}")
        return model


class DecisionPreferences(BaseModel):
    """``prefs.decision``: the decision profiles."""

    profiles: dict[str, DecisionProfile] = pref_field(save_skip=True, default_factory=dict)

    @model_validator(mode="after")
    def _validate_ids(self) -> "DecisionPreferences":
        for pid in self.profiles:
            if not SEARCH_PROFILE_ID.match(pid):
                raise ValueError(
                    f"decision profile id {pid!r} must be lowercase letters, digits, '-' or '_' (1–64 characters)"
                )
        return self


__all__ = ["DecisionPreferences", "DecisionProfile"]
