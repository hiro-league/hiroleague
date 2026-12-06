"""The scheduler (Hiro Row 1 - Mind A): one timer that wakes every part of the core that needs a set time.

A part registers its name and a handler once (:meth:`Scheduler.register`), then sets its wake-ups in the list
(``domain/wake_ups.py``) whenever it likes, from any thread. The timer sleeps until the earliest one, calls the part's
handler with what the wake-up is for, and records the work as done when the handler returns. It never knows what a
wake-up is for, and holds nothing in memory but what is running: the list is the table.

- **No polling:** it sleeps until the earliest time, and a change to the list (the bus's ``wake_ups.changed``) wakes
  it to read the list again. It also reads it again at least every hour (:data:`CLOCK_CHECK`): the sleep counts on the
  machine's steady clock, so a wall clock set right, or a write the bus couldn't carry (the command line), is caught.
- **A time that passed while the core was off runs once,** at start; a repeating one then takes its next time from
  now (``wake_ups.finish``).
- **Each wake-up runs as its own task,** so a slow one (an AI call) never holds another; the same wake-up never runs
  twice at once. Each run is a story of its own, which the part names when people should find it.
- **A run that fails** is logged with its traceback and tried again after a wait that grows (a minute, doubling, at
  most :data:`MOST_RETRY_WAIT`); it is never lost. A part that sets its wake-up again in the past is woken again a
  minute later, not at once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import human_datetime, utc_now

from ..domain import mind_records, wake_ups
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.wake_ups import WakeUp

log = Logger.get("SCHEDULER")

Handler = Callable[[str], Awaitable[None]]

# The longest the timer sleeps without reading the list again: its sleep counts on the steady clock, so a wall clock
# set right (or a wake-up written by the command line, which the bus can't carry) is seen within this.
CLOCK_CHECK = 3600.0  # seconds
FIRST_RETRY_WAIT = timedelta(minutes=1)
MOST_RETRY_WAIT = timedelta(hours=1)
# A part that sets its wake-up again in the past while it runs is woken again after this, never in a tight loop
SET_IN_THE_PAST_WAIT = timedelta(minutes=1)


def retry_wait(failures: int) -> timedelta:
    """The wait before a failed wake-up runs again: a minute, doubling with each failure, at most an hour."""
    return min(FIRST_RETRY_WAIT * (2 ** max(0, failures - 1)), MOST_RETRY_WAIT)


class Scheduler:
    """The timer over one workspace's wake-up list."""

    def __init__(self, workspace_path: Path, stop_event: asyncio.Event) -> None:
        self._workspace_path = workspace_path
        self._stop = stop_event
        self._parts: dict[str, Handler] = {}
        self._poked = asyncio.Event()
        self._running: dict[tuple[str, str], asyncio.Task[None]] = {}
        self._failures: dict[tuple[str, str], int] = {}
        self._unknown_warned: set[str] = set()

    def register(self, part: str, handler: Handler) -> None:
        """The part ``part`` is woken through ``handler(purpose)``; register before :meth:`run`."""
        self._parts[part] = handler

    def poke(self) -> None:
        """Read the list again now (on the loop)."""
        self._poked.set()

    async def _on_changed(self, event: DomainEvent) -> None:
        if event.workspace_path == self._workspace_path:
            self.poke()

    async def run(self) -> None:
        """Wake each part at its times until the server stops."""
        bus = get_domain_event_bus()
        bus.subscribe(DomainEventType.WAKE_UPS_CHANGED, self._on_changed)
        stopping = asyncio.ensure_future(self._stop.wait())
        try:
            first = await asyncio.to_thread(wake_ups.earliest, self._workspace_path)
            log.info("⏰ Scheduler: started" + (f", the first wake-up {human_datetime(first)}" if first else
                                                ", no wake-up set"), parts=sorted(self._parts))
            while not self._stop.is_set():
                self._poked.clear()
                wait = await self._wake_due()
                poked = asyncio.ensure_future(self._poked.wait())
                try:
                    await asyncio.wait({stopping, poked}, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    poked.cancel()
        finally:
            bus.unsubscribe(DomainEventType.WAKE_UPS_CHANGED, self._on_changed)
            stopping.cancel()
            running = list(self._running.values())
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    async def _wake_due(self) -> float:
        """Start each wake-up whose time has come (one not already running, of a part that is registered); answer how
        long to sleep before the next one."""
        now = utc_now()
        for wake_up in await asyncio.to_thread(wake_ups.due, self._workspace_path, now):
            key = (wake_up.part, wake_up.purpose)
            if key in self._running:
                continue
            handler = self._parts.get(wake_up.part)
            if handler is None:
                if wake_up.part not in self._unknown_warned:
                    self._unknown_warned.add(wake_up.part)
                    log.warning(f"⚠️ Scheduler: a wake-up of \"{wake_up.part}\", which no part answers — left in the "
                                "list", part=wake_up.part, purpose=wake_up.purpose)
                continue
            self._running[key] = tasks.keep(self._run_one(wake_up, handler), name=f"wake-up {wake_up.part}")
        # The earliest time still ahead: those already due are running (each pokes when it ends), or have no part
        following = await asyncio.to_thread(wake_ups.next_after, self._workspace_path, now)
        if following is None:
            return CLOCK_CHECK
        return max(0.0, min((following - utc_now()).total_seconds(), CLOCK_CHECK))

    async def _run_one(self, wake_up: WakeUp, handler: Handler) -> None:
        key = (wake_up.part, wake_up.purpose)
        # The Events page: what runs inside starts its events with this wake-up, and the run is kept when it ends
        woke = mind_records.Woken(wake_up.part, wake_up.purpose, wake_up.at, utc_now(), wake_up.every_s)
        started = time.perf_counter()
        story_id = ""
        try:
            with story.begin("scheduler.wake", area="SCHEDULER", level=logging.DEBUG, part=wake_up.part,
                             purpose=wake_up.purpose), mind_records.woken(woke):
                story_id = story.current_id() or ""
                await handler(wake_up.purpose)
        except asyncio.CancelledError:
            raise  # the server stops: the wake-up stays in the list, and runs again at the next start
        except Exception:
            failures = self._failures.get(key, 0) + 1
            self._failures[key] = failures
            wait = retry_wait(failures)
            log.error(f"❌ Scheduler: waking \"{wake_up.part}\" for {wake_up.purpose} failed — tried again in "
                      f"{int(wait.total_seconds() // 60)} min", part=wake_up.part, purpose=wake_up.purpose,
                      failures=failures, exc_info=True)
            await asyncio.to_thread(wake_ups.put_off, self._workspace_path, wake_up, utc_now() + wait)
            await asyncio.to_thread(self._record, woke, started, "failed", story_id,
                                    f"Failed: tried again in {int(wait.total_seconds() // 60)} min")
        else:
            self._failures.pop(key, None)
            await asyncio.to_thread(self._done, wake_up)
            await asyncio.to_thread(self._record, woke, started, "done", story_id)
        finally:
            self._running.pop(key, None)
            self.poke()

    def _record(self, woke: mind_records.Woken, started: float, outcome: str, story_id: str, words: str = "") -> None:
        """Keep the run for the Events page (never fails: a failed write is one warning)."""
        mind_records.safely("a wake-up's run", mind_records.wake_up_ran, self._workspace_path, woke,
                            took_ms=int((time.perf_counter() - started) * 1000), outcome=outcome, words=words,
                            story_id=story_id)

    def _done(self, wake_up: WakeUp) -> None:
        """Record the run as done; a wake-up the part set again in the past is put off a minute."""
        now = utc_now()
        what = wake_ups.finish(self._workspace_path, wake_up, now)
        log.debug(f"Scheduler: \"{wake_up.part}\" woken for {wake_up.purpose}", part=wake_up.part,
                  purpose=wake_up.purpose, outcome=what)
        if what != "kept":
            return
        again = wake_ups.get(self._workspace_path, wake_up.part, wake_up.purpose)
        if again is not None and again.at <= now:
            log.warning(f"⚠️ Scheduler: \"{wake_up.part}\" set its wake-up for {wake_up.purpose} again in the past — "
                        f"woken again in {int(SET_IN_THE_PAST_WAIT.total_seconds())} s", part=wake_up.part,
                        purpose=wake_up.purpose)
            wake_ups.put_off(self._workspace_path, again, now + SET_IN_THE_PAST_WAIT)
