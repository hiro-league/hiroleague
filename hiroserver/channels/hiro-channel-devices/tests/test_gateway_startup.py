"""The devices channel and the core's own gateway starting beside it: a refused first connect is the start, not a fault
(lab night-proof, Debian 13: one warning at the server's start). A refusal later, or any other error, stays a warning."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import bridge

from hiro_channel_devices import plugin as devices


@pytest.fixture(autouse=True)
def core_logging():
    """The channel's lines through standard logging (caplog), per test: the lane's other tests reset the foundation,
    which puts structlog back as it was."""
    Logger.setup(console=False)
    yield
    bridge.unwire()


def _refused(url: str, **_kw: Any) -> Any:
    """The refusal of a port nothing listens on yet, injected: Windows takes about 2 s to report a real one."""
    raise ConnectionRefusedError(111, "Connect call failed ('127.0.0.1', 18081)")


async def _run_loop_for(channel: devices.DevicesChannel, seconds: float) -> list[str]:
    events: list[str] = []

    async def emit_event(event: str, data: dict[str, Any]) -> None:
        events.append(event)

    channel.emit_event = emit_event  # type: ignore[method-assign]
    task = asyncio.create_task(channel._run_gateway_loop())
    await asyncio.sleep(seconds)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return events


def _devices_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "DEVICES"]


@pytest.fixture
def channel(monkeypatch: pytest.MonkeyPatch) -> devices.DevicesChannel:
    monkeypatch.setattr(devices, "BACKOFF_BASE", 0.02)  # shorten the waits between tries
    monkeypatch.setattr(devices, "BACKOFF_MAX", 0.02)
    monkeypatch.setattr(devices.websockets, "connect", _refused)
    ch = devices.DevicesChannel()
    ch._gateway_url = "ws://127.0.0.1:18081"
    return ch


def test_a_refused_connect_while_the_gateway_starts_is_said_once_at_info(channel, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="DEVICES")
    events = asyncio.run(_run_loop_for(channel, 0.3))

    assert events.count("gateway_disconnected") >= 2  # it kept trying
    lines = _devices_lines(caplog)
    assert not [r for r in lines if r.levelno >= logging.WARNING]  # before: "Gateway error, reconnecting" each try
    waiting = [r for r in lines if "Gateway not listening yet" in r.getMessage()]
    assert len(waiting) == 1 and waiting[0].levelno == logging.INFO


def test_a_gateway_still_refusing_past_the_grace_is_a_warning(channel, caplog, monkeypatch) -> None:
    monkeypatch.setattr(devices, "GATEWAY_STARTUP_GRACE_SECONDS", 0.0)
    caplog.set_level(logging.DEBUG, logger="DEVICES")
    asyncio.run(_run_loop_for(channel, 0.1))

    warnings = [r for r in _devices_lines(caplog) if r.levelno == logging.WARNING]
    assert warnings and all("Gateway error, reconnecting" in r.getMessage() for r in warnings)


def test_a_refusal_after_the_gateway_answered_once_is_a_warning(channel, caplog) -> None:
    channel._connected_once = True  # the gateway was up, then went away: a real outage
    caplog.set_level(logging.DEBUG, logger="DEVICES")
    asyncio.run(_run_loop_for(channel, 0.1))

    assert [r for r in _devices_lines(caplog) if r.levelno == logging.WARNING]


@pytest.mark.parametrize(
    ("exc", "connected_once", "since_start_s", "starting"),
    [
        (ConnectionRefusedError(111, "Connect call failed"), False, 0.5, True),
        (ConnectionRefusedError(111, "Connect call failed"), False, devices.GATEWAY_STARTUP_GRACE_SECONDS, False),
        (ConnectionRefusedError(111, "Connect call failed"), True, 0.5, False),
        (RuntimeError("gateway rejected auth"), False, 0.5, False),
        (TimeoutError("timed out"), False, 0.5, False),
    ],
)
def test_gateway_still_starting(exc, connected_once, since_start_s, starting) -> None:
    assert devices.gateway_still_starting(exc, connected_once=connected_once, since_start_s=since_start_s) is starting
