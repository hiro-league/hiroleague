"""The log store's pause: past the logs folder's limit with today's files alone, the other parts' lines are left out
for the rest of the day, said once a day per stream, and the pause ends by itself the next day."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES

from hirocli.services import log_store

DAY = date(2026, 12, 7)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[date]:
    today = [DAY]
    monkeypatch.setattr(log_store, "_today", lambda: today[0])
    return today


@pytest.fixture
def store(tmp_path: Path, clock: list[date]):
    s = log_store.start(tmp_path / "logs")
    yield s
    log_store.stop()


@pytest.fixture
def said(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger="LOG_STORE")
    return caplog


def _line(body: str) -> str:
    return json.dumps({"Timestamp": "2026-12-07T10:00:00Z", "SeverityText": "INFO", "SeverityNumber": 9,
                       "Body": body, "InstrumentationScope": "homehiro.ha", "Resource": {"service.name": "home"}})


def _bodies(folder: Path, stream: str) -> list[str]:
    return [json.loads(x)["Body"] for p in sorted(folder.glob(f"{stream}-*.jsonl"))
            for x in p.read_text(encoding="utf-8").splitlines()]


def _lines(caplog: pytest.LogCaptureFixture, words: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "LOG_STORE" and words in r.getMessage()]


def test_paused_the_lines_are_left_out_and_the_apps_place_still_moves(tmp_path: Path, store, said) -> None:
    log_store.pause_today(True)

    assert log_store.write("device", [_line("a phone's problem")]) == 0
    assert log_store.receive("app-home", [["2026-12-07:100", _line("one")], ["2026-12-07:200", _line("two")]]) \
        == "2026-12-07:200"

    folder = tmp_path / "logs"
    assert _bodies(folder, "device") == [] and _bodies(folder, "app-home") == []
    assert json.loads((folder / log_store.RECEIVED_FILE).read_text(encoding="utf-8")) == {"app-home": "2026-12-07:200"}


def test_one_warning_a_day_per_stream_with_the_count_so_far(store, said) -> None:
    log_store.pause_today(True)
    log_store.receive("app-home", [["2026-12-07:100", _line("one")], ["2026-12-07:200", _line("two")]])
    log_store.receive("app-home", [["2026-12-07:300", _line("three")]])
    log_store.write("device", [_line("a"), _line("b"), _line("c")])
    log_store.pause_today(True)  # the next hour's round: still the same pause

    log_store.write("device", [_line("d")])

    home = _lines(said, "app-home's lines left out today — the logs folder is past its limit")
    device = _lines(said, "device's lines left out today — the logs folder is past its limit")
    assert len(home) == 1 and len(device) == 1
    assert home[0].levelno == logging.WARNING
    assert getattr(home[0], ATTRIBUTES)["left_out"] == 2
    assert getattr(device[0], ATTRIBUTES)["left_out"] == 3


def test_the_pause_lifts_by_itself_the_next_day_and_says_how_many_were_left_out(tmp_path: Path, store, said,
                                                                                 clock: list[date]) -> None:
    log_store.pause_today(True)
    log_store.write("device", [_line("a"), _line("b")])

    clock[0] = date(2026, 12, 8)
    assert log_store.write("device", [_line("kept")]) == 1

    assert _bodies(tmp_path / "logs", "device") == ["kept"]
    (ended,) = _lines(said, "device's lines kept again")
    assert ended.levelno == logging.INFO
    assert getattr(ended, ATTRIBUTES)["left_out"] == 2
    assert "2 were left out" in ended.getMessage()


def test_lifted_by_the_keeper_the_lines_are_kept_again(tmp_path: Path, store, said) -> None:
    log_store.pause_today(True)
    log_store.write("device", [_line("a")])
    log_store.pause_today(False)
    log_store.pause_today(False)  # nothing more to say

    assert log_store.write("device", [_line("kept")]) == 1
    assert _bodies(tmp_path / "logs", "device") == ["kept"]
    assert len(_lines(said, "device's lines kept again")) == 1


def test_paused_again_the_same_day_a_stream_isnt_warned_twice(store, said) -> None:
    log_store.pause_today(True)
    log_store.write("device", [_line("a")])
    log_store.pause_today(False)
    log_store.pause_today(True)
    log_store.write("device", [_line("b")])

    assert len(_lines(said, "device's lines left out today")) == 1


def test_a_new_day_warns_again(store, said, clock: list[date]) -> None:
    log_store.pause_today(True)
    log_store.write("device", [_line("a")])
    clock[0] = date(2026, 12, 8)
    log_store.pause_today(True)  # still past the limit with the new day's files alone
    log_store.write("device", [_line("b")])

    assert len(_lines(said, "device's lines left out today")) == 2


def test_with_no_store_open_there_is_nothing_to_pause() -> None:
    log_store.stop()
    log_store.pause_today(True)  # no error: only the server keeps a store


def test_the_state_file_is_spared_by_the_folders_limit() -> None:
    assert log_store.RECEIVED_FILE in log_store.STATE_FILES
