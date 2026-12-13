"""The runner (Hiro Row 1 - Mind A's scheduler, grown in Ground B phase 10): one timer that runs every job of every
part of the core, from the job table (``domain/wake_ups.py``).

A part registers once (:meth:`Scheduler.register`): its name, its handler, how many failures in a row a job may have,
the ending when no tries are left, whether the owner is told, whether the owner may run a job again, and how its jobs
are described on the Background work page. Then it sets its jobs in the table whenever it likes, from any thread. The
timer sleeps until the earliest job, marks it running, hands it to the part's handler and records the run. It never
knows what a job is for, and holds nothing in memory but what is running: the table is the truth.

- **No polling:** it sleeps until the earliest time, and a change to the table (the bus's ``wake_ups.changed``) wakes
  it to read the table again. It also reads it again at least every hour (:data:`CLOCK_CHECK`): the sleep counts on
  the machine's steady clock, so a wall clock set right, or a write the bus couldn't carry (the command line), is
  caught.
- **At start, before any job runs,** a job still marked running was cut off by the stop: that run counts as one
  failure, and the job runs again at once from the step it recorded.
- **A time that passed while the core was off runs once,** at start; a repeating job then takes its next time from
  now (``wake_ups.finish``).
- **Each job runs as its own task,** so a slow one (an AI call) never holds another; the same job never runs twice at
  once. Each run is a story of its own, which the part names when people should find it.
- **The handler answers one of three ways:** its work is done (it returns None); try later at a given time, with no
  failure counted (it returns :class:`Later`); or an error, which counts one failure (it raises; :class:`JobFailed`
  carries words for the owner, anything else is logged with its traceback). After a failure the job waits a minute,
  doubling up to an hour (:func:`retry_wait`); when no tries are left, it ends as its part registered.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import human_datetime, utc_now

from ..domain import callers, mind_records, wake_ups
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.jobs_view import JobDetails, PartTerms, no_details
from ..domain.wake_ups import Job
from .running_work import CORE, JOB, Entry, RunningWork

log = Logger.get("SCHEDULER")

# The longest the timer sleeps without reading the table again: its sleep counts on the steady clock, so a wall clock
# set right (or a job written by the command line, which the bus can't carry) is seen within this.
CLOCK_CHECK = 3600.0  # seconds
FIRST_RETRY_WAIT = timedelta(minutes=1)
MOST_RETRY_WAIT = timedelta(hours=1)
# A part that sets its job again in the past while it runs is woken again after this, never in a tight loop
SET_IN_THE_PAST_WAIT = timedelta(minutes=1)
# Failures in a row a job may have when its part sets no number
ALLOWED = 20

# The ending when no tries are left, as a part registers it
KEPT = "kept"  # kept as failed, until the owner runs it again or clears it
SKIP = "skip"  # removed, with a warning: its work is lost, and the part goes on
NEVER = "never"  # never given up: tried again after the longest wait, the owner told once
ENDINGS = (KEPT, SKIP, NEVER)

UNEXPECTED = wake_ups.UNEXPECTED


def retry_wait(failures: int) -> timedelta:
    """The wait before a failed job runs again: a minute, doubling with each failure, at most an hour."""
    return min(FIRST_RETRY_WAIT * (2 ** max(0, failures - 1)), MOST_RETRY_WAIT)


@dataclass(frozen=True)
class Later:
    """A handler's answer: the work can't be done now (a memory closed, a limit reached); try again at ``at``, with
    no failure counted."""

    at: datetime


class JobFailed(Exception):
    """A failure the part expected, with words for the owner ("The embedding model is not downloaded")."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


class JobRun:
    """The job a handler is running, with a way to record each finished step."""

    def __init__(self, workspace_path: Path, job: Job) -> None:
        self._workspace_path = workspace_path
        self.job = job
        self.step = job.step

    @property
    def purpose(self) -> str:
        return self.job.purpose

    @property
    def data(self) -> dict[str, Any]:
        return self.job.data

    async def finished(self, step: str) -> None:
        """Record ``step`` as finished, so a run after a stop goes on from it."""
        self.step = step
        await asyncio.to_thread(wake_ups.record_step, self._workspace_path, self.job, step)


Handler = Callable[[JobRun], Awaitable["Later | None"]]
Describe = Callable[[Job], JobDetails]
GaveUp = Callable[["Registration", Job, str], Awaitable[None]]


@dataclass(frozen=True)
class Registration:
    """A part's terms for its jobs."""

    part: str
    handler: Handler
    label: str
    allowed: int = ALLOWED
    ending: str = KEPT
    tell_owner: bool = False
    may_run_again: bool = False
    describe: Describe = no_details


