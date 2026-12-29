"""Initiation (``prefs.initiation``, Hiro Row 1 - Mind B): Hiro starts a conversation by itself. How often it wakes
for a person to decide, how long its wakes are kept, and the initiation turn's AI profile and prompt. The owner's to change. The whole feature is
switched in ``prefs.features`` (the ledger's ``initiation``); what Hiro starts is held to ``prefs.limits``."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import DEFAULT_INITIATION_PROMPT, pref_field

DEFAULT_WAKE_EVERY_MIN = 60
DEFAULT_WAKES_KEPT_DAYS = 30


class InitiationPreferences(BaseModel):
    """The time trigger's frequency, how long its wakes are kept, and the initiation turn's AI profile and prompt."""

    wake_every_min: int = Field(
        default=DEFAULT_WAKE_EVERY_MIN,
        ge=5,
        le=2880,
        title="Wake frequency",
        description=(
            "How often Hiro wakes for each person to decide whether to start a conversation, in minutes. "
            "Under 1 hour, Claude can reuse the last wake, which costs less."
        ),
    )
    wakes_kept_days: int = Field(
        default=DEFAULT_WAKES_KEPT_DAYS,
        ge=1,
        le=365,
        title="Keep wakes for, in days",
        description="How long each wake stays on the Conversation journeys page, with your note on it.",
    )
    profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Initiation turn",
        description="The AI profile Hiro decides and writes its first message with. Empty = the default profile.",
    )
    prompt: str = Field(default=DEFAULT_INITIATION_PROMPT, title="Initiation turn prompt")
