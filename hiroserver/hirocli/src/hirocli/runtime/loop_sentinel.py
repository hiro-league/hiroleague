"""Event-loop stall sentinel: names what blocks the core's event loop.

Why this exists
---------------
While the loop runs one piece of code, nothing else in the core runs: no request is served, no log line is written,
websocket handshakes pile up. A call that holds the loop (a native call that keeps the GIL, as Kuzu's CHECKPOINT wait
inside ``CREATE_FTS_INDEX`` does; a slow import or process start on a cold Windows) leaves a silent gap in the logs.

How it works
------------
A thread asks the loop to answer every ``_EVERY_S`` seconds. When the loop hasn't answered within the threshold, the
thread reads where the loop's thread is (its stack), again every ``_SAMPLE_S`` seconds until the loop answers, then logs
one WARNING: how long the loop was held, and where it spent that time. It can't prevent a stall; it names it.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
import traceback
from collections.abc import Iterable
from pathlib import Path
from types import FrameType

from hiro_commons.log import Logger

log = Logger.get("RUNTIME.LOOP")

# How often the thread asks the loop to answer (seconds). Cheap: one no-op callback per ask.
_EVERY_S = 0.25
# How long the loop may take to answer before it counts as stalled. Scheduling jitter on a busy-but-healthy loop is
# milliseconds; 2 s without an answer means something held the loop.
_WARN_S = 2.0
# How often the stack is read again while the loop is held (seconds).
_SAMPLE_S = 0.5
# The core's own packages: a place is named by their frames first.
_CORE_PACKAGES = ("hirocli", "hiro_commons", "hiro_channel_sdk", "hiro_memory", "hirogate")
_SHOWN_OURS = 3  # the core's frames named for a place, innermost first
_SHOWN_BELOW = 4  # the innermost frames below them named, after the first one
_MOST_PLACES = 4  # places named in one line


def core_roots() -> list[Path]:
    """The folders of the core's packages loaded in this process."""
    roots = []
    for name in _CORE_PACKAGES:
        module = sys.modules.get(name)
        file = getattr(module, "__file__", None)
        if file:
            roots.append(Path(file).parent)
    return roots


def _ours(filename: str, roots: Iterable[Path]) -> bool:
    path = Path(filename)
    return any(path.is_relative_to(root) for root in roots)


def _short(frame: traceback.FrameSummary) -> str:
    path = Path(frame.filename)
    name = path.name if frame.filename.startswith("<") else "/".join(path.parts[-2:])
    return f"{name}:{frame.lineno} {frame.name}"


def place(stack: traceback.StackSummary, roots: Iterable[Path]) -> str:
    """Where a stack is: the core's innermost frames, innermost first, then what they are inside of, outermost to
    innermost (the first frame below them and the innermost few, Python's frozen import machinery left out):
    "name_publisher.py:121 __init__ ← site_names.py:111 _publisher_for_ip · in zeroconf/__init__.py:25 <module> …
    zeroconf/_core.py:30 <module> → zeroconf/_engine.py:35 <module>"."""
    roots = list(roots)
    frames = [f for f in stack if Path(f.filename).name != "loop_sentinel.py"]
    at = max((i for i, f in enumerate(frames) if _ours(f.filename, roots)), default=-1)
    ours = [f for f in frames[: at + 1] if _ours(f.filename, roots)][-_SHOWN_OURS:]
    below = [_short(f) for f in frames[at + 1 :] if not f.filename.startswith("<frozen")]
    text = " ← ".join(_short(f) for f in reversed(ours))
    if below:
        # The innermost few name the call that waits (a Condition.wait says little without its caller)
        inside = (" → ".join(below) if len(below) <= _SHOWN_BELOW + 1
                  else f"{below[0]} … {' → '.join(below[-_SHOWN_BELOW:])}")
        text = f"{text} · in {inside}" if text else inside
    return text or "?"


def places(samples: list[str], sample_s: float) -> list[tuple[str, float]]:
    """The places a held loop was seen at, in order, each with about how long (seconds): samples seen one after the
    other at the same place are one."""
    found: list[tuple[str, float]] = []
    for at in samples:
        if found and found[-1][0] == at:
            found[-1] = (at, found[-1][1] + sample_s)
        else:
            found.append((at, sample_s))
    return found


def said(found: list[tuple[str, float]]) -> str:
    """The places for the log line: "a (12.5 s), then b (1.5 s)"."""
    shown = [f"{at} ({seconds:.1f} s)" for at, seconds in found[:_MOST_PLACES]]
    more = len(found) - _MOST_PLACES
    return ", then ".join(shown) + (f", and {more} more" if more > 0 else "")


def _watch(
    loop: asyncio.AbstractEventLoop, loop_thread: int, stop: threading.Event, warn_s: float, every_s: float,
    sample_s: float,
) -> None:
    roots = core_roots()
    while not stop.wait(every_s):
        answered = threading.Event()
        asked = time.monotonic()
        try:
            loop.call_soon_threadsafe(answered.set)
        except RuntimeError:  # the loop closed: the server is stopping
            return
        if answered.wait(warn_s):
            continue
        samples: list[str] = []
        while True:
            frame: FrameType | None = sys._current_frames().get(loop_thread)
            samples.append(place(traceback.extract_stack(frame), roots) if frame is not None else "?")
            if answered.wait(sample_s):
                break
            if stop.is_set() or loop.is_closed():
                return
        held = time.monotonic() - asked
        found = places(samples, sample_s)
        log.warning(
            f"⚠️ event loop stalled ~{held:.1f}s — a blocking call held the server, at {said(found)}",
            held_s=round(held, 1),
            at=found[0][0],
        )


async def run_loop_stall_sentinel(
    warn_s: float = _WARN_S, every_s: float = _EVERY_S, sample_s: float = _SAMPLE_S
) -> None:
    """Watch the event loop until cancelled, logging a WARNING with where it was held whenever it stalls beyond the
    threshold.

    Launched as one of the server's long-lived coroutines (server_process); cancelled with the rest of them on
    shutdown, when it stops its thread."""
    loop = asyncio.get_running_loop()
    stop = threading.Event()
    watcher = threading.Thread(
        target=_watch, args=(loop, threading.get_ident(), stop, warn_s, every_s, sample_s),
        name="loop-sentinel", daemon=True,
    )
    watcher.start()
    log.info(f"✅ loop-stall sentinel started · threshold={warn_s:.1f}s")
    try:
        await asyncio.Event().wait()
    finally:
        stop.set()
        # At once in practice: the loop answers now, so the thread is in its stop wait.
        watcher.join(timeout=every_s + sample_s)
