"""A part that fails restarts (Ground plan, phase 3; Michel, Dec 3, 2026).

- One failed send stops nothing: a message the sink fails on is logged, and the next reply goes out. A hand-over to a
  channel whose connection closed, or that doesn't take it in time, is logged, never sent again, and the next goes on.
- A channel's program that stops on its own is started again, after growing waits, and given up on after the restarts
  the settings allow; one the core stops (switched off) is left alone; switched on again it gets a fresh count.
- The gateway gives up the same way, and a server part that ends with an error shows as stopped.

The plugin's processes are stand-ins (no program is run), and the waits are shortened.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.frames import Close

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.config import Config
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.runtime import builtin_gateway, extension_manager as em
from hirocli.runtime.extension_manager import ExtensionManager, _Connection
from hirocli.runtime.outbound_pipeline import OutboundPipeline
from hirocli.runtime.part_health import PartHealth, RestartWaits
from hirocli.runtime.request_handler import RequestHandler
from hirocli.runtime.server_process import _logged_part

QUICK = RestartWaits(first_s=0.01, longest_s=0.02, allowed=3)


@pytest.fixture(autouse=True)
def _quick_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restarts within a few hundredths of a second, and a process looked at as often."""
    monkeypatch.setattr(em.RestartWaits, "of", classmethod(lambda cls, prefs, slow=False: QUICK))
    monkeypatch.setattr(em, "_WATCH_EVERY_S", 0.01)


class _Proc:
    """A plugin's process: runs until it dies."""

    def __init__(self) -> None:
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode

    def die(self, code: int = 1) -> None:
        self.returncode = code


class _Starter:
    """Stands in for the starter: each start is a process that runs until the test ends it."""

    def __init__(self, fail_starts: int = 0) -> None:
        self.procs: list[_Proc] = []
        self.fail_starts = fail_starts
        self._current: dict[str, _Proc] = {}

    def end_leftovers(self) -> None: ...

    def running(self, name: str) -> bool:
        proc = self._current.get(name)
        return proc is not None and proc.poll() is None

    def current(self, name: str) -> _Proc | None:
        return self._current.get(name)

    def start(self, cfg: ChannelConfig, pairing_code: str) -> _Proc | None:
        if self.fail_starts:
            self.fail_starts -= 1
            return None
        proc = _Proc()
        self.procs.append(proc)
        self._current[cfg.name] = proc
        return proc

    def ended(self, name: str, proc: _Proc) -> None:
        if self._current.get(name) is proc:
            del self._current[name]

    def terminate(self, name: str) -> None:
        proc = self._current.pop(name, None)
        if proc is not None and proc.poll() is None:
            proc.die(0)

    def stop_all(self) -> None: ...


def _ctx(workspace: Path, **prefs: Any) -> SimpleNamespace:
    return SimpleNamespace(
        workspace_path=workspace,
        workspace_name="test",
        config=Config(extension_host="127.0.0.1"),
        stop_event=asyncio.Event(),
        device_names=SimpleNamespace(resolve=lambda device_id: device_id),
        log_dir=workspace / "logs",
        part_health=PartHealth(workspace),
        preferences=SimpleNamespace(current=SimpleNamespace(channels=ChannelsPreferences(**prefs))),
    )


def _manager(workspace: Path, starter: _Starter, **prefs: Any) -> ExtensionManager:
    ctx = _ctx(workspace, **prefs)
    manager = ExtensionManager(ctx, RequestHandler(ctx))  # type: ignore[arg-type]
    manager._starter = starter  # type: ignore[assignment]
    return manager


