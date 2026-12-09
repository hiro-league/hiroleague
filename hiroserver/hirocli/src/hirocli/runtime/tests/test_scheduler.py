"""The runner (Hiro Row 1 - Mind A, phase 5; the job table, Ground B phase 10): one timer over the saved job table.

- A wake-up kept across a restart: one whose time passed while the core was off runs once, at start, and goes.
- The timer sleeps until a wake-up set while it runs (from a thread, as a tool or a page does), with no polling.
- A repeating wake-up takes its next time from its own, or from now when that has passed.
- A part that sets its wake-up again while it runs keeps it; set again in the past, it waits a minute.
- A run that fails is one ERROR line with its traceback, and is tried again after a wait; nothing is lost.
- A run a stop cuts off stays in the list, and runs again at the next start.
- A wake-up of a part nobody registered stays in the list, with one warning.
- The job's rules (Ground B phase 10): failures are counted in the table, a run a stop cut off included; a job with no
  tries left ends as its part registered (kept as failed, skipped, or never given up, the owner told once); a part's
  "later" counts no failure; a run after a stop goes on from the step it recorded; the owner's Run again and Clear.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_now

from hirocli.domain import wake_ups
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.events import get_domain_event_bus
from hirocli.domain.wake_ups import CUT_OFF, Job
from hirocli.runtime.scheduler import (
    KEPT,
    NEVER,
    SKIP,
    UNEXPECTED,
    JobFailed,
    JobRun,
    Later,
    Registration,
    Scheduler,
    retry_wait,
)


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


Handler = Callable[[JobRun], Awaitable[Any]]


async def _with_scheduler(ws: Path, parts: dict[str, Handler], body: Callable[[Scheduler], Awaitable[Any]],
                          started: datetime | None = None, **terms: Any) -> Any:
    """Run ``body`` beside a running runner over ``ws``, the bus carrying the table's changes, then stop it; each
    part registers with ``terms``."""
    bus = get_domain_event_bus()
    bus.attach_loop(asyncio.get_running_loop())
    stop = asyncio.Event()
    # A process started after any run a test left marked (a stop cut it off), unless the test says when
    scheduler = Scheduler(ws, stop, started=started or utc_now() + timedelta(seconds=2))
    for part, handler in parts.items():
        scheduler.register(part, handler, label=part.title(), **terms)
    running = asyncio.create_task(scheduler.run())
    try:
        return await body(scheduler)
    finally:
        stop.set()
        await asyncio.wait_for(running, timeout=5)
        bus.detach_loop()


def test_a_wake_up_that_passed_while_the_core_was_off_runs_once_at_start(ws: Path) -> None:
    wake_ups.set_job(ws, "reminders", "look:1", utc_now() - timedelta(hours=3))
    woken: list[str] = []

    async def handler(run: JobRun) -> None:
        woken.append(run.purpose)

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "reminders", "look:1") is None)
        await asyncio.sleep(0.2)  # time for a second run, which must not come

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    assert woken == ["look:1"]


def test_the_timer_sleeps_until_a_wake_up_set_while_it_runs(ws: Path) -> None:
    async def body(_s: Scheduler) -> float:
        arrived = asyncio.Event()

        async def handler(_run: JobRun) -> None:
            arrived.set()

        _s.register("gate", handler, label="Gate")
        at = utc_now() + timedelta(seconds=1)
        await asyncio.to_thread(wake_ups.set_job, ws, "gate", "review", at)  # from a thread, as a tool does
        await asyncio.wait_for(arrived.wait(), timeout=5)
        return (utc_now() - at).total_seconds()

    late = asyncio.run(_with_scheduler(ws, {}, body))
    assert -1.0 <= late < 2.0  # woken at its time (stored to the second), not a minute's tick later


def test_a_repeating_wake_up_takes_its_next_time_from_its_own_or_from_now(ws: Path) -> None:
    now = utc_now().replace(microsecond=0)
    wake_ups.set_job(ws, "gate", "hourly", now - timedelta(minutes=10), every_s=3600)
    ran = wake_ups.get(ws, "gate", "hourly")
    assert ran is not None and wake_ups.finish(ws, ran, now) == "repeats"
    after = wake_ups.get(ws, "gate", "hourly")
    assert after is not None and after.at == now + timedelta(minutes=50)  # from its own time
    wake_ups.set_job(ws, "gate", "hourly", now - timedelta(hours=5), every_s=3600)
    late = wake_ups.get(ws, "gate", "hourly")
    assert late is not None and wake_ups.finish(ws, late, now) == "repeats"
    again = wake_ups.get(ws, "gate", "hourly")
    assert again is not None and again.at == now + timedelta(hours=1)  # passed while off: once, then from now


def test_a_part_that_sets_its_wake_up_again_while_it_runs_keeps_it(ws: Path) -> None:
    wake_ups.set_job(ws, "reminders", "look:2", utc_now() - timedelta(seconds=5))
    following = utc_now().replace(microsecond=0) + timedelta(hours=2)
    calls: list[str] = []

    async def handler(run: JobRun) -> None:
        calls.append(run.purpose)
        await asyncio.to_thread(wake_ups.set_job, ws, "reminders", run.purpose, following)

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: calls == ["look:2"])
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    kept = wake_ups.get(ws, "reminders", "look:2")
    assert kept is not None and kept.at == following


def test_a_part_that_sets_its_wake_up_again_in_the_past_waits_a_minute(ws: Path,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_job(ws, "reminders", "look:3", utc_now() - timedelta(seconds=5))
    calls: list[str] = []

    async def handler(run: JobRun) -> None:
        calls.append(run.purpose)
        await asyncio.to_thread(wake_ups.set_job, ws, "reminders", run.purpose, utc_now() - timedelta(minutes=1))

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: "again in the past" in caplog.text)
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    assert calls == ["look:3"]  # never in a tight loop
    later = wake_ups.get(ws, "reminders", "look:3")
    assert later is not None and later.at > utc_now() + timedelta(seconds=30)


def test_a_failed_run_is_one_error_line_and_is_tried_again_later(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_job(ws, "reminders", "look:4", utc_now() - timedelta(seconds=5))

    async def handler(_run: JobRun) -> None:
        raise RuntimeError("the keeper broke")

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: any("failed" in r.getMessage() for r in caplog.records))
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body))
    lines = [r for r in caplog.records if r.name == "SCHEDULER" and "Runner:" in r.getMessage() and "failed" in r.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.ERROR and lines[0].exc_info is not None
    fields = getattr(lines[0], ATTRIBUTES)
    assert (fields["part"], fields["purpose"]) == ("reminders", "look:4")
    kept = wake_ups.get(ws, "reminders", "look:4")
    assert kept is not None and kept.at > utc_now() + timedelta(seconds=30)  # not lost: a minute later
    assert (kept.failures, kept.last_error) == (1, UNEXPECTED)  # counted in the table; no exception text shown
    assert [retry_wait(n) for n in (1, 2, 3)] == [timedelta(minutes=1), timedelta(minutes=2), timedelta(minutes=4)]
    assert retry_wait(20) == timedelta(hours=1)


def test_a_run_a_stop_cuts_off_stays_and_runs_again_at_the_next_start(ws: Path) -> None:
    wake_ups.set_job(ws, "reminders", "due:7", utc_now() - timedelta(seconds=5))
    started = []

    async def stuck(run: JobRun) -> None:
        started.append(run.purpose)
        await asyncio.sleep(3600)  # a sending the stop cuts off

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: started == ["due:7"])

    asyncio.run(_with_scheduler(ws, {"reminders": stuck}, body))
    assert wake_ups.get(ws, "reminders", "due:7") is not None  # still in the list
    again: list[str] = []

    async def handler(run: JobRun) -> None:
        again.append(run.purpose)

    async def body_again(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "reminders", "due:7") is None)

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body_again))
    assert again == ["due:7"]


def test_a_wake_up_no_part_answers_stays_with_one_warning(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_job(ws, "initiation", "think", utc_now() - timedelta(seconds=5))

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: "no part answers" in caplog.text)
        await asyncio.sleep(0.2)

    asyncio.run(_with_scheduler(ws, {}, body))
    assert wake_ups.get(ws, "initiation", "think") is not None
    assert sum("no part answers" in r.getMessage() for r in caplog.records) == 1


def test_finish_leaves_a_wake_up_set_again_meanwhile(ws: Path) -> None:
    wake_ups.set_job(ws, "gate", "review", utc_now())
    seen = wake_ups.get(ws, "gate", "review")
    assert isinstance(seen, Job)
    wake_ups.set_job(ws, "gate", "review", utc_now() + timedelta(hours=1))
    assert wake_ups.finish(ws, seen, utc_now()) == "kept"
    assert wake_ups.get(ws, "gate", "review") is not None


# -- the job's rules (Ground B phase 10) ---------------------------------------------------------------------------------


def _runs(ws: Path) -> list[dict[str, Any]]:
    from hirocli.domain.data_store import data_db_path
    from hiro_commons.sqlite import opened

    with opened(data_db_path(ws)) as conn:
        cols = [c[1] for c in conn.execute("PRAGMA table_info(wake_up_runs)")]
        return [dict(zip(cols, r, strict=True)) for r in conn.execute("SELECT * FROM wake_up_runs ORDER BY id")]


def _due_again(ws: Path, part: str, purpose: str) -> None:
    """Skip a failed job's wait, as if it had passed."""
    job = wake_ups.get(ws, part, purpose)
    assert job is not None
    wake_ups.put_off(ws, job, utc_now() - timedelta(seconds=1))
    wake_ups.tell(ws)


