"""When a WhatsApp message carries Hiro's face (Hiro Row 1 - Body, phase 8).

Like a person's smiley: only when Hiro really feels something. Code decides, never a field the mind fills (Michel,
Dec 15, 2026): a feeling other than neutral, strong enough, and not the face that chat just got. The level and the
quiet time are values, tuned on real chats.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from ...domain.expression import NEUTRAL, expression_in

# The feeling's strength from which its face goes
STRENGTH_AT_LEAST = 0.8
# After a face, the same face isn't sent to that chat again for this long; another feeling's face goes
SAME_FACE_QUIET = timedelta(hours=1)


@dataclass(frozen=True)
class Sent:
    """The last face a chat got: its feeling, and when."""

    feeling: str
    at: datetime


def face_for(expression: Mapping[str, Any] | None, last: Sent | None, now: datetime) -> tuple[str, float] | None:
    """The feeling and strength whose face goes with a message that carries ``expression``, after ``last`` (the face
    the chat last got, None for none); None when the message goes as words only. Pure."""
    read = expression_in({"expression": expression}) if expression else None
    if read is None or read["feeling"] == NEUTRAL or read["strength"] < STRENGTH_AT_LEAST:
        return None
    if last is not None and last.feeling == read["feeling"] and now - last.at < SAME_FACE_QUIET:
        return None
    return read["feeling"], read["strength"]


__all__ = ["SAME_FACE_QUIET", "STRENGTH_AT_LEAST", "Sent", "face_for"]
