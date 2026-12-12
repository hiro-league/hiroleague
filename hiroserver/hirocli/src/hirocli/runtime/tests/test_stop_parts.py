"""The server's parts stop one by one (Ground B, phase 12): Hiro and the chat first, the control port last, each within
its own time; one that doesn't stop in time is named and the next stops all the same."""

from __future__ import annotations

import asyncio

import pytest

from hirocli.runtime import server_process as sp


def test_the_control_port_stops_last_and_an_unknown_part_before_it() -> None:
    order = sp.stop_order(["control port", "admin", "new part", "Hiro", "extension socket", "reply sender"])
    assert order == ["Hiro", "reply sender", "extension socket", "admin", "new part", "control port"]


def test_each_part_stops_in_turn_and_a_late_one_is_left_behind(caplog: pytest.LogCaptureFixture) -> None:
    asyncio.run(_in_turn(caplog))


async def _in_turn(caplog: pytest.LogCaptureFixture) -> None:
    stopped: list[str] = []

    async def part(name: str) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.append(name)
            raise

    async def stubborn() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:  # swallows its first cancel: a part that won't stop in time
            stopped.append("gateway (asked)")
        await asyncio.sleep(1)

    parts = {n: asyncio.ensure_future(part(n)) for n in ("control port", "Hiro", "admin")}
    parts["gateway"] = asyncio.ensure_future(stubborn())
    await asyncio.sleep(0)
    caplog.set_level("WARNING", logger="SERVER")
    late = await sp.stop_parts(parts, limit_s=0.2)
    assert stopped == ["Hiro", "gateway (asked)", "admin", "control port"]
    assert late == ["gateway"]
    assert any("didn't stop" in r.getMessage() and "gateway" in r.getMessage() for r in caplog.records)
    await parts["gateway"]


def test_a_services_rest_bounds_every_part() -> None:
    asyncio.run(_bounded())


async def _bounded() -> None:
    async def forever() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:  # swallows its first cancel: it would stop only later
            await asyncio.sleep(1)

    parts = {n: asyncio.ensure_future(forever()) for n in ("Hiro", "admin", "control port")}
    await asyncio.sleep(0)  # each part is running, not merely scheduled
    loop = asyncio.get_running_loop()
    started = loop.time()
    late = await sp.stop_parts(parts, limit_s=10, total_s=0.3)
    assert late == ["Hiro", "admin", "control port"]
    assert loop.time() - started < 1.5  # 0.1 s at least each once the rest is spent, never 10 s each
    await asyncio.gather(*parts.values())
