"""The scheduler (Hiro Row 1 - Mind A, phase 5): one timer over the saved wake-up list.

- A wake-up kept across a restart: one whose time passed while the core was off runs once, at start, and goes.
- The timer sleeps until a wake-up set while it runs (from a thread, as a tool or a page does), with no polling.
- A repeating wake-up takes its next time from its own, or from now when that has passed.
- A part that sets its wake-up again while it runs keeps it; set again in the past, it waits a minute.
- A run that fails is one ERROR line with its traceback, and is tried again after a wait; nothing is lost.
- A run a stop cuts off stays in the list, and runs again at the next start.
- A wake-up of a part nobody registered stays in the list, with one warning.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_now

from hirocli.domain import wake_ups
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.events import get_domain_event_bus
from hirocli.domain.wake_ups import WakeUp
from hirocli.runtime.scheduler import Scheduler, retry_wait


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


async def _until(done: Callable[[], bool], timeout: float = 5.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not done():
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(0.02)
    return True


async def _with_scheduler(ws: Path, parts: dict[str, Callable[[str], Awaitable[None]]],
                          body: Callable[[Scheduler], Awaitable[Any]]) -> Any:
    """Run ``body`` beside a running scheduler over ``ws``, the bus carrying the list's changes, then stop it."""
    bus = get_domain_event_bus()
    bus.attach_loop(asyncio.get_running_loop())
    stop = asyncio.Event()
    scheduler = Scheduler(ws, stop)
    for part, handler in parts.items():
        scheduler.register(part, handler)
    running = asyncio.create_task(scheduler.run())
    try:
        return await body(scheduler)
    finally:
        stop.set()
        await asyncio.wait_for(running, timeout=5)
        bus.detach_loop()


def test_a_wake_up_that_passed_while_the_core_was_off_runs_once_at_start(ws: Path) -> None:
    wake_ups.set_wake_up(ws, "reminders", "look:1", utc_now() - timedelta(hours=3))
    woken: list[str] = []

    async def handler(purpose: str) -> None:
        woken.append(purpose)

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "reminders", "look:1") is None)
        await asyncio.sleep(0.2)  # time for a second run, which must not come

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    assert woken == ["look:1"]


def test_the_timer_sleeps_until_a_wake_up_set_while_it_runs(ws: Path) -> None:
    async def body(_s: Scheduler) -> float:
        arrived = asyncio.Event()

        async def handler(_purpose: str) -> None:
            arrived.set()

        _s.register("gate", handler)
        at = utc_now() + timedelta(seconds=1)
        await asyncio.to_thread(wake_ups.set_wake_up, ws, "gate", "review", at)  # from a thread, as a tool does
        await asyncio.wait_for(arrived.wait(), timeout=5)
        return (utc_now() - at).total_seconds()

    late = asyncio.run(_with_scheduler(ws, {}, body))
    assert -1.0 <= late < 2.0  # woken at its time (stored to the second), not a minute's tick later


def test_a_repeating_wake_up_takes_its_next_time_from_its_own_or_from_now(ws: Path) -> None:
    now = utc_now().replace(microsecond=0)
    wake_ups.set_wake_up(ws, "gate", "hourly", now - timedelta(minutes=10), every_s=3600)
    ran = wake_ups.get(ws, "gate", "hourly")
    assert ran is not None and wake_ups.finish(ws, ran, now) == "repeats"
    after = wake_ups.get(ws, "gate", "hourly")
    assert after is not None and after.at == now + timedelta(minutes=50)  # from its own time
    wake_ups.set_wake_up(ws, "gate", "hourly", now - timedelta(hours=5), every_s=3600)
    late = wake_ups.get(ws, "gate", "hourly")
    assert late is not None and wake_ups.finish(ws, late, now) == "repeats"
    again = wake_ups.get(ws, "gate", "hourly")
    assert again is not None and again.at == now + timedelta(hours=1)  # passed while off: once, then from now


