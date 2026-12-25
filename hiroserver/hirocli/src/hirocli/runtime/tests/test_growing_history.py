"""A reply's history while the person keeps writing (``chat_history.growing_window``).

- After a pause of more than 5 minutes it starts from the latest messages the setting holds; with none it keeps its
  first message and grows to twice the setting, then is cut back to it.
- So one turn's history starts with the turn's before it, which is what Claude can reuse.
- The setting's own window is always inside it: memory's search reads that much, and a message memory hasn't kept yet
  (up to a window of its extraction) never leaves it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from hirocli.domain.preferences import DEFAULT_MAX_HISTORY_MESSAGES, WorkspacePreferences
from hirocli.runtime.agent_graph.chat_history import growing_window, window

START = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
LIMIT = DEFAULT_MAX_HISTORY_MESSAGES


def _row(ext: str, by: str, at: datetime) -> dict[str, Any]:
    return {"external_id": ext, "sender_type": by, "body": ext, "created_at": at.isoformat(), "metadata": {}}


def _chat(minutes: list[float]) -> tuple[list[dict[str, Any]], list[datetime]]:
    """A chat whose person writes at each of ``minutes``, answered 10 seconds later."""
    times = [START + timedelta(minutes=m) for m in minutes]
    return [row for n, at in enumerate(times)
            for row in (_row(f"u{n}", "user", at), _row(f"a{n}", "agent", at + timedelta(seconds=10)))], times


def _shown(minutes: list[float], limit: int = LIMIT) -> list[list[str]]:
    """What each turn's history shows, turn by turn."""
    rows, times = _chat(minutes)
    return [[r["external_id"] for r in growing_window(rows[:2 * n], limit, at)] for n, at in enumerate(times)]


def test_it_grows_from_25_to_50_while_the_person_keeps_writing_then_is_cut_back() -> None:
    sizes = [len(shown) for shown in _shown([float(n) for n in range(45)])]
    assert LIMIT == 25
    assert sizes[:26] == [2 * n for n in range(26)]  # from nothing to 50
    # Past 50, back to the latest whole exchanges within 25, and growing again from there
    assert sizes[26:40] == [24, *range(26, 51, 2)] and sizes[40] == 24


def test_each_turn_starts_with_the_turn_before_until_the_cut() -> None:
    turns = _shown([float(n) for n in range(45)])
    kept = [n for n in range(1, len(turns)) if turns[n][:len(turns[n - 1])] == turns[n - 1]]
    assert [n for n in range(1, len(turns)) if n not in kept] == [26, 40]


@pytest.mark.parametrize("pause, size", [(5.0, 42), (5.1, 24)])
def test_a_pause_of_more_than_5_minutes_starts_from_the_latest_25_again(pause: float, size: int) -> None:
    minutes = [float(n) for n in range(21)]
    assert len(_shown([*minutes, 20 + pause])[-1]) == size


def test_the_turns_after_a_pause_keep_the_start_it_gave_them() -> None:
    after = _shown([*[float(n) for n in range(21)], 40.0, 41.0, 42.0])[-3:]
    assert [len(shown) for shown in after] == [24, 26, 28]
    assert after[1][:24] == after[0] and after[2][:26] == after[1]


def test_what_hiro_sends_on_his_own_makes_no_pause_and_ends_none() -> None:
    rows, _ = _chat([0.0, 1.0, 2.0])
    rows.append(_row("reminder", "agent", START + timedelta(minutes=6)))
    # 4.5 minutes after the person's own last message, with a reminder between: all of it is still shown
    assert len(growing_window(rows, 4, START + timedelta(minutes=6.5))) == 7
    # 6 minutes after it: a pause, though the reminder came 2 minutes ago
    paused = growing_window(rows, 4, START + timedelta(minutes=8))
    assert [r["external_id"] for r in paused] == ["u2", "a2", "reminder"]


def test_what_a_skill_in_use_keeps_stays_beyond_the_window() -> None:
    rows, _ = _chat([0.0, 10.0, 20.0, 30.0])
    shown = growing_window(rows, 2, START + timedelta(minutes=40), keep={"u1"})
    assert [r["external_id"] for r in shown] == ["u1", "a1", "u3", "a3"]


def test_the_latest_25_are_always_its_last_and_hold_what_memory_has_not_kept_yet() -> None:
    # Pauses of every length, and the setting's window worked out for the same turn
    minutes = [0.0]
    for n in range(120):
        minutes.append(minutes[-1] + (0.5, 1, 7, 2, 0.2, 4.9)[n % 6 if n % 17 else 2])
    rows, times = _chat(minutes)
    for n, asked in enumerate(times):
        latest = window(rows[:2 * n], LIMIT)
        shown = growing_window(rows[:2 * n], LIMIT, asked)
        assert shown[len(shown) - len(latest):] == latest and len(shown) <= 2 * LIMIT
    # Memory keeps a conversation 8 messages of the person's at a time: what waits for the next save is in the 25
    assert 2 * WorkspacePreferences().memory.extraction.window_turns <= LIMIT
