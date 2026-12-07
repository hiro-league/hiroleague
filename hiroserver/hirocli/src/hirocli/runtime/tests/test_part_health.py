"""The restart rule of a part that stops on its own, and its health as the status shows it (runtime/part_health.py)."""

from __future__ import annotations

from pathlib import Path

from hirocli.domain.channel_catalog import restarts_slowly
from hirocli.domain.config import load_state
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.runtime.part_health import BACK_AFTER_S, STEADY_S, PartHealth, RestartWaits, Restarts, part_words


def test_the_waits_double_up_to_the_longest_and_it_never_gives_up() -> None:
    # Ground B, phase 6: past the restarts allowed it gave up, and stayed down until Hiro restarted
    waits = RestartWaits(first_s=1, longest_s=4, allowed=5)
    restarts = Restarts()
    tries = []
    for _ in range(8):
        tries.append((restarts.after_stop(0.0, waits), restarts.down(waits)))
    assert tries == [(1, False), (2, False), (4, False), (4, False), (4, False), (4, True), (4, True), (4, True)]


def test_a_part_that_ran_a_while_starts_a_fresh_count() -> None:
    waits = RestartWaits(first_s=1, longest_s=60, allowed=2)
    restarts = Restarts()
    restarts.after_stop(0.0, waits)
    restarts.after_stop(0.0, waits)
    assert restarts.after_stop(STEADY_S, waits) == 1  # not a give-up: it ran ten minutes


def test_a_part_back_from_down_starts_a_fresh_count() -> None:
    waits = RestartWaits(first_s=1, longest_s=60, allowed=1)
    restarts = Restarts()
    restarts.after_stop(0.0, waits)
    restarts.after_stop(0.0, waits)
    assert restarts.down(waits)
    assert restarts.after_stop(BACK_AFTER_S, waits) == 1  # it ran long enough to be back: a restart, not down again
    assert not restarts.down(waits)


def test_switched_on_again_a_part_starts_a_fresh_count() -> None:
    waits = RestartWaits(first_s=1, longest_s=60, allowed=1)
    restarts = Restarts()
    restarts.after_stop(0.0, waits)
    restarts.after_stop(0.0, waits)
    assert restarts.down(waits)
    restarts.reset()
    assert restarts.after_stop(0.0, waits) == 1
    assert not restarts.down(waits)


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
    assert part_words({"state": "stopped", "reason": "it ended with an error"}) == "stopped: it ended with an error"
    down = part_words({"state": "down", "reason": "it keeps stopping, tried every 60 s",
                       "next_at": "2026-12-03T10:42:00Z"})
    assert down.startswith("down: it keeps stopping, tried every 60 s, next try ")


def test_the_owner_is_told_once_down_and_once_back(tmp_path: Path) -> None:
    told: list[tuple[str, str, float]] = []
    health = PartHealth(tmp_path)
    health.on_turn(lambda part, turn, wait_s: told.append((part, turn, wait_s)))

    health.running("devices")
    health.steady("devices")  # never down: nothing to tell
    health.down("devices", restarts=6, allowed=5, wait_s=60, reason="it keeps stopping, tried every 60 s")
    health.running("devices")  # a try
    health.down("devices", restarts=7, allowed=5, wait_s=60, reason="it keeps stopping, tried every 60 s")
    health.running("devices")
    assert told == [("devices", "down", 60)]  # once on the way in, and a start alone is not back
    assert load_state(tmp_path).parts["devices"].state == "running"

    health.steady("devices")  # it ran a while
    health.steady("devices")
    assert told == [("devices", "down", 60), ("devices", "back", 0.0)]
    assert not health.is_down("devices")


def test_a_part_switched_off_while_down_is_never_said_back(tmp_path: Path) -> None:
    told: list[str] = []
    health = PartHealth(tmp_path)
    health.on_turn(lambda part, turn, wait_s: told.append(turn))
    health.down("whatsapp", restarts=6, allowed=5, wait_s=600, reason="it keeps stopping, tried every 600 s")
    health.gone("whatsapp")
    health.steady("whatsapp")
    assert told == ["down"]


def test_a_failing_teller_never_stops_the_supervisor(tmp_path: Path) -> None:
    def broken(part: str, turn: str, wait_s: float) -> None:
        raise RuntimeError("a bug")

    health = PartHealth(tmp_path)
    health.on_turn(broken)
    health.down("gateway", restarts=6, allowed=5, wait_s=60, reason="it keeps stopping, tried every 60 s")
    assert load_state(tmp_path).parts["gateway"].state == "down"