class Scheduler:
    """The runner over one workspace's job table."""

    def __init__(self, workspace_path: Path, stop_event: asyncio.Event, *, started: datetime | None = None,
                 running_work: RunningWork | None = None) -> None:
        self._workspace_path = workspace_path
        self._stop = stop_event
        # Ground B, phase 12: while the core stops no job starts, and the running ones are listed as running now
        self._work = running_work
        if running_work is not None:
            running_work.read_jobs(self.running_now)
        # When this process started: a job marked running from before was cut off by a stop; one marked since is
        # work held in this process (an upgrade the admin started before the runner ran)
        self._started = started or utc_now()
        self._parts: dict[str, Registration] = {}
        self._poked = asyncio.Event()
        self._running: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._running_jobs: dict[tuple[str, str], tuple[Job, datetime]] = {}
        # The jobs whose handler has ended: a stop lets each finish its ending (its run kept, the table, the warning,
        # the owner told), and cancels only the jobs still in their handler
        self._ending: set[tuple[str, str]] = set()
        self._unknown_warned: set[str] = set()
        self._gave_up: GaveUp | None = None

    def register(self, part: str, handler: Handler, *, label: str, allowed: int = ALLOWED, ending: str = KEPT,
                 tell_owner: bool = False, may_run_again: bool = False, describe: Describe = no_details) -> None:
        """The part ``part``'s jobs run through ``handler``; register before :meth:`run`."""
        if ending not in ENDINGS:
            raise ValueError(f"A job's ending is one of {ENDINGS}, not {ending!r}")
        if allowed < 1:
            raise ValueError("A job may have at least one failure")
        self._parts[part] = Registration(part, handler, label, allowed, ending, tell_owner, may_run_again, describe)

    def registration(self, part: str) -> Registration | None:
        return self._parts.get(part)

    def terms(self) -> dict[str, PartTerms]:
        """Each part's terms, as the Background work page shows them."""
        return {r.part: PartTerms(r.label, r.allowed, r.ending, r.tell_owner, r.may_run_again, r.describe)
                for r in self._parts.values()}

    def on_gave_up(self, tell: GaveUp) -> None:
        """How the owner is told that a job of a part that asked for it has no tries left."""
        self._gave_up = tell

    def running_now(self) -> list[Entry]:
        """The jobs running now, as the stop lists them (it doesn't wait for them: each runs again after the start)."""
        out = []
        for (part, purpose), (job, since) in list(self._running_jobs.items()):
            registration = self._parts.get(part)
            out.append(Entry(id=f"job:{part}:{purpose}", who=CORE, kind=JOB,
                             what=registration.label if registration else part, name=job.what or None,
                             since=since.isoformat().replace("+00:00", "Z"), limit_s=None, story=None))
        return out

    def is_running(self, part: str, purpose: str) -> bool:
        return (part, purpose) in self._running

    def poke(self) -> None:
        """Read the table again now (on the loop)."""
        self._poked.set()

    async def _on_changed(self, event: DomainEvent) -> None:
        if event.workspace_path == self._workspace_path:
            self.poke()

    async def run(self) -> None:
        """Run each part's jobs at their times until the server stops."""
        bus = get_domain_event_bus()
        bus.subscribe(DomainEventType.WAKE_UPS_CHANGED, self._on_changed)
        stopping = asyncio.ensure_future(self._stop.wait())
        try:
            await self._settle_cut_off()
            first = await asyncio.to_thread(wake_ups.earliest, self._workspace_path)
            log.info("⏰ Runner: started" + (f", the first job {human_datetime(first)}" if first else
                                             ", no job waiting"), parts=sorted(self._parts))
            while not self._stop.is_set():
                self._poked.clear()
                wait = await self._start_due()
                poked = asyncio.ensure_future(self._poked.wait())
                try:
                    await asyncio.wait({stopping, poked}, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    poked.cancel()
        finally:
            bus.unsubscribe(DomainEventType.WAKE_UPS_CHANGED, self._on_changed)
            stopping.cancel()
            # A fix (the lab, Ground B): every job was cancelled, one ending too, and a stop between its table change
            # and its warning lost the warning, and the owner's notice of a job with no tries left. Only a job still
            # in its handler is cut off (it counts as cut off at the next start); one ending is waited for.
            running = list(self._running.items())
            for key, task in running:
                if key not in self._ending:
                    task.cancel()
            await asyncio.gather(*(task for _key, task in running), return_exceptions=True)

    async def _settle_cut_off(self) -> None:
        """The jobs a stop cut off: each counts one failure and is recorded as a run cut off; one with no tries left
        ends as its part registered."""
        now = utc_now()
        for job in await asyncio.to_thread(wake_ups.cut_off, self._workspace_path, self._started):
            failures = job.failures + 1
            since = job.running_since or now
            log.warning(f"⚠️ Runner: \"{job.what or job.purpose}\" was running when the core stopped — counted as a "
                        f"failure ({failures} in a row), run again now", part=job.part, purpose=job.purpose,
                        step=job.step, failures=failures)
            woke = self._woken(job, since)
            await asyncio.to_thread(self._record, woke, int((now - since).total_seconds() * 1000), "cut off", "",
                                    job.step, wake_ups.CUT_OFF)
            registration = self._parts.get(job.part)
            if registration is not None and failures >= registration.allowed:
                await self._no_tries_left(registration, job, failures, wake_ups.CUT_OFF, woke)

    async def _start_due(self) -> float:
        """Start each job whose time has come (one not already running, of a part that is registered); answer how long
        to sleep before the next one."""
        now = utc_now()
        if self._work is not None and self._work.stopping:
            return CLOCK_CHECK  # the core stops: the jobs due run after the next start
        for job in await asyncio.to_thread(wake_ups.due, self._workspace_path, now):
            key = (job.part, job.purpose)
            if key in self._running:
                continue
            registration = self._parts.get(job.part)
            if registration is None:
                if job.part not in self._unknown_warned:
                    self._unknown_warned.add(job.part)
                    log.warning(f"⚠️ Runner: a job of \"{job.part}\", which no part answers — left in the table",
                                part=job.part, purpose=job.purpose)
                continue
            self._running[key] = tasks.keep(self._run_one(job, registration), name=f"job {job.part}")
            self._running_jobs[key] = (job, now)
        # The earliest time still ahead: those already due are running (each pokes when it ends), or have no part
        following = await asyncio.to_thread(wake_ups.next_after, self._workspace_path, now)
        if following is None:
            return CLOCK_CHECK
        return max(0.0, min((following - utc_now()).total_seconds(), CLOCK_CHECK))

    @staticmethod
    def _woken(job: Job, ran_at: datetime) -> mind_records.Woken:
        return mind_records.Woken(job.part, job.purpose, job.at, ran_at, job.every_s, job.what, job.added_at)

    async def _run_one(self, job: Job, registration: Registration) -> None:
        key = (job.part, job.purpose)
        now = utc_now()
        # The Events page: what runs inside starts its events with this job, and the run is kept when it ends
        woke = self._woken(job, now)
        started = time.perf_counter()
        story_id = ""
        run = JobRun(self._workspace_path, job)
        try:
            await asyncio.to_thread(wake_ups.mark_running, self._workspace_path, job, now)
            # Ground B phase 11: a job is the core's own work, run as the core itself
            with story.begin("scheduler.wake", area="SCHEDULER", level=logging.DEBUG, part=job.part,
                             purpose=job.purpose), mind_records.woken(woke), callers.acting(callers.CORE_ITSELF):
                story_id = story.current_id() or ""
                try:
                    answer = await registration.handler(run)
                finally:
                    self._ending.add(key)  # on the loop, before any other await: a stop now waits for the ending
        except asyncio.CancelledError:
            raise  # the server stops: the job stays marked running, and counts as cut off at the next start
        except JobFailed as exc:
            log.warning(f"⚠️ Runner: \"{job.what or job.purpose}\" failed — {exc.words}", part=job.part,
                        purpose=job.purpose, step=run.step)
            await self._failed(registration, job, run, exc.words, woke, started, story_id)
        except Exception:
            log.error(f"❌ Runner: \"{job.what or job.purpose}\" failed", part=job.part, purpose=job.purpose,
                      step=run.step, exc_info=True)
            await self._failed(registration, job, run, UNEXPECTED, woke, started, story_id)
        else:
            # The run is kept before the job moves or goes, so a stop between the two never loses how it ended
            if isinstance(answer, Later):
                await asyncio.to_thread(self._record, woke, self._took(started), "later", story_id, run.step, "",
                                        f"Put off until {human_datetime(answer.at)}")
                await asyncio.to_thread(wake_ups.put_off, self._workspace_path, job, answer.at)
            else:
                await asyncio.to_thread(self._record, woke, self._took(started), "done", story_id, run.step)
                await asyncio.to_thread(self._done, job)
        finally:
            self._running.pop(key, None)
            self._running_jobs.pop(key, None)
            self._ending.discard(key)
            self.poke()

    async def _failed(self, registration: Registration, job: Job, run: JobRun, error: str,
                      woke: mind_records.Woken, started: float, story_id: str) -> None:
        """Count the failure and try again after the wait; with no tries left, end the job as its part registered."""
        failures = await asyncio.to_thread(wake_ups.failed_once, self._workspace_path, job, error,
                                           utc_now() + retry_wait(job.failures + 1))
        if failures is None:  # the part set the job again while it ran: new work, nothing counted
            await asyncio.to_thread(self._record, woke, self._took(started), "failed", story_id, run.step, error)
            return
        wait = retry_wait(failures)
        if failures < registration.allowed:
            await asyncio.to_thread(self._record, woke, self._took(started), "failed", story_id, run.step, error,
                                    f"Tried again in {_minutes(wait)}")
            return
        await self._no_tries_left(registration, job, failures, error, woke, started, story_id, run.step)

    async def _no_tries_left(self, registration: Registration, job: Job, failures: int, error: str,
                             woke: mind_records.Woken, started: float | None = None, story_id: str = "",
                             step: str = "") -> None:
        took = self._took(started) if started is not None else 0
        name = job.what or job.purpose
        wait = retry_wait(failures)
        outcome, words = {
            KEPT: ("gave up", f"Failed {failures} times: kept for the owner"),
            SKIP: ("skipped", f"Failed {failures} times: skipped"),
            NEVER: ("keeps trying", f"Failed {failures} times: tried again in {_minutes(wait)}"),
        }[registration.ending]
        # The run is kept first, so a stop between the two never loses how the job ended
        if started is not None:
            await asyncio.to_thread(self._record, woke, took, outcome, story_id, step, error, words)
        if registration.ending == KEPT:
            await asyncio.to_thread(wake_ups.end_failed, self._workspace_path, job.part, job.purpose)
            log.warning(f"⚠️ Runner: \"{name}\" failed {failures} times in a row — kept as failed for the owner",
                        part=job.part, purpose=job.purpose, failures=failures)
        elif registration.ending == SKIP:
            await asyncio.to_thread(wake_ups.remove, self._workspace_path, job.part, job.purpose)
            log.warning(f"⚠️ Runner: \"{name}\" failed {failures} times in a row — skipped, its work is lost",
                        part=job.part, purpose=job.purpose, failures=failures)
        elif failures == registration.allowed:
            log.warning(f"⚠️ Runner: \"{name}\" failed {failures} times in a row — still tried every "
                        f"{_minutes(wait)}", part=job.part, purpose=job.purpose, failures=failures)
        # The owner is told once: a job never given up goes on failing past its number
        if registration.tell_owner and failures == registration.allowed and self._gave_up is not None:
            try:
                await self._gave_up(registration, job, error)
            except Exception:  # telling the owner never stops the runner; the job's state is already kept
                log.error(f"❌ Runner: the owner couldn't be told that \"{name}\" gave up", part=job.part,
                          exc_info=True)

    @staticmethod
    def _took(started: float) -> int:
        return int((time.perf_counter() - started) * 1000)

    def _record(self, woke: mind_records.Woken, took_ms: int, outcome: str, story_id: str, step: str = "",
                error: str = "", words: str = "") -> None:
        """Keep the run for the Background work page (never fails: a failed write is one warning)."""
        mind_records.safely("a job's run", mind_records.wake_up_ran, self._workspace_path, woke, took_ms=took_ms,
                            outcome=outcome, words=words, story_id=story_id, step=step, error=error)

    def _done(self, job: Job) -> None:
        """Record the run as done; a job the part set again in the past is put off a minute."""
        now = utc_now()
        what = wake_ups.finish(self._workspace_path, job, now)
        log.debug(f"Runner: \"{job.part}\" ran {job.purpose}", part=job.part, purpose=job.purpose, outcome=what)
        if what != "kept":
            return
        again = wake_ups.get(self._workspace_path, job.part, job.purpose)
        if again is not None and again.at <= now:
            log.warning(f"⚠️ Runner: \"{job.part}\" set its job {job.purpose} again in the past — run again in "
                        f"{int(SET_IN_THE_PAST_WAIT.total_seconds())} s", part=job.part, purpose=job.purpose)
            wake_ups.put_off(self._workspace_path, again, now + SET_IN_THE_PAST_WAIT)


def _minutes(wait: timedelta) -> str:
    return f"{int(wait.total_seconds() // 60)} min"
