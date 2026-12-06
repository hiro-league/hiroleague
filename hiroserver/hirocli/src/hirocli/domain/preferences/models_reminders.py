"""Each person's reminders (``prefs.reminders``, Hiro Row 1 - Mind A): the reminder agent's AI profile and its
prompt, how many of a person's open reminders a new note is compared with, when each part of the day starts, and
whether a due reminder is worded by the character. The owner's to change."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .defaults import (
    DEFAULT_REMINDER_AGENT_PROMPT,
    DEFAULT_REMINDER_LOOK_PROMPT,
    DEFAULT_REMINDER_NOTE_PROMPT,
    pref_field,
)
from .models_limits import TIME_PATTERN

# A note is compared with this many of the person's open reminders, the nearest to its date: enough to find the one
# it repeats or changes, few enough to keep the agent's call short.
DEFAULT_COMPARE_COUNT = 12


class PartsOfDay(BaseModel):
    """When each part of the day starts, in the house's time: a reminder "in the morning" is brought up when the
    morning starts, and one with a date and no time too. Each part ends when the next starts."""

    morning: str = Field(default="06:00", pattern=TIME_PATTERN, title="Morning starts")
    afternoon: str = Field(default="12:00", pattern=TIME_PATTERN, title="Afternoon starts")
    evening: str = Field(default="17:00", pattern=TIME_PATTERN, title="Evening starts")
    night: str = Field(default="21:00", pattern=TIME_PATTERN, title="Night starts")


class RemindersPreferences(BaseModel):
    """The reminder agent: its AI profile, its prompt (shared, then one per case), and how many reminders a note is compared with."""

    agent_profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Reminder agent",
        description="The AI profile that writes and looks after reminders. Empty = Hiro's chat profile.",
    )
    # The prompt in three parts: every call sends the shared one, then its own case's
    agent_prompt: str = Field(default=DEFAULT_REMINDER_AGENT_PROMPT, title="Reminder agent prompt: shared")
    note_prompt: str = Field(default=DEFAULT_REMINDER_NOTE_PROMPT, title="Reminder agent prompt: a note from Hiro")
    look_prompt: str = Field(default=DEFAULT_REMINDER_LOOK_PROMPT, title="Reminder agent prompt: a next look")
    compare_count: int = pref_field(
        advanced=True,
        default=DEFAULT_COMPARE_COUNT,
        ge=1,
        le=50,
        title="Reminders a note is compared with",
        description="The open reminders nearest a new note's date that the agent reads, to tell a new reminder from "
        "one that exists.",
    )
    parts_of_day: PartsOfDay = Field(default_factory=PartsOfDay)
    wording: bool = pref_field(
        advanced=True,
        default=True,
        title="Due reminders in the character's words",
        description='On: the character words each due reminder and check-in, one AI call each. Off: they are sent '
        'in plain words. A reminder with "Hiro follows up" off is always plain.',
    )
