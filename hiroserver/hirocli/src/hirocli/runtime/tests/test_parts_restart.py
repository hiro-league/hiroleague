"""A part that fails restarts (Ground plan, phase 3; Michel, Dec 3, 2026).

- One failed send stops nothing: a message the sink fails on is logged, and the next reply goes out. A hand-over to a
  channel whose connection closed, or that doesn't take it in time, is logged, never sent again, and the next goes on.
- A channel's program that stops on its own is started again, after growing waits; past the restarts the settings
  allow it is down, the owner is told once, and it is tried for ever at the longest wait (Ground B, phase 6); once it
  has run a while it is back, and the owner is told; one the core stops (switched off) is left alone; switched on
  again (Start again) it gets a fresh count.
- The gateway never gives up the same way, and a server part that ends with an error shows as stopped.

The plugin's processes are stand-ins (no program is run), and the waits are shortened.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.frames import Close

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.config import Config, State, load_state, save_state, workspace_state_file
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.runtime import builtin_gateway, extension_manager as em, part_health
from hirocli.runtime.channel_links import ChannelLinks
from hirocli.runtime.extension_manager import ExtensionManager, _Connection
from hirocli.runtime.outbound_pipeline import OutboundPipeline
from hirocli.runtime.part_health import PartHealth, RestartWaits
from hirocli.runtime.request_handler import RequestHandler
from hirocli.runtime.server_process import _logged_part
from hirocli.runtime.state_file import StateFile

QUICK = RestartWaits(first_s=0.01, longest_s=0.02, allowed=3)


@pytest.fixture(autouse=True)
def _quick_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restarts within a few hundredths of a second, and a process looked at as often."""
    monkeypatch.setattr(em.RestartWaits, "of", classmethod(lambda cls, prefs, slow=False: QUICK))
    monkeypatch.setattr(em, "_WATCH_EVERY_S", 0.01)
    monkeypatch.setattr(em, "BACK_AFTER_S", 0.05)
    monkeypatch.setattr(builtin_gateway, "BACK_AFTER_S", 0.05)
    monkeypatch.setattr(part_health, "BACK_AFTER_S", 0.05)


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
        part_health=(health := PartHealth(workspace)),
        channel_links=ChannelLinks(workspace, StateFile(workspace), health),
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


