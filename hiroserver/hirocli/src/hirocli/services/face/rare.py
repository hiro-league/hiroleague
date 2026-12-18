"""What code keeps rare in what Hiro expresses (Hiro Row 1 - Body): the strip's sign and the action on the face.

The mind, or the decision model when the owner chose it (``services/feelings/picker.py``), names a sign or an action
only when one fits what Hiro says strongly (``domain/expression.py``); code keeps each rare, so neither is on every
message (Michel, Dec 16 and 17, 2026): one shows only when none of the chat's last few messages of Hiro's carried one
of its kind. With ``every`` at 4, that is at most one message in four, and never two in a row
(``prefs.feelings.strip_every``, ``prefs.feelings.action_every``). An action brings its own sign to the strip (laughing
brings HA HA HA), so a message whose action is kept carries no sign of its own.

Actions are counted with Hiro's reactions (Hiro Row 1 - Body, phase 10): the reaction to a person's message and the
reply to it share one count, so an action shows in one of them, rarely, never rare times rare. The reaction, which
comes first, has the first chance; a reply whose reaction acted carries none. The rows read for it hold the person's
messages too (their reactions), so its window is in rows: :func:`action_rows`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

STRIP = "strip"
ACTION = "action"
# The action first: when it stays, the strip's sign goes (it brings its own)
RARE: tuple[str, ...] = (ACTION, STRIP)

# Why a part was left out
LATELY = "lately"
ACTION_HAS_ONE = "action_has_one"


def shows(before: Sequence[Mapping[str, Any] | None], every: int, key: str) -> bool:
    """Whether a part of this kind (``key``) goes with a message, after ``before``: the expressions of Hiro's messages
    in that chat, newest first (None for one with none). It does when none of the last ``every - 1`` carried one.
    Pure."""
    return not any(e and e.get(key) for e in before[: max(0, every - 1)])


def action_rows(every: int) -> int:
    """How many of the chat's last rows, both sides, the action's count reads: the reply's own reaction and the last
    ``every - 1`` exchanges (a person's message and Hiro's answer each). Pure."""
    return 2 * max(0, every - 1) + 1


def acts(acted: Sequence[Mapping[str, Any] | None], every: int) -> bool:
    """Whether an action may play now, after ``acted``: the chat's last rows of both sides, newest first, each a
    reply's expression or a person's message's reaction (:func:`action_rows` of them). Pure."""
    return not any(e and e.get(ACTION) for e in acted[: action_rows(every)])


def kept_rare(expression: dict[str, Any], before: Sequence[Mapping[str, Any] | None],
              every: Mapping[str, int], acted: Sequence[Mapping[str, Any] | None] | None = None
              ) -> list[tuple[str, str]]:
    """Leaves out of ``expression`` each rare part (:data:`RARE`) that one of the chat's last messages carried
    (``every``: the window for each), and the strip's sign when an action stays. ``acted``, when given, is what the
    action is counted on instead: the chat's last rows of both sides, newest first, each a reply's expression or a
    person's message's reaction (:func:`action_rows` of them). Returns what was left out, and why (:data:`LATELY`,
    :data:`ACTION_HAS_ONE`), in that order. Pure, but for ``expression``, which it changes."""
    out: list[tuple[str, str]] = []
    for key in RARE:
        if key == ACTION and acted is not None:
            if expression.get(key) and not acts(acted, every.get(key, 1)):
                expression.pop(key)
                out.append((key, LATELY))
            continue
        if expression.get(key) and not shows(before, every.get(key, 1), key):
            expression.pop(key)
            out.append((key, LATELY))
    if expression.get(ACTION) and expression.get(STRIP):
        expression.pop(STRIP)
        out.append((STRIP, ACTION_HAS_ONE))
    return out


__all__ = ["ACTION", "ACTION_HAS_ONE", "LATELY", "RARE", "STRIP", "action_rows", "acts", "kept_rare", "shows"]
