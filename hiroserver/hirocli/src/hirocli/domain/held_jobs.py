"""Work its caller runs itself, held as a job while it runs (Ground B phase 10): an app's upgrade, a knowledge import.

The caller runs the work and answers its asker as before; meanwhile the job table holds it, marked running, with the
data its part's handler needs, so the runner never starts it and the Background work page shows it running.

- **Ended,** the job goes and its run is kept (the story it ran in, its error's words).
- **A stop in the middle** leaves it marked running: at the next start the runner counts the run cut off and hands the
  job to its part's handler, which finishes the work or puts it back (``runtime/scheduler.py``).
- **An error nobody expected** leaves it due now, one failure counted, for its part's handler to take up.

Synchronous over short connections: an async caller calls :func:`hold` and :func:`release` off the loop.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import utc_now

from . import mind_records, wake_ups
from .wake_ups import Job

# A held job's time, far past any run: it is marked running, so the runner never starts it; only a stop leaves it
HELD_FOR = timedelta(days=1)


@dataclass(frozen=True)
class Held:
    """A job its caller holds: the job as set, and when the work started."""

    job: Job
    started_at: datetime
    started: float


def hold(workspace_path: Path, part: str, purpose: str, *, what: str, data: dict[str, Any] | None = None) -> Held:
    """Hold ``part``'s work ``purpose`` as a job marked running, from now."""
    now = utc_now()
    wake_ups.set_job(workspace_path, part, purpose, now + HELD_FOR, what=what, data=data or {})
    job = wake_ups.get(workspace_path, part, purpose)
    if job is None:  # only a write by hand between the two
        raise LookupError(f"The job {part}:{purpose} was removed as it was held")
    wake_ups.mark_running(workspace_path, job, now)
    return Held(job, now, time.perf_counter())


def release(workspace_path: Path, held: Held, *, error: str = "") -> None:
    """The held work ended: its run is kept, then the job goes. ``error`` (words for the owner): it ended with an error
    nobody expected, and the job stays, due now, one failure counted, for its part's handler."""
    job = held.job
    woke = mind_records.Woken(job.part, job.purpose, job.at, held.started_at, job.every_s, job.what, job.added_at)
    took = int((time.perf_counter() - held.started) * 1000)
    # The run is kept first, so a stop between the two never loses how it ended
    mind_records.safely("a job's run", mind_records.wake_up_ran, workspace_path, woke, took_ms=took,
                        outcome="failed" if error else "done", story_id=story.current_id() or "", error=error,
                        words="Taken up by its part" if error else "")
    if error:
        wake_ups.failed_once(workspace_path, job, error, utc_now())
    else:
        wake_ups.finish(workspace_path, job, utc_now())
    wake_ups.tell(workspace_path)


@contextmanager
def held(workspace_path: Path, part: str, purpose: str, *, what: str,
         data: dict[str, Any] | None = None) -> Iterator[Held]:
    """The block's work held as a job (:func:`hold`), released when it ends (:func:`release`)."""
    holding = hold(workspace_path, part, purpose, what=what, data=data)
    try:
        yield holding
    except Exception:
        release(workspace_path, holding, error=wake_ups.UNEXPECTED)
        raise
    release(workspace_path, holding)


__all__ = ["HELD_FOR", "Held", "held", "hold", "release"]