def test_a_run_a_stop_cut_off_counts_a_failure_and_goes_on_from_its_step(ws: Path) -> None:
    wake_ups.set_job(ws, "upgrades", "net", utc_now() - timedelta(seconds=5), what="Upgrade NetHiro",
                     data={"install": 7})
    started: list[str] = []

    async def stuck(run: JobRun) -> None:
        await run.finished("unpacked")
        started.append(run.step)
        await asyncio.sleep(3600)  # the stop cuts it off

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: started == ["unpacked"])

    asyncio.run(_with_scheduler(ws, {"upgrades": stuck}, body))
    cut = wake_ups.get(ws, "upgrades", "net")
    assert cut is not None and cut.running_since is not None and cut.step == "unpacked"
    seen: list[tuple[str, dict[str, Any], int]] = []

    async def handler(run: JobRun) -> None:
        current = wake_ups.get(ws, "upgrades", "net")
        seen.append((run.step, run.data, current.failures if current else -1))

    async def body_again(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "upgrades", "net") is None)

    asyncio.run(_with_scheduler(ws, {"upgrades": handler}, body_again))
    assert seen == [("unpacked", {"install": 7}, 1)]  # its step and data; the stop counted as one failure
    outcomes = [(r["outcome"], r["step"], r["error"], r["what"]) for r in _runs(ws)]
    assert outcomes == [("cut off", "unpacked", CUT_OFF, "Upgrade NetHiro"), ("done", "unpacked", "", "Upgrade NetHiro")]


