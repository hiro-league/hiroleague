"""OneAtATime: one at a time per key, in arrival order; other keys run beside; a key is let go once nobody needs it."""

from __future__ import annotations

import asyncio

from hiro_commons.one_at_a_time import OneAtATime


def test_one_at_a_time_per_key_in_arrival_order_and_keys_side_by_side() -> None:
    line = OneAtATime()
    log: list[str] = []

    async def run(key: str, name: str, gate: asyncio.Event | None = None) -> None:
        async with line.hold(key):
            log.append(f"start {name}")
            if gate is not None:
                await gate.wait()
            await asyncio.sleep(0)
            log.append(f"end {name}")

    async def scenario() -> None:
        gate = asyncio.Event()
        first = asyncio.create_task(run("a", "a1", gate))
        await asyncio.sleep(0)
        waiting = [asyncio.create_task(run("a", name)) for name in ("a2", "a3")]
        other = asyncio.create_task(run("b", "b1"))
        await asyncio.sleep(0.01)
        assert line.busy("a") and log[:2] == ["start a1", "start b1"]  # b runs while a1 holds a
        gate.set()
        await asyncio.gather(first, other, *waiting)
        assert len(line) == 0  # let go once empty

    asyncio.run(scenario())
    a_only = [e for e in log if " a" in e]
    assert a_only == ["start a1", "end a1", "start a2", "end a2", "start a3", "end a3"]


def test_a_failing_holder_lets_the_next_one_in() -> None:
    line = OneAtATime()

    async def fail() -> None:
        async with line.hold("a"):
            raise RuntimeError("boom")

    async def scenario() -> bool:
        try:
            await fail()
        except RuntimeError:
            pass
        async with line.hold("a"):
            return True

    assert asyncio.run(scenario())
    assert len(line) == 0
