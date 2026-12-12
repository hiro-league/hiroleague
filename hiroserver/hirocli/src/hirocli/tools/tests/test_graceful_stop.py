"""The command's stop (Ground B, phase 12): it asks the core to stop with its mode, waits while the core's live work
runs (no limit of its own: a fix, it killed the core 10 s after the ask, which cut AI reviews), tells what it waits for
as that changes, then gives the parts their own time before stopping the process."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from hirocli.tools import server_control as ctrl

REVIEW = {"id": "1", "who": "CodeHiro", "kind": "ai_ask", "what": "AI ask for review", "name": "commit 3f2a1c"}


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"asked": None, "live": [], "alive": True, "clock": 0.0}

    def urlopen(req: Any, timeout: float = 0) -> None:
        state["asked"] = json.loads(req.data.decode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("hirocli.domain.workspace_server_client.control_headers", lambda _p: {})
    monkeypatch.setattr(ctrl, "live_work", lambda _p: list(state["live"]))
    monkeypatch.setattr(ctrl, "is_running", lambda _pid: state["alive"])
    monkeypatch.setattr(ctrl, "remove_pid", lambda *_a: None)

    def sleep(seconds: float) -> None:
        state["clock"] += seconds
        state["tick"](state)

    monkeypatch.setattr("time.sleep", sleep)
    monkeypatch.setattr("time.monotonic", lambda: state["clock"])
    return state


def test_a_stop_waits_while_the_work_runs_and_tells_what_it_waits_for(core: dict[str, Any]) -> None:
    core["live"] = [REVIEW]

    def tick(state: dict[str, Any]) -> None:
        if state["clock"] >= 900:  # a 15-minute review ends, then the core does
            state["live"] = []
        if state["clock"] >= 905:
            state["alive"] = False

    core["tick"] = tick
    told: list[list[dict[str, Any]]] = []
    assert ctrl.graceful_http_stop(7000, 42, Path("."), mode="wait", on_wait=told.append) is True
    assert core["asked"] == {"mode": "wait"} and told == [[REVIEW]]


def test_a_core_that_doesnt_end_after_its_work_is_stopped_as_a_process(core: dict[str, Any]) -> None:
    core["tick"] = lambda _s: None
    assert ctrl.graceful_http_stop(7000, 42, Path("."), mode="now") is False
    assert core["asked"] == {"mode": "now"} and core["clock"] > ctrl.PARTS_STOP_S
