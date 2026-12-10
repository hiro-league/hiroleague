"""A stuck core (Ground B, phase 12): under the machine's service, a core whose main loop answers nothing past its
limit writes why and ends, so its service starts it again; run by hand it is left alone. Each end in a row for a stuck
loop waits twice as long; the start after one says so, and a clean end starts the row again."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from hirocli.domain.config import State, load_state, save_state
from hirocli.runtime import server_process as sp


class _Exited(Exception):
    pass


def test_under_a_service_a_stuck_core_writes_why_and_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    save_state(tmp_path, State(stuck_in_a_row=1))

    def exit_(code: int) -> None:
        raise _Exited(code)

    monkeypatch.setattr(sp.os, "_exit", exit_)
    with pytest.raises(_Exited) as ended:
        sp._stuck(tmp_path, True, 700.0, "graph.py:12 build_index")
    assert ended.value.args == (sp.STUCK_EXIT_CODE,)
    state = load_state(tmp_path)
    assert (state.last_end, state.stuck_in_a_row) == (sp.STUCK_LOOP, 2)


def test_run_by_hand_a_stuck_core_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("ERROR", logger="SERVER")
    monkeypatch.setattr(sp.os, "_exit", lambda code: pytest.fail("a core run by hand was ended"))
    sp._stuck(tmp_path, False, 700.0, "graph.py:12 build_index")
    assert load_state(tmp_path).last_end == ""
    assert any("left alone" in r.getMessage() for r in caplog.records)


def test_each_end_in_a_row_waits_twice_as_long() -> None:
    watcher = sp._Watcher()
    watcher.preferences = SimpleNamespace(current=SimpleNamespace(channels=SimpleNamespace(core_stuck_after_min=10)))
    assert watcher.limit_s() == 600
    watcher.in_a_row = 2
    assert watcher.limit_s() == 2400


def test_a_clean_end_starts_the_row_again() -> None:
    state = State(last_end=sp.STUCK_LOOP, stuck_in_a_row=3)
    sp._clean_end(state)
    assert (state.last_end, state.stuck_in_a_row) == ("", 0)