def test_past_the_restarts_allowed_it_is_down_keeps_trying_and_the_owner_is_told(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Ground B, phase 6: it gave up after the restarts allowed, and phone chat stayed dead with nobody told
    caplog.set_level("INFO", logger="EXTENSIONS")
    told: list[tuple[str, str]] = []

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        manager._ctx.part_health.on_turn(lambda part, turn, wait_s: told.append((part, turn)))
        await manager._start_enabled()
        for started in range(1, 7):  # three restarts allowed, then on past them
            starter.procs[-1].die(1)
            await _wait_for(lambda started=started: len(starter.procs) == started + 1)
        assert told == [("echo", "down")]  # once, on the way in
        part = manager._ctx.part_health.of("echo")
        assert part is not None and part.state in ("down", "running")

        await _wait_for(lambda: told == [("echo", "down"), ("echo", "back")])  # it ran a while: back
        starter.procs[-1].die(1)  # a fresh crash after it was back is a restart again, not a notice
        await _wait_for(lambda: len(starter.procs) == 8)
        manager._ctx.stop_event.set()

    asyncio.run(scenario())
    down = [r for r in caplog.records if "keeps stopping" in r.getMessage()]
    assert len(down) == 1 and down[0].levelname == "WARNING"  # said once on the way in, each try after it is DEBUG


def test_start_again_while_down_gives_a_fresh_count(tmp_path: Path) -> None:
    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        manager._starter.start = _never_starts_after(starter, 1)  # type: ignore[method-assign]
        await manager._start_enabled()
        starter.procs[-1].die(1)
        await _wait_for(lambda: _state(manager) == "down")
        starter.fail_starts = 0
        manager._starter.start = starter.__class__.start.__get__(starter)  # type: ignore[method-assign]
        await manager.activate("echo")  # the admin's Start again
        assert _state(manager) == "running"
        assert manager._restarts.get("echo") is None  # a fresh count
        manager._ctx.stop_event.set()

    asyncio.run(scenario())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses to swap in a file another program holds open")
def test_a_state_file_another_program_holds_never_holds_up_the_restarts(tmp_path: Path) -> None:
    # The lab's Windows 10 (December 10, 2026): each change of a part's state rewrote the state file on the loop, and
    # with the file held its swap was tried again for about 2.75 s each time; the restarts stood still for 5 s
    save_state(tmp_path, State())
    held, free = threading.Event(), threading.Event()

    def hold() -> None:
        with open(workspace_state_file(tmp_path), "rb"):  # as an antivirus or `hiro status` holds it
            held.set()
            free.wait(10)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    held.wait()

    async def scenario() -> float:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        manager._starter.start = _never_starts_after(starter, 1)  # type: ignore[method-assign]
        await manager._start_enabled()
        started = time.monotonic()
        starter.procs[-1].die(1)
        await _wait_for(lambda: _state(manager) == "down")
        took = time.monotonic() - started
        free.set()  # the other program lets go: the newest state reaches the file
        await manager._ctx.part_health._state_file.saved()
        await _wait_for(lambda: load_state(tmp_path).parts.get("echo", SimpleNamespace(state="")).state == "down")
        manager._ctx.stop_event.set()
        return took

    try:
        took = asyncio.run(scenario())
    finally:
        free.set()
        holder.join(10)
    assert took < 1.0, f"the restarts waited {took:.2f} s on the state file"  # before: several seconds


def _never_starts_after(starter: _Starter, starts: int) -> Any:
    """The starter's start, which fails after its first `starts` starts (a program that can't start any more)."""
    real = starter.__class__.start.__get__(starter)

    def start(cfg: ChannelConfig, pairing_code: str) -> Any:
        if len(starter.procs) >= starts:
            return None
        return real(cfg, pairing_code)

    return start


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
        await asyncio.wait_for(pipeline.join(), 5)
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


def test_the_gateway_never_gives_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builtin_gateway.RestartWaits, "of", classmethod(lambda cls, prefs, slow=False: QUICK))
    told: list[str] = []

    async def scenario() -> tuple[int, Any]:
        ctx = _ctx(tmp_path)
        ctx.part_health.on_turn(lambda part, turn, wait_s: told.append(turn))
        gateway = builtin_gateway.BuiltinGateway(ctx)  # type: ignore[arg-type]
        runs = 0

        async def run_once() -> int:
            nonlocal runs
            runs += 1
            ctx.part_health.running(builtin_gateway.PART)
            if runs == 8:
                ctx.stop_event.set()  # the server stops: the only way it ends
            return 1  # it stopped at once

        monkeypatch.setattr(gateway, "wanted", lambda: True)
        monkeypatch.setattr(gateway, "_stop_previous", lambda: None)
        monkeypatch.setattr(gateway, "_run_once", run_once)
        await asyncio.wait_for(gateway.run(), 5)
        return runs, ctx.part_health.of(builtin_gateway.PART)

    runs, part = asyncio.run(scenario())
    assert runs == 8  # past the three restarts allowed, still tried
    assert told == ["down"]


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


# -- a part that stops answering (Ground B, phase 12) ----------------------------------------------------------------


class _HungProc(_Proc):
    """A program that runs on, its socket to the core gone: only ending its tree stops it."""

    _pids = iter(range(4000, 5000))

    def __init__(self) -> None:
        super().__init__()
        self.pid = next(self._pids)