def test_a_job_kept_as_failed_waits_for_the_owner_who_runs_it_again_or_clears_it(ws: Path) -> None:
    wake_ups.set_job(ws, "knowledge", "import:1", utc_now() - timedelta(seconds=5), what="Import recipes")

    async def handler(_run: JobRun) -> None:
        raise JobFailed("The embedding model is not downloaded")

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: (j := wake_ups.get(ws, "knowledge", "import:1")) is not None and j.failed)
        assert wake_ups.due(ws, utc_now() + timedelta(days=1)) == []  # a failed job waits for the owner

    asyncio.run(_with_scheduler(ws, {"knowledge": handler}, body, allowed=1, ending=KEPT))
    failed = wake_ups.get(ws, "knowledge", "import:1")
    assert failed is not None and failed.last_error == "The embedding model is not downloaded"
    assert [r["outcome"] for r in _runs(ws)] == ["gave up"]
    assert wake_ups.run_again(ws, "knowledge", "import:1", utc_now())
    again = wake_ups.get(ws, "knowledge", "import:1")
    assert again is not None and (again.failed, again.failures) == (False, 0)
    assert not wake_ups.clear_failed(ws, "knowledge", "import:1")  # only a job that ended is cleared
    wake_ups.end_failed(ws, "knowledge", "import:1")
    assert wake_ups.clear_failed(ws, "knowledge", "import:1") and wake_ups.get(ws, "knowledge", "import:1") is None


def test_a_job_its_part_skips_is_removed_with_a_warning(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_job(ws, "memory", "save:1", utc_now() - timedelta(seconds=5))

    async def handler(_run: JobRun) -> None:
        raise JobFailed("The AI answered with no facts")

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: wake_ups.get(ws, "memory", "save:1") is None)

    asyncio.run(_with_scheduler(ws, {"memory": handler}, body, allowed=1, ending=SKIP))
    assert [r["outcome"] for r in _runs(ws)] == ["skipped"]
    assert any(r.levelno == logging.WARNING and "skipped" in r.getMessage() for r in caplog.records)


