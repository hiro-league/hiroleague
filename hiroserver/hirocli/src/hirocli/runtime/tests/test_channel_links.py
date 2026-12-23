"""A channel's connection to its service: when it dropped, why, who is told and when it is back
(runtime/channel_links.py). The clock is the test's."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.config import load_state
from hirocli.runtime import channel_links
from hirocli.runtime.channel_links import TRYING, ChannelLinks, why_words
from hirocli.runtime.part_health import PartHealth
from hirocli.runtime.state_file import StateFile

OUTDATED = {"code": "client_outdated", "message": "this version is too old. Update Hiro; linking again won't help"}


class _Core:
    """A core's connections over one workspace, at a clock the test moves; ``start`` is a new run of the core."""

    def __init__(self, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.workspace = workspace
        self.now = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)
        monkeypatch.setattr(channel_links, "utc_now", lambda: self.now)
        self.told: list[tuple[Any, ...]] = []
        self.start()

    def start(self) -> None:
        self.health = PartHealth(self.workspace)
        self.links = ChannelLinks(self.workspace, StateFile(self.workspace), self.health)
        self.links.on_turn(lambda *turn: self.told.append(turn))

    def after(self, **time: float) -> None:
        self.now += timedelta(**time)


@pytest.fixture
def core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Core:
    return _Core(tmp_path, monkeypatch)


def test_a_long_outage_is_shown_told_once_and_told_when_back(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.after(hours=1)
    dropped = core.now
    core.links.status("whatsapp", "error", OUTDATED)
    assert core.links.down("whatsapp") is None  # a moment: it may reconnect
    core.after(minutes=3)
    link = core.links.down("whatsapp")
    assert link is not None and link.why == "This version is too old. Update Hiro; linking again won't help."
    core.links.look()
    assert core.told == []
    core.after(minutes=8)
    core.links.look()
    core.links.look()
    assert core.told == [("whatsapp", "down", dropped, None, link.why)]
    core.after(hours=30)
    core.links.status("whatsapp", "connected", {})
    assert core.told[1:] == [("whatsapp", "back", dropped, core.now, "")]
    assert core.links.down("whatsapp") is None
    # The messages sent during it, and only those, are told of the time away
    assert core.links.away_when("whatsapp", dropped + timedelta(hours=5)) == (dropped, core.now)
    assert core.links.away_when("whatsapp", dropped - timedelta(minutes=1)) is None


def test_a_short_drop_is_never_told(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.links.status("whatsapp", "disconnected", {})
    core.after(minutes=5)
    core.links.look()
    core.links.status("whatsapp", "connected", {})
    assert core.told == []
    assert core.links.away_when("whatsapp", core.now) is None


def test_a_channel_never_linked_has_no_outage(core: _Core) -> None:
    core.links.status("whatsapp", "disconnected", {})
    core.after(days=1)
    core.links.look()
    assert core.links.all_down() == {} and core.told == []


def test_an_outage_goes_on_across_restarts_and_is_told_once(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    dropped = core.now
    core.links.status("whatsapp", "error", OUTDATED)
    core.after(minutes=11)
    core.links.look()
    core.links.stopping()
    core.after(hours=5)
    core.start()
    core.links.status("whatsapp", "error", OUTDATED)
    core.after(minutes=11)
    core.links.look()
    assert len(core.told) == 1
    core.links.status("whatsapp", "connected", {})
    assert core.told[-1][:4] == ("whatsapp", "back", dropped, core.now)


def test_the_time_the_core_was_off_counts_and_a_quick_restart_says_nothing(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.after(minutes=1)
    core.links.stopping()
    core.after(seconds=10)
    core.start()
    assert core.links.down("whatsapp") is None
    core.links.status("whatsapp", "connected", {})
    assert core.told == []
    stopped = core.now
    core.links.stopping()
    core.after(hours=3)
    core.start()
    assert core.links.down("whatsapp") is None  # just started: it is given its time to connect
    core.links.status("whatsapp", "connected", {})
    assert core.told == [("whatsapp", "back", stopped, core.now, "")]


def test_a_power_cut_counts_from_when_it_was_last_seen(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.after(minutes=6)
    core.links.look()
    seen = core.now
    core.after(hours=2)
    core.start()  # no stop: the power went
    core.links.status("whatsapp", "connected", {})
    assert core.told == [("whatsapp", "back", seen, core.now, "")]


def test_switched_off_or_logged_out_on_purpose_is_no_outage(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.links.gone("whatsapp")
    core.links.status("whatsapp", "logged_out", {})
    core.after(hours=1)
    core.links.look()
    assert core.links.all_down() == {} and core.told == []
    core.links.status("whatsapp", "connected", {})
    core.links.only(["devices"])
    assert load_state(core.workspace).links == {}


def test_a_program_that_is_down_was_told_already(core: _Core) -> None:
    core.links.status("whatsapp", "connected", {})
    core.links.dropped("whatsapp", "Its program stopped.")
    core.health.down("whatsapp", restarts=6, allowed=5, wait_s=60, reason="it keeps stopping")
    core.after(minutes=11)
    core.links.look()
    core.links.status("whatsapp", "connected", {})
    assert core.told == []


def test_a_failing_notice_never_stops_the_channels_events(core: _Core, caplog: pytest.LogCaptureFixture) -> None:
    def fails(*_turn: Any) -> None:
        raise RuntimeError("no hub")

    core.links.on_turn(fails)
    core.links.status("whatsapp", "connected", {})
    core.links.status("whatsapp", "error", {})
    core.after(hours=1)
    core.links.status("whatsapp", "connected", {})
    assert core.links.down("whatsapp") is None
    assert "the owner couldn't be told a connection's state" in caplog.text


def test_the_services_own_error_text_never_reaches_a_person() -> None:
    assert why_words("error", {"reason": "503", "message": "<stream:error/>"}) == (
        "It couldn't connect. Press Reconnect in its settings.")
    assert why_words("reconnecting", {"backoff_s": 4}) == TRYING