def test_a_program_with_no_socket_past_the_silent_time_is_ended_and_started_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="EXTENSIONS")
    ended: list[int] = []

    class _Starter2(_Starter):
        def start(self, cfg: ChannelConfig, pairing_code: str) -> _Proc | None:
            proc = _HungProc()
            self.procs.append(proc)
            self._current[cfg.name] = proc
            return proc

    starter = _Starter2()

    def kill(pid: int, *, include_tree: bool = False) -> bool:
        assert include_tree  # its whole tree
        ended.append(pid)
        next(p for p in starter.procs if getattr(p, "pid", None) == pid).die(9)
        return True

    monkeypatch.setattr(em, "kill_process", kill)

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        manager = _manager(tmp_path, starter)
        monkeypatch.setattr(manager, "_channel_prefs", lambda: SimpleNamespace(silent_after_s=0.05))
        await manager._start_enabled()
        await _wait_for(lambda: len(starter.procs) == 2 and _state(manager) == "running")
        manager._ctx.stop_event.set()

    asyncio.run(scenario())
    assert ended and ended[0] == starter.procs[0].pid
    assert any("answers nothing" in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)
    assert any("stopped answering" in r.getMessage() for r in caplog.records)


def test_a_program_whose_socket_is_open_is_left_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(em, "kill_process", lambda *_a, **_k: pytest.fail("a live program was ended"))

    async def scenario() -> None:
        save_channel_config(tmp_path, ChannelConfig(name="echo", enabled=True))
        starter = _Starter()
        manager = _manager(tmp_path, starter)
        monkeypatch.setattr(manager, "_channel_prefs", lambda: SimpleNamespace(silent_after_s=0.05))
        monkeypatch.setattr(manager, "_channel", lambda name: object())  # its socket is there
        await manager._start_enabled()
        await asyncio.sleep(0.2)
        assert len(starter.procs) == 1 and starter.running("echo")
        manager._ctx.stop_event.set()

    asyncio.run(scenario())


def test_a_gateway_that_answers_no_check_is_ended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = threading.Event()

    class _Gw:
        pid = 4242
        returncode: int | None = None

        def wait(self) -> int:
            stopped.wait(5)
            self.returncode = -9
            return -9

    proc = _Gw()
    monkeypatch.setattr(builtin_gateway, "_start", lambda cmd, out: (proc, SimpleNamespace(terminate=lambda: None)))
    monkeypatch.setattr(builtin_gateway, "gateway_command", lambda ctx: ["hirogateway"])
    monkeypatch.setattr(builtin_gateway, "write_pid", lambda *a: None)
    monkeypatch.setattr(builtin_gateway, "remove_pid", lambda *a: None)
    monkeypatch.setattr(builtin_gateway, "CHECK_EVERY_S", 0.01)
    monkeypatch.setattr(builtin_gateway, "_answers", lambda port: False)

    async def scenario() -> tuple[int | None, bool]:
        ctx = _ctx(tmp_path)
        gateway = builtin_gateway.BuiltinGateway(ctx)  # type: ignore[arg-type]
        monkeypatch.setattr(gateway, "_channel_prefs", lambda: SimpleNamespace(silent_after_s=0.05))
        monkeypatch.setattr(gateway, "_stop", lambda p: stopped.set())
        code = await asyncio.wait_for(gateway._run_once(), 5)
        return code, gateway._hung

    code, hung = asyncio.run(scenario())
    assert hung and code == -9


def test_a_server_part_that_can_run_again_is_started_again(tmp_path: Path) -> None:
    """Ground B, phase 12: the runner, AI background work and the metrics end with an error and come back, as a
    channel does."""
    runs = 0

    async def flaky() -> None:
        nonlocal runs
        runs += 1
        if runs < 3:
            raise RuntimeError("a bug")
        await asyncio.Event().wait()  # the third run lasts

    async def scenario() -> Any:
        ctx = _ctx(tmp_path)
        task = asyncio.create_task(_logged_part("scheduler", flaky(), ctx, flaky))  # type: ignore[arg-type]
        await _wait_for(lambda: runs == 3)
        state = ctx.part_health.of("scheduler")
        task.cancel()
        return state

    part = asyncio.run(scenario())
    assert runs == 3 and part.state == "running"