def test_a_stop_while_a_job_ends_waits_for_its_ending_and_the_owner_is_still_told(
    ws: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The lab's race (Ground B): a stop cancelled a job in the middle of its ending, after its table change, and
    its warning and the owner's notice were lost. A job in its handler is still cut off; one ending finishes."""
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    wake_ups.set_job(ws, "knowledge", "import:2", utc_now() - timedelta(seconds=5), what="Import recipes")
    telling, told = asyncio.Event(), asyncio.Event()

    async def handler(_run: JobRun) -> None:
        raise JobFailed("The embedding model is not downloaded")

    async def tell(_registration: Registration, _job: Job, _error: str) -> None:
        telling.set()
        await asyncio.sleep(0.3)  # the owner's notice takes a moment: the stop arrives meanwhile
        told.set()

    async def body(s: Scheduler) -> None:
        s.on_gave_up(tell)
        await asyncio.wait_for(telling.wait(), 5)

    asyncio.run(_with_scheduler(ws, {"knowledge": handler}, body, allowed=1, ending=KEPT, tell_owner=True))
    assert told.is_set()
    assert any(r.levelno == logging.WARNING and "kept as failed" in r.getMessage() for r in caplog.records)


def test_a_job_never_given_up_keeps_trying_and_the_owner_is_told_once(ws: Path) -> None:
    wake_ups.set_job(ws, "reminders", "due:9", utc_now() - timedelta(seconds=5), what="Remind Michel")
    told: list[tuple[str, str, str]] = []
    tries: list[int] = []

    async def handler(_run: JobRun) -> None:
        tries.append(1)
        raise JobFailed("WhatsApp is not connected")

    async def tell(registration: Registration, job: Job, error: str) -> None:
        told.append((registration.label, job.what, error))

    async def body(s: Scheduler) -> None:
        s.on_gave_up(tell)
        for n in (1, 2, 3):
            assert await _until(lambda n=n: len(tries) == n)
            assert await _until(lambda n=n: len(_runs(ws)) == n)
            if n < 3:
                await asyncio.to_thread(_due_again, ws, "reminders", "due:9")

    asyncio.run(_with_scheduler(ws, {"reminders": handler}, body, allowed=2, ending=NEVER, tell_owner=True))
    job = wake_ups.get(ws, "reminders", "due:9")
    assert job is not None and not job.failed and job.failures == 3
    assert [r["outcome"] for r in _runs(ws)] == ["failed", "keeps trying", "keeps trying"]
    assert told == [("Reminders", "Remind Michel", "WhatsApp is not connected")]


def test_later_puts_a_job_off_with_no_failure_counted(ws: Path) -> None:
    wake_ups.set_job(ws, "memory", "save:2", utc_now() - timedelta(seconds=5))
    until = utc_now().replace(microsecond=0) + timedelta(hours=1)

    async def handler(_run: JobRun) -> Later:
        return Later(until)

    async def body(_s: Scheduler) -> None:
        assert await _until(lambda: len(_runs(ws)) == 1)

    asyncio.run(_with_scheduler(ws, {"memory": handler}, body))
    job = wake_ups.get(ws, "memory", "save:2")
    assert job is not None and (job.at, job.failures, job.running_since) == (until, 0, None)
    assert _runs(ws)[0]["outcome"] == "later"


def test_set_again_starts_the_work_afresh_and_run_again_never_touches_a_running_job(ws: Path) -> None:
    now = utc_now()
    wake_ups.set_job(ws, "memory", "save:3", now, what="Save a chat", data={"window": 1})
    job = wake_ups.get(ws, "memory", "save:3")
    assert job is not None
    wake_ups.record_step(ws, job, "taken")
    assert wake_ups.failed_once(ws, job, "boom", now) == 1
    wake_ups.set_job(ws, "memory", "save:3", now)  # new work: what and data kept, the rest afresh
    fresh = wake_ups.get(ws, "memory", "save:3")
    assert fresh is not None
    assert (fresh.what, fresh.data, fresh.step, fresh.failures, fresh.last_error) == ("Save a chat", {"window": 1},
                                                                                      "", 0, "")
    wake_ups.mark_running(ws, fresh, now)
    assert not wake_ups.run_again(ws, "memory", "save:3", now)


def test_work_its_caller_holds_is_never_started_by_the_runner(ws: Path) -> None:
    # An upgrade or an import runs in its caller, held as a job marked running (domain/held_jobs.py)
    from hiro_commons.sqlite import opened

    from hirocli.domain import held_jobs
    from hirocli.domain.data_store import data_db_path

    started: list[str] = []

    async def handler(run: JobRun) -> None:
        started.append(run.purpose)

    async def body(_s: Scheduler) -> None:
        await asyncio.to_thread(held_jobs.hold, ws, "upgrade", "net", what="Upgrade NetHiro")
        with opened(data_db_path(ws)) as conn:  # even when its time has come
            conn.execute("UPDATE wake_ups SET at = ? WHERE part = 'upgrade'",
                         (wake_ups.stamp(utc_now() - timedelta(seconds=5)),))
        wake_ups.tell(ws)
        await asyncio.sleep(0.3)

    # This process's runner: the work held as it starts up is no stop's
    asyncio.run(_with_scheduler(ws, {"upgrade": handler}, body, started=utc_now()))
    assert started == [] and wake_ups.get(ws, "upgrade", "net").running_since is not None