async def _wait_for(predicate: Any, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(0.01)


def _state(manager: ExtensionManager, name: str = "echo") -> str | None:
    part = manager._ctx.part_health.of(name)
    return part.state if part is not None else None


# -- a channel's program that stops on its own -----------------------------------------------------------------------


def test_a_program_that_stops_on_its_own_is_started_again(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="EXTENSIONS")

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()
        assert _state(manager) == "running"

        starter.procs[0].die(1)  # it crashed
        # The manager marks the part running just after the new process starts: wait for both, not the process alone
        # (under the check's parallel load the state could still read "restarting")
        await _wait_for(lambda: len(starter.procs) == 2 and _state(manager) == "running")
        assert starter.running("echo")
        manager._ctx.stop_event.set()

    asyncio.run(scenario())
    stopped = [r for r in caplog.records if "stopped on its own" in r.getMessage()]
    assert stopped and stopped[0].levelname == "WARNING"
    assert "restart 1 of 3" in stopped[0].getMessage()
    assert any("started again" in r.getMessage() for r in caplog.records)


def test_it_gives_up_after_the_restarts_allowed_and_switched_on_tries_again(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="EXTENSIONS")

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()
        for started in range(1, 4):  # three restarts in a row
            starter.procs[-1].die(1)
            await _wait_for(lambda started=started: len(starter.procs) == started + 1)
        starter.procs[-1].die(1)  # the fourth crash: it gives up
        await _wait_for(lambda: _state(manager) == "stopped")
        await asyncio.sleep(0.1)
        assert len(starter.procs) == 4  # never started a fifth time
        part = manager._ctx.part_health.of("echo")
        assert part.reason == "gave up after 3 restarts in a row"

        await manager.activate("echo")  # switched on again in the admin: a fresh count
        assert len(starter.procs) == 5
        assert _state(manager) == "running"
        starter.procs[-1].die(1)
        await _wait_for(lambda: len(starter.procs) == 6)
        manager._ctx.stop_event.set()

    asyncio.run(scenario())
    assert any("keeps stopping" in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)


def test_a_program_the_core_stops_is_left_alone(tmp_path: Path) -> None:
    """Switched off: the plugin ends by itself on the core's stop request, before the core lets go of its process."""

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()

        async def stop_request(_conn: Any) -> None:
            starter.procs[0].die(0)  # it answered extension.stop and ended
            await asyncio.sleep(0.1)  # the watch looks meanwhile

        manager._channel = lambda name: SimpleNamespace(name=name)  # type: ignore[method-assign]
        manager._stop_connection = stop_request  # type: ignore[method-assign]
        await manager.deactivate("echo")
        await asyncio.sleep(0.1)
        assert len(starter.procs) == 1
        assert _state(manager) is None  # off: no longer a part
        manager._ctx.stop_event.set()

    asyncio.run(scenario())


def test_a_program_switched_off_while_it_waits_is_not_started_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=False))  # switched off by the command
        starter.procs[0].die(1)
        await _wait_for(lambda: _state(manager) is None)
        await asyncio.sleep(0.1)
        assert len(starter.procs) == 1
        manager._ctx.stop_event.set()

    asyncio.run(scenario())


def test_a_program_that_couldnt_start_is_tried_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter(fail_starts=1)
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()
        assert not starter.procs
        # The process starts, then the part is marked running: wait for both (as above)
        await _wait_for(lambda: len(starter.procs) == 1 and _state(manager) == "running")
        manager._ctx.stop_event.set()

    asyncio.run(scenario())


def test_the_server_stopping_starts_nothing_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        await manager._start_enabled()
        manager._ctx.stop_event.set()
        starter.procs[0].die(0)  # the server's stop ended it
        await asyncio.sleep(0.1)
        assert len(starter.procs) == 1

    asyncio.run(scenario())


# -- one failed send stops nothing ----------------------------------------------------------------------------------


def _reply(text: str, channel: str = "whatsapp") -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(channel=channel, direction="outbound", sender_id="hiro", recipient_id="+100"),
        content=[ContentItem(content_type="text", body=text)],
    )


class _Sink:
    """Fails on its first frame, as a hand-over to a closed connection once did."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.calls = 0

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None:
        self.calls += 1
        if self.calls == 1:
            raise ConnectionClosed(Close(1006, ""), None)
        self.sent.append(message["content"][0]["body"])


def test_after_a_failed_send_the_next_reply_arrives(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="OUTBOUND")

    async def scenario() -> list[str]:
        sink = _Sink()
        pipeline = OutboundPipeline(_ctx(tmp_path), sink)  # type: ignore[arg-type]
        worker = asyncio.create_task(pipeline.run())
        await pipeline.enqueue(_reply("first"))
        await pipeline.enqueue(_reply("second"))
        await asyncio.wait_for(pipeline.queue.join(), 5)
        assert not worker.done()  # the sender still runs
        worker.cancel()
        return sink.sent

    assert asyncio.run(scenario()) == ["second"]
    failed = [r for r in caplog.records if "Not sent" in r.getMessage()]
    assert failed and failed[0].levelname == "ERROR"


class _Ws:
    """A channel's connection: `closed` first, `hangs` first, or takes every frame."""

    def __init__(self, first: str = "") -> None:
        self.first = first
        self.frames: list[str] = []
        self.closed = False

    async def send(self, frame: str) -> None:
        if self.first == "closed":
            self.first = ""
            raise ConnectionClosed(Close(1006, ""), None)
        if self.first == "hangs":
            self.first = ""
            await asyncio.Event().wait()  # the plugin stopped reading
        self.frames.append(frame)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = True


