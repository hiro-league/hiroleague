"""The permission gate's limits and where Hiro's messages go (``prefs.limits``, ``prefs.delivery``; Hiro Row 1 - Mind A).

The limits hold what Hiro starts on its own (a reminder check-in, later plan B's own topics): a moment a person chose
(their message, a due reminder) always passes, and so does an event whose importance is strong. Each limit is one rule
of the gate (``runtime/permission_gate.py``) with one setting here; Michel set the defaults (December 5, 2026). One set
for the house, applied to each person: the counts are each person's. A limit of 0 is off. The owner's to change.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .defaults import pref_field

# A time of the house's day, on a 24-hour clock
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"

DEFAULT_QUIET_FROM = "23:00"
DEFAULT_QUIET_TO = "07:00"
DEFAULT_GAP_HOURS = 4.0
DEFAULT_MOST_PER_DAY = 8
DEFAULT_MOST_UNANSWERED = 3
DEFAULT_MOST_SPENT = 0.20

SendTo = Literal["both", "whatsapp", "app"]


class LimitsPreferences(BaseModel):
    """The six limits of the permission gate, on the messages Hiro starts."""

    starts_nothing: bool = Field(
        default=False,
        title="Don't start conversations",
        description="Hiro starts nothing: reminder check-ins are not sent. Due reminders still arrive at their time.",
    )
    quiet_from: str = Field(
        default=DEFAULT_QUIET_FROM,
        pattern=TIME_PATTERN,
        title="Quiet hours start",
        description="A check-in that comes in quiet hours waits until they end. Due reminders still arrive.",
    )
    quiet_to: str = Field(
        default=DEFAULT_QUIET_TO,
        pattern=TIME_PATTERN,
        title="Quiet hours end",
        description="When quiet hours end. The same time as their start: no quiet hours.",
    )
    gap_hours: float = pref_field(
        default=DEFAULT_GAP_HOURS,
        ge=0,
        le=48,
        step=0.5,
        title="Gap between messages Hiro starts, in hours (per person)",
        description="The least time between two messages Hiro starts to one person. One that comes sooner waits. 0 = no gap.",
    )
    most_per_day: int = Field(
        default=DEFAULT_MOST_PER_DAY,
        ge=0,
        le=100,
        title="Most messages Hiro starts in a day (per person)",
        description="Counted for each person, the ones they answered included. Once reached, check-ins wait for the next day. 0 = no limit.",
    )
    most_unanswered: int = Field(
        default=DEFAULT_MOST_UNANSWERED,
        ge=0,
        le=100,
        title="Most left unanswered in a day (per person)",
        description="Messages Hiro started to one person that got no answer. Once this many are unanswered, check-ins wait for the "
        "next day. 0 = no limit.",
    )
    most_spent: float = pref_field(
        default=DEFAULT_MOST_SPENT,
        ge=0,
        le=100,
        step=0.01,
        title="Most spent on them in a day, in dollars (per person)",
        description="The AI cost of wording the messages Hiro starts to one person. Once reached, check-ins wait for the next day. "
        "0 = no limit.",
    )


class DeliveryPreferences(BaseModel):
    """Where a message Hiro starts is sent."""

    send_to: SendTo = Field(
        default="both",
        title="Send Hiro's messages to",
        description="Where a due reminder or a check-in reaches a person: WhatsApp, the chat of the device app, or "
        "both. It is kept in their conversation either way.",
    )
