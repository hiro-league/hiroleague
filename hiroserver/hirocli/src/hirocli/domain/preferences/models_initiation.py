"""Initiation (``prefs.initiation``, Hiro Row 1 - Mind B): Hiro starts a conversation by itself. How often it wakes
for a person to decide, and the initiation turn's AI profile and prompt. The owner's to change. The whole feature is
switched in ``prefs.features`` (the ledger's ``initiation``); what Hiro starts is held to ``prefs.limits``."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import DEFAULT_INITIATION_PROMPT, pref_field

DEFAULT_WAKE_EVERY_MIN = 60


class InitiationPreferences(BaseModel):
    """The time trigger's frequency, and the initiation turn's AI profile and prompt."""

    wake_every_min: int = Field(
        default=DEFAULT_WAKE_EVERY_MIN,
        ge=5,
        le=2880,
        title="Wake frequency",
        description="How often Hiro wakes for each person to decide whether to start a conversation, in minutes.",
    )
    profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Initiation turn",
        description="The AI profile Hiro decides and writes its first message with. Empty = Hiro's chat profile.",
    )
    prompt: str = Field(default=DEFAULT_INITIATION_PROMPT, title="Initiation turn prompt")