def _with_channel(manager: ExtensionManager, ws: _Ws) -> None:
    from datetime import UTC, datetime

    manager._connections["wa"] = _Connection(
        extension_id="wa", name="whatsapp", kind="channel", relays_chat=True, started_by_core=True, info={},
        ws=ws, connected_at=datetime.now(UTC), remote="127.0.0.1:1",  # type: ignore[arg-type]
    )


def test_a_hand_over_to_a_closed_connection_is_logged_and_the_next_goes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="EXTENSIONS")

    async def scenario() -> _Ws:
        manager = _manager(tmp_path, _Starter())
        ws = _Ws(first="closed")
        _with_channel(manager, ws)
        await manager.send_to_channel("whatsapp", _reply("first").model_dump(mode="json"))  # raises nothing
        await manager.send_to_channel("whatsapp", _reply("second").model_dump(mode="json"))
        return ws

    ws = asyncio.run(scenario())
    assert len(ws.frames) == 1 and "second" in ws.frames[0]
    closed = [r for r in caplog.records if "connection closed" in r.getMessage()]
    assert closed and closed[0].levelname == "WARNING"


def test_a_hand_over_that_hangs_ends_at_the_limit_and_is_not_sent_again(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="EXTENSIONS")

    async def scenario() -> tuple[_Ws, float]:
        manager = _manager(tmp_path, _Starter(), send_time_limit_s=1)
        ws = _Ws(first="hangs")
        _with_channel(manager, ws)
        began = time.monotonic()
        await manager.send_to_channel("whatsapp", _reply("first").model_dump(mode="json"))
        took = time.monotonic() - began
        await _wait_for(lambda: ws.closed)  # its connection is closed: the plugin signs in again
        return ws, took

    ws, took = asyncio.run(scenario())
    assert 0.9 <= took < 3
    assert ws.frames == []  # not sent again: it may have arrived
    late = [r for r in caplog.records if "didn't take it in 1 s" in r.getMessage()]
    assert late and late[0].levelname == "WARNING"


# -- the gateway, and a server part ---------------------------------------------------------------------------------


def test_the_gateway_gives_up_after_the_restarts_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builtin_gateway.RestartWaits, "of", classmethod(lambda cls, prefs, slow=False: QUICK))

    async def scenario() -> tuple[int, Any]:
        ctx = _ctx(tmp_path)
        gateway = builtin_gateway.BuiltinGateway(ctx)  # type: ignore[arg-type]
        runs = 0

        async def run_once() -> int:
            nonlocal runs
            runs += 1
            ctx.part_health.running(builtin_gateway.PART)
            return 1  # it stopped at once

        monkeypatch.setattr(gateway, "wanted", lambda: True)
        monkeypatch.setattr(gateway, "_stop_previous", lambda: None)
        monkeypatch.setattr(gateway, "_run_once", run_once)
        await asyncio.wait_for(gateway.run(), 5)  # it ends: it gave up
        return runs, ctx.part_health.of(builtin_gateway.PART)

    runs, part = asyncio.run(scenario())
    assert runs == 4  # the first run, then three restarts
    assert part.state == "stopped"
    assert part.reason == "gave up after 3 restarts in a row"


def test_a_server_part_that_ends_with_an_error_shows_as_stopped(tmp_path: Path) -> None:
    async def broken() -> None:
        raise RuntimeError("a bug")

    async def scenario() -> Any:
        ctx = _ctx(tmp_path)
        await _logged_part("reply sender", broken(), ctx)  # type: ignore[arg-type]
        return ctx.part_health.of("reply sender")

    part = asyncio.run(scenario())
    assert part.state == "stopped"
    assert part.reason == "it ended with an error"
