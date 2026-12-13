"""Running now: the core's live long work, one entry per piece, and the stopping state (Ground B, phase 12).

Live work is work someone waits on and that can't be taken up halfway: Hiro's turn, an app's AI ask, a voice. Each
piece signs in when it starts and out when it ends, whichever way it ends (:meth:`RunningWork.track`). The jobs of the
job table are not here: the runner does them again by itself after a stop, so a stop lists them and doesn't wait
(their entries come from the runner, :meth:`RunningWork.read_jobs`).

A stop has two steps. **Stopping** (:meth:`RunningWork.begin_stopping`): the core answers new long work "busy" while
what runs finishes (:meth:`RunningWork.wait_idle`), and the runner starts no job. Then the parts stop. A core that
stops never goes back to ready. An ask that belongs to work already running (it carries that work's story) still
passes, so a turn that asks an app, which asks the core's AI, can finish (:meth:`RunningWork.admit`).

Every method runs on the core's loop.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story

log = Logger.get("RUNTIME.STOP")

# Who runs a piece of work: the core itself, or an app by its key ("code", "study")
CORE = "core"

# The kinds of live work
CHAT_TURN = "chat_turn"
AI_ASK = "ai_ask"
VOICE = "voice"
PICTURE = "picture"
JOB = "job"

# The words an app hears for new long work while the core stops: the "busy" answer it already sends again on
STOPPING_WORDS = "HiroLeague is restarting: ask again shortly."

# How a stop goes on past running work: wait for it, or cut it now
WAIT = "wait"
NOW = "now"
MODES = (WAIT, NOW)


@dataclass(frozen=True)
class Entry:
    """One piece of running work, as the command, the admin and the deploy show it."""

    id: str
    who: str
    kind: str
    what: str
    name: str | None
    since: str
    limit_s: float | None
    story: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class Stopping(Exception):
    """New long work refused: the core is stopping."""

    def __init__(self) -> None:
        super().__init__(STOPPING_WORDS)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


# The jobs running in the runner, as entries (its read is given at start: runtime/scheduler.py)
ReadJobs = Callable[[], list[Entry]]


class RunningWork:
    """The live long work of one core, and whether it is stopping."""

    def __init__(self) -> None:
        self._entries: dict[str, Entry] = {}
        self._ids = itertools.count(1)
        self._stopping = False
        self._mode = WAIT
        self._changed = asyncio.Event()
        self._read_jobs: ReadJobs | None = None

    @property
    def stopping(self) -> bool:
        return self._stopping

    @property
    def mode(self) -> str:
        return self._mode

    def read_jobs(self, read: ReadJobs) -> None:
        """The runner's running jobs, listed beside the live work (set once, at start)."""
        self._read_jobs = read

    @contextmanager
    def track(self, who: str, kind: str, what: str, *, name: str | None = None,
              limit_s: float | None = None) -> Iterator[Entry]:
        """Sign one piece of live work in for as long as it runs; it signs out however it ends."""
        entry = Entry(id=str(next(self._ids)), who=who, kind=kind, what=what, name=(name or None), since=_now(),
                      limit_s=limit_s, story=story.current_id())
        self._entries[entry.id] = entry
        try:
            yield entry
        finally:
            self._entries.pop(entry.id, None)
            self._changed.set()

    def admit(self) -> None:
        """New long work may start; raises :class:`Stopping` while the core stops, unless it belongs to work already
        running (the same story)."""
        if not self._stopping:
            return
        current = story.current_id()
        if current and any(e.story == current for e in self._entries.values()):
            return
        raise Stopping

    def entries(self) -> list[Entry]:
        """What runs now: the live work, then the runner's jobs."""
        jobs = self._read_jobs() if self._read_jobs is not None else []
        return [*self._entries.values(), *jobs]

    def live(self) -> list[Entry]:
        return list(self._entries.values())

    def begin_stopping(self, mode: str = WAIT) -> bool:
        """The first step of a stop: no new long work, and the runner starts no job. False when the core was already
        stopping (a second ask may turn a wait into ``now``, never back)."""
        if mode not in MODES:
            raise ValueError(f"A stop's mode is one of {MODES}, not {mode!r}")
        first = not self._stopping
        self._stopping = True
        if mode == NOW:
            self._mode = NOW
        self._changed.set()
        return first

    def ask_stop(self, stop_event: asyncio.Event, mode: str = WAIT, *, why: str,
                 deadline_s: float | None = None) -> None:
        """A stop asked (the control port, a signal): the first ask starts the stop, which waits for the live work (at
        most ``deadline_s``), then sets ``stop_event`` and the parts stop; a later ask can only make it ``now``."""
        if self.begin_stopping(mode):
            tasks.keep(self._drain(stop_event, why, deadline_s), name="core stop")
        elif mode == NOW:
            log.info("⏹️ Stopping now: the running work is cut", why=why)

    async def _drain(self, stop_event: asyncio.Event, why: str, deadline_s: float | None) -> None:
        from . import stories

        try:
            with story.begin("core.stop", area="RUNTIME"):
                running = self.live()
                story.named(stories.CORE_STOP.name, title="Stopping", why=why, mode=self._mode,
                            running=len(running))
                if running:
                    log.info(f"⏹️ Stop asked ({why}): {len(running)} piece(s) of work run — "
                             + ("cut now" if self._mode == NOW else "they finish first, new long work is refused"),
                             running=[describe(e) for e in running])
                else:
                    log.info(f"⏹️ Stop asked ({why}): nothing runs", jobs=len(self.entries()))
                cut = await self.wait_idle(deadline_s=deadline_s)
                if cut:
                    log.warning(f"⚠️ Stopping: {len(cut)} piece(s) of work cut", why=why, mode=self._mode,
                                cut=[describe(e) for e in cut])
                    story.retitle(f"Stopped now: {len(cut)} cut")
                elif running:
                    story.retitle(f"Stopped: waited for {len(running)} piece(s) of work")
                else:
                    story.retitle("Stopped: nothing ran")
        finally:
            stop_event.set()

    async def wait_idle(self, *, deadline_s: float | None = None) -> list[Entry]:
        """Wait until no live work runs, the stop is told ``now``, or ``deadline_s`` passes; answer what still runs
        (what the stop cuts)."""
        loop = asyncio.get_running_loop()
        until = None if deadline_s is None else loop.time() + deadline_s
        told: set[str] = set()
        while self._entries and self._mode != NOW:
            for entry in self._entries.values():
                if entry.id not in told:
                    told.add(entry.id)
                    log.info(f"⏳ Stopping: waiting for {describe(entry)}", who=entry.who, kind=entry.kind,
                             since=entry.since, limit_s=entry.limit_s)
            left = None if until is None else until - loop.time()
            if left is not None and left <= 0:
                break
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), timeout=left)
            except TimeoutError:
                break
        return self.live()


def describe(entry: Entry | dict[str, object]) -> str:
    """One entry in words: "CodeHiro's AI ask (code review) for "commit 3f2a…", since 10:42 AM"."""
    e = entry if isinstance(entry, dict) else entry.to_dict()
    who = "the core" if e.get("who") == CORE else str(e.get("who"))
    words = f"{who}: {e.get('what')}"
    if e.get("name"):
        words += f' "{e.get("name")}"'
    since = e.get("since")
    if isinstance(since, str) and since:
        at = datetime.fromisoformat(since.replace("Z", "+00:00")).astimezone()
        words += f", since {at.strftime('%a')} {at.strftime('%I:%M %p').lstrip('0')}"
    return words
