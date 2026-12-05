"""The restart rule of a part that stops on its own, and its health as the status shows it (runtime/part_health.py)."""

from __future__ import annotations

from pathlib import Path

from hirocli.domain.channel_catalog import restarts_slowly
from hirocli.domain.config import load_state
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.runtime.part_health import STEADY_S, PartHealth, RestartWaits, Restarts, part_words


def test_the_waits_double_up_to_the_longest_then_it_gives_up() -> None:
    waits = RestartWaits(first_s=1, longest_s=4, allowed=5)
    restarts = Restarts()
    assert [restarts.after_stop(0.0, waits) for _ in range(6)] == [1, 2, 4, 4, 4, None]
    assert restarts.in_a_row == 5


def test_a_part_that_ran_a_while_starts_a_fresh_count() -> None:
    waits = RestartWaits(first_s=1, longest_s=60, allowed=2)
    restarts = Restarts()
    restarts.after_stop(0.0, waits)
    restarts.after_stop(0.0, waits)
    assert restarts.after_stop(STEADY_S, waits) == 1  # not a give-up: it ran ten minutes


def test_switched_on_again_a_part_starts_a_fresh_count() -> None:
    waits = RestartWaits(first_s=1, longest_s=60, allowed=1)
    restarts = Restarts()
    restarts.after_stop(0.0, waits)
    assert restarts.after_stop(0.0, waits) is None
    restarts.reset()
    assert restarts.after_stop(0.0, waits) == 1


def test_whatsapp_takes_the_slow_waits_and_the_rest_the_quick_ones() -> None:
    prefs = ChannelsPreferences()
    assert RestartWaits.of(prefs, slow=True) == RestartWaits(30, 600, 5)
    assert RestartWaits.of(prefs) == RestartWaits(1, 60, 5)
    assert restarts_slowly("whatsapp")
    assert not restarts_slowly("devices")


def test_the_health_reaches_the_state_file_and_goes_with_the_server(tmp_path: Path) -> None:
    health = PartHealth(tmp_path)
    health.running("devices")
    health.restarting("whatsapp", restarts=2, allowed=5, wait_s=60, reason="it stopped on its own", exit_code=1)
    health.stopped("gateway", reason="gave up after 5 restarts in a row", restarts=5, exit_code=3)

    parts = load_state(tmp_path).parts
    assert parts["devices"].state == "running"
    assert parts["whatsapp"].state == "restarting"
    assert (parts["whatsapp"].restarts, parts["whatsapp"].restarts_allowed) == (2, 5)
    assert parts["whatsapp"].next_at is not None
    assert parts["gateway"].state == "stopped"
    assert parts["gateway"].exit_code == 3

    health.gone("whatsapp")  # switched off
    assert "whatsapp" not in load_state(tmp_path).parts
    health.clear()  # the server ends
    assert load_state(tmp_path).parts == {}


def test_a_part_in_words() -> None:
    assert part_words({"state": "running"}) == "running"
    words = part_words({"state": "restarting", "reason": "it stopped on its own", "restarts": 2,
                        "restarts_allowed": 5, "next_at": "2026-12-03T10:42:00Z"})
    assert words.startswith("restarting: it stopped on its own, restart 2 of 5 at ")
    assert words.endswith(("AM", "PM"))  # 12-hour, with its day
    assert part_words({"state": "stopped", "reason": "gave up after 5 restarts in a row"}) == (
        "stopped: gave up after 5 restarts in a row")
