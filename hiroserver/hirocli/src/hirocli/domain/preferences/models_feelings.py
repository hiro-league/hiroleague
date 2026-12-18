"""How Hiro's feeling is picked (``prefs.feelings``, Hiro Row 1 - Body, phase 5).

Two ways, the owner's choice, so both can be run on real conversations (Michel's call: extra fields can make a reply
lose focus):

- ``mind``: the mind names the feeling while it writes, in a field beside its words (``domain/expression.py``).
- ``model``: the mind writes plain words, and a decision model picks the feeling from the finished words
  (``services/feelings/picker.py``), through a decision profile (``models_decision.py``).

Whichever way names the feeling names the strip's sign and the action with it.

Either way a feeling is attached only to words the character wrote, and only while its feelings are on
(``Character.emotions_enabled``). A pick that is late, fails or is unsure leaves the message with no feeling; the
message is never held for it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .defaults import pref_field

FeelingWay = Literal["mind", "model"]
WAY_MIND: FeelingWay = "mind"
WAY_MODEL: FeelingWay = "model"


class FeelingsPreferences(BaseModel):
    """The way Hiro's feeling is picked, and the decision model's profile and limits."""

    way: FeelingWay = Field(
        default=WAY_MIND,
        title="How the feeling is picked",
        description="mind: Hiro names its feeling while it writes. model: a decision model picks it from what Hiro "
                    "wrote.",
    )
    profile: str | None = pref_field(
        decision_profile_ref=True,
        default=None,
        title="Decision profile",
        description="The decision model that picks the feeling when a decision model picks it.",
    )
    # A first guess from the trial (Dec 16, 2026): OpenAI's picks took 0.37 s at the median, 2.4 s at the slowest
    time_limit_s: float = Field(
        default=3.0,
        ge=0.5,
        le=30.0,
        title="Time limit (seconds)",
        description="Past it, the message goes without a feeling.",
    )
    # The choice is spread over 35 near feelings and "neutral" is one of them, so a fitting pick is often under 20%: at
    # 0.2 ordinary messages got no reaction (live, Dec 18, 2026); no pick of the trial's was under 10%
    min_probability: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        title="Lowest probability kept: feeling",
        description="A feeling picked less likely than this is left out, and the face stays at rest.",
    )
    # A floor of their own: with 7 signs or 8 actions to choose from (none included), the likeliest is always above 12%
    min_probability_extras: float = Field(
        default=0.2,
        ge=0.0,
        le=1.0,
        title="Lowest probability kept: sign and action",
        description="A sign or an action picked less likely than this is left out.",
    )
    # Michel's pick (Dec 16, 2026): never on every message, never two in a row
    strip_every: int = Field(
        default=4,
        ge=1,
        le=50,
        title="Strip sign at most one message in",
        description="A sign for the strip above Hiro's face shows only when none of the chat's last messages "
                    "before it had one: 4 is at most one message in four, never two in a row.",
    )
    # Laughing on the face is rarer than a sign: a first guess, tuned on real chats (Michel, Dec 17, 2026)
    action_every: int = Field(
        default=6,
        ge=1,
        le=50,
        title="Action at most one message in",
        description="An action on Hiro's face (laughing) plays only when none of the chat's last messages "
                    "before it had one: 6 is at most one message in six, never two in a row.",
    )
    # The four switches of the reaction and the reply (Michel, Dec 18, 2026): an experiment tried in day-to-day use
    # in every combination, set from the chat page's message options; removed once decided. Off skips the pick and its cost
    react_feeling: bool = Field(
        default=True,
        title="Reaction: feeling",
        description="Hiro's face reacts to the person's message while it thinks of its answer.",
    )
    react_action: bool = Field(
        default=True,
        title="Reaction: action",
        description="The reaction may bring an action on the face (laughing) while Hiro thinks.",
    )
    reply_feeling: bool = Field(
        default=True,
        title="Reply: feeling",
        description="Hiro's reply carries its own feeling, and the strip's sign.",
    )
    reply_action: bool = Field(
        default=True,
        title="Reply: action",
        description="Hiro's reply may bring an action on the face.",
    )
    # Michel's pick (Dec 18, 2026): 0.7, near "strongly" on the decision model's scale; at 0.8 no face had gone on live
    # in three days. Tuned on real chats, so advanced.
    whatsapp_face_strength: float = pref_field(
        advanced=True,
        default=0.7,
        ge=0.0,
        le=1.0,
        title="WhatsApp face from strength",
        description="A WhatsApp message whose feeling is at least this strong (0 to 1; 0.75 is strongly) is followed by "
                    "a picture of Hiro's face. Never for neutral, nor the same face to a chat twice within an hour.",
    )


__all__ = ["FeelingWay", "FeelingsPreferences", "WAY_MIND", "WAY_MODEL"]
