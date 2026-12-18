"""When a WhatsApp message carries Hiro's face (Hiro Row 1 - Body, phase 8).

Like a person's smiley: only when Hiro really feels something. Code decides, never a field the mind fills (Michel,
Dec 15, 2026): a feeling other than neutral, strong enough (the owner's level, ``prefs.feelings.whatsapp_face_strength``),
and not the face that chat just got.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from ...domain.expression import NEUTRAL, expression_in

# After a face, the same face isn't sent to that chat again for this long; another feeling's face goes
SAME_FACE_QUIET = timedelta(hours=1)


@dataclass(frozen=True)
class Sent:
    """The last face a chat got: its feeling, and when."""

    feeling: str
    at: datetime


def face_for(expression: Mapping[str, Any] | None, last: Sent | None, now: datetime,
             at_least: float) -> tuple[str, float] | None:
    """The feeling and strength whose face goes with a message that carries ``expression``, after ``last`` (the face
    the chat last got, None for none), when it is at least ``at_least`` strong; None when the message goes as words
    only. Pure."""
    read = expression_in({"expression": expression}) if expression else None
    # An expression may hold an action alone (the feeling unsure, or its switch off): no face to send
    if read is None or read.get("feeling", NEUTRAL) == NEUTRAL or read["strength"] < at_least:
        return None
    if last is not None and last.feeling == read["feeling"] and now - last.at < SAME_FACE_QUIET:
        return None
    return read["feeling"], read["strength"]


__all__ = ["SAME_FACE_QUIET", "Sent", "face_for"]