def test_a_part_that_sets_its_wake_up_again_while_it_runs_keeps_it(ws: Path) -> None:
    wake_ups.set_wake_up(ws, "reminders", "look:2", utc_now() - timedelta(seconds=5))
    following = utc_now().replace(microsecond=0) + timedelta(hours=2)
    calls: list[str] = []

    async def handler(purpose: str) -> None:
        calls.append(purpose)
        await asyncio.to_thread(wake_ups.set_wake_up, ws, "reminders", purpose, following)

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: calls == ["look:2"])
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    kept = wake_ups.get(ws, "reminders", "look:2")
    assert kept is not None and kept.at == following


def test_a_part_that_sets_its_wake_up_again_in_the_past_waits_a_minute(ws: Path,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_wake_up(ws, "reminders", "look:3", utc_now() - timedelta(seconds=5))
    calls: list[str] = []

    async def handler(purpose: str) -> None:
        calls.append(purpose)
        await asyncio.to_thread(wake_ups.set_wake_up, ws, "reminders", purpose, utc_now() - timedelta(minutes=1))

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: "again in the past" in caplog.text)
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    assert calls == ["look:3"]  # never in a tight loop
    later = wake_ups.get(ws, "reminders", "look:3")
    assert later is not None and later.at > utc_now() + timedelta(seconds=30)


def test_a_failed_run_is_one_error_line_and_is_tried_again_later(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_wake_up(ws, "reminders", "look:4", utc_now() - timedelta(seconds=5))

    async def handler(_purpose: str) -> None:
        raise RuntimeError("the keeper broke")

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: any("failed" in r.getMessage() for r in caplog.records))
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    lines = [r for r in caplog.records if r.name == "SCHEDULER" and "waking" in r.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.ERROR and lines[0].exc_info is not None
    fields = getattr(lines[0], ATTRIBUTES)
    assert (fields["part"], fields["purpose"], fields["failures"]) == ("reminders", "look:4", 1)
    kept = wake_ups.get(ws, "reminders", "look:4")
    assert kept is not None and kept.at > utc_now() + timedelta(seconds=30)  # not lost: a minute later
    assert [retry_wait(n) for n in (1, 2, 3)] == [timedelta(minutes=1), timedelta(minutes=2), timedelta(minutes=4)]
    assert retry_wait(20) == timedelta(hours=1)


def test_a_run_a_stop_cuts_off_stays_and_runs_again_at_the_next_start(ws: Path) -> None:
    wake_ups.set_wake_up(ws, "reminders", "due:7", utc_now() - timedelta(seconds=5))
    started = []

    async def stuck(purpose: str) -> None:
        started.append(purpose)
        await asyncio.sleep(3600)  # a sending the stop cuts off

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: started == ["due:7"])

    asyncio.run(_with_scheduler(ws, {"reminders": stuck}, body))
    assert wake_ups.get(ws, "reminders", "due:7") is not None  # still in the list
    again: list[str] = []

    async def handler(purpose: str) -> None:
        again.append(purpose)

    async def body_again(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "reminders", "due:7") is None)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body_again))
    assert again == ["due:7"]


def test_a_wake_up_no_part_answers_stays_with_one_warning(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_wake_up(ws, "initiation", "think", utc_now() - timedelta(seconds=5))

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: "no part answers" in caplog.text)
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {}, body))
    assert wake_ups.get(ws, "initiation", "think") is not None
    assert sum("no part answers" in r.getMessage() for r in caplog.records) == 1


def test_finish_leaves_a_wake_up_set_again_meanwhile(ws: Path) -> None:
    wake_ups.set_wake_up(ws, "gate", "review", utc_now())
    seen = wake_ups.get(ws, "gate", "review")
    assert isinstance(seen, WakeUp)
    wake_ups.set_wake_up(ws, "gate", "review", utc_now() + timedelta(hours=1))
    assert wake_ups.finish(ws, seen, utc_now()) == "kept"
    assert wake_ups.get(ws, "gate", "review") is not None
