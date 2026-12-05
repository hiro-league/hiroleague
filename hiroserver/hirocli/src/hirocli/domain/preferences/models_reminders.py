"""Each person's reminders (``prefs.reminders``, Hiro Row 1 - Mind A): the reminder agent's AI profile and its
prompt, and how many of a person's open reminders a new note is compared with. The owner's to change."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import DEFAULT_REMINDER_AGENT_PROMPT, pref_field

# A note is compared with this many of the person's open reminders, the nearest to its date: enough to find the one
# it repeats or changes, few enough to keep the agent's call short.
DEFAULT_COMPARE_COUNT = 12


class RemindersPreferences(BaseModel):
    """The reminder agent: its AI profile, its prompt, and how many reminders a note is compared with."""

    agent_profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Reminder agent",
        description="The AI profile that writes and looks after reminders. Empty = Hiro's chat profile.",
    )
    agent_prompt: str = Field(default=DEFAULT_REMINDER_AGENT_PROMPT, title="Reminder agent prompt")
    compare_count: int = pref_field(
        advanced=True,
        default=DEFAULT_COMPARE_COUNT,
        ge=1,
        le=50,
        title="Reminders a note is compared with",
        description="The open reminders nearest a new note's date that the agent reads, to tell a new reminder from "
        "one that exists.",
    )
