"""When the strip's sign goes with a message (Hiro Row 1 - Body, phase 6).

The mind names a sign only when one fits what it says strongly (``domain/expression.py``); code keeps it rare, so it
is never on every message (Michel, Dec 16, 2026): a sign shows only when none of the chat's last few messages of
Hiro's carried one. With ``every`` at 4 (``prefs.feelings.strip_every``), that is at most one message in four, and
never two in a row.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def strip_shows(before: Sequence[Mapping[str, Any] | None], every: int) -> bool:
    """Whether a sign goes with a message, after ``before``: the expressions of Hiro's messages in that chat, newest
    first (None for one with none). It does when none of the last ``every - 1`` carried a sign. Pure."""
    return not any(e and e.get("strip") for e in before[: max(0, every - 1)])


__all__ = ["strip_shows"]
