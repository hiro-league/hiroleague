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
one WARNING: how long the loop was held, and where it spent that time.

A stuck core (Ground B, phase 12)
---------------------------------
The same thread (:class:`LoopWatcher`) runs from the core's first moment. Once the core has said it is ready, a loop
held past its limit (``channels.core_stuck_after_min``, twice as long each time in a row) is a stuck core: under the
machine's service the thread writes why in the state file and ends the program, and the service starts it again; run
by hand it only says so. On Linux it also sends systemd its heartbeat (``WATCHDOG=1``), so a program whose every thread
froze is ended by systemd.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable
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


# How often the thread tells systemd the program lives: well inside the unit's WatchdogSec (linux_service.WATCHDOG_S)
HEARTBEAT_EVERY_S = 30.0


def sd_notify(message: str) -> bool:
    """Tell systemd (``NOTIFY_SOCKET``) a state, e.g. "WATCHDOG=1"; nothing outside a unit that asked for it. The
    protocol is one datagram on a local socket: no new dependency."""
    path = os.environ.get("NOTIFY_SOCKET", "")
    if not path or not hasattr(socket, "AF_UNIX"):
        return False
    pid = os.environ.get("WATCHDOG_PID")
    if message.startswith("WATCHDOG") and pid and pid != str(os.getpid()):
        return False  # the watchdog is another process's (a child that inherited the environment)
    address = "\0" + path[1:] if path.startswith("@") else path
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(address)
            sock.sendall(message.encode())
    except OSError as exc:
        log.debug("systemd wasn't told", message=message, error=str(exc))
        return False
    return True


# What the watcher does with a core whose loop is held past its limit: (how long it was held, where) -> None
OnStuck = Callable[[float, str], None]


class LoopWatcher:
    """The core's loop watcher thread: names stalls, sends systemd's heartbeat, and judges a stuck core once ready."""

    def __init__(self, *, stuck_after_s: Callable[[], float] | None = None, on_stuck: OnStuck | None = None,
                 warn_s: float = _WARN_S, every_s: float = _EVERY_S, sample_s: float = _SAMPLE_S,
                 heartbeat_s: float = HEARTBEAT_EVERY_S, notify: Callable[[str], bool] = sd_notify) -> None:
        self._stuck_after_s = stuck_after_s
        self._on_stuck = on_stuck
        self._warn_s, self._every_s, self._sample_s, self._heartbeat_s = warn_s, every_s, sample_s, heartbeat_s
        self._notify = notify
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread = 0
        self._next_beat = 0.0
        self._thread = threading.Thread(target=self._run, name="loop-sentinel", daemon=True)

    def start(self) -> LoopWatcher:
        self._thread.start()
        return self

    def watch(self, loop: asyncio.AbstractEventLoop, loop_thread: int | None = None) -> None:
        """Watch ``loop`` (run by ``loop_thread``, the caller's by default) from now on."""
        self._loop_thread = loop_thread if loop_thread is not None else threading.get_ident()
        self._loop = loop

    def ready(self) -> None:
        """The core is ready: from now on a loop held past its limit is a stuck core (a slow start never is)."""
        self._ready.set()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=self._every_s + self._sample_s + 1)

    def _beat(self) -> None:
        now = time.monotonic()
        if now >= self._next_beat:
            self._next_beat = now + self._heartbeat_s
            self._notify("WATCHDOG=1")

    def _run(self) -> None:
        roots: list[Path] | None = None
        while not self._stop.wait(self._every_s):
            self._beat()
            loop = self._loop
            if loop is None:
                continue
            roots = roots if roots is not None else core_roots()
            answered = threading.Event()
            asked = time.monotonic()
            try:
                loop.call_soon_threadsafe(answered.set)
            except RuntimeError:  # the loop closed: the server is stopping
                self._loop = None
                continue
            if answered.wait(self._warn_s):
                continue
            samples: list[str] = []
            judged = False
            while True:
                frame: FrameType | None = sys._current_frames().get(self._loop_thread)
                samples.append(place(traceback.extract_stack(frame), roots) if frame is not None else "?")
                if answered.wait(self._sample_s):
                    break
                self._beat()
                if self._stop.is_set() or loop.is_closed():
                    return
                held = time.monotonic() - asked
                if (not judged and self._ready.is_set() and self._stuck_after_s is not None
                        and self._on_stuck is not None and held >= self._stuck_after_s()):
                    judged = True  # once per stall: run by hand it is said once, under a service it ends here
                    self._on_stuck(held, places(samples, self._sample_s)[0][0])
            held = time.monotonic() - asked
            found = places(samples, self._sample_s)
            log.warning(
                f"⚠️ event loop stalled ~{held:.1f}s — a blocking call held the server, at {said(found)}",
                held_s=round(held, 1),
                at=found[0][0],
            )


async def run_loop_stall_sentinel(
    warn_s: float = _WARN_S, every_s: float = _EVERY_S, sample_s: float = _SAMPLE_S
) -> None:
    """Watch the running loop until cancelled, logging a WARNING with where it was held whenever it stalls beyond the
    threshold: a watcher that judges no stuck core (the stress tests' and the loop tests')."""
    watcher = LoopWatcher(warn_s=warn_s, every_s=every_s, sample_s=sample_s, notify=lambda _m: False)
    watcher.watch(asyncio.get_running_loop())
    watcher.start()
    log.info(f"✅ loop-stall sentinel started · threshold={warn_s:.1f}s")
    try:
        await asyncio.Event().wait()
    finally:
        watcher.stop()
