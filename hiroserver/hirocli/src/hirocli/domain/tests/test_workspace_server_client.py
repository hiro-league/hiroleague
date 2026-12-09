"""A command's call to a core that is starting (domain/workspace_server_client.py): its pid is there, its port not yet."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from hirocli.domain import workspace_server_client as client


class _Clock:
    """The client's clock: each wait between tries moves it on, so a long start takes no real time."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _a_core_starting(monkeypatch: pytest.MonkeyPatch, *, opens_after_s: float, ends_after_s: float | None = None
                     ) -> _Clock:
    """A core whose pid is written and whose control port opens `opens_after_s` into its start (or that ends at
    `ends_after_s`). The client's clock and its HTTP client are stood in for, so the test waits for nothing."""
    clock = _Clock()
    monkeypatch.setattr(client.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(client.time, "sleep", clock.sleep)
    monkeypatch.setattr(client, "require_workspace_server_running", lambda path: None)
    monkeypatch.setattr(client, "workspace_server_invoke_url", lambda path: "http://127.0.0.1:1")
    monkeypatch.setattr(client, "control_headers", lambda path: {})
    monkeypatch.setattr(client, "core_runs_elsewhere",
                        lambda path: ends_after_s is None or clock.now < ends_after_s)

    class Answering:
        def __init__(self, **kwargs) -> None:
            pass

        def __enter__(self) -> Answering:
            return self

        def __exit__(self, *exc) -> None:
            return None

        def post(self, url: str, json: dict) -> httpx.Response:
            if clock.now < opens_after_s:
                raise httpx.ConnectError("refused")
            return httpx.Response(200, json={"result": {"saved": True}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(client.httpx, "Client", Answering)
    return clock


def test_a_save_waits_for_a_slow_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A fix: the pid is written before the settings load, so a save waits the whole start; 30 s failed it on a slow
    # start (a slow Windows 11 took 64 s)
    clock = _a_core_starting(monkeypatch, opens_after_s=90)
    out = client.post_invoke_sync(tmp_path, "preferences_update", {}, wait_seconds=client.STARTING_CORE_WAIT_S)
    assert out == {"saved": True} and clock.now >= 90


def test_a_core_that_ends_while_it_starts_is_not_waited_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _a_core_starting(monkeypatch, opens_after_s=1000, ends_after_s=5)
    with pytest.raises(RuntimeError, match="stopped while it was starting"):
        client.post_invoke_sync(tmp_path, "preferences_update", {}, wait_seconds=client.STARTING_CORE_WAIT_S)
    assert clock.now < 6
