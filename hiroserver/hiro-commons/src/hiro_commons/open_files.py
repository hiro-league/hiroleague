"""The open-files limit the core raises when it starts (Ground B, phase 14).

A Mac gives a process 256 open files, and a service started by launchd the same. Under load the core holds many at once
(its databases, the log files, the sockets of its plugins and phones), and on both lab Macs saves and sends failed with
"Too many open files". The core raises its own soft limit at start, within the hard limit the system allows; the
plugins it starts inherit it. Linux starts at 1024 and is raised the same way; Windows has no such limit.

The limit is a ceiling, not a reservation: it costs nothing until files are open.
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger("hiro.open_files")

# Enough for the core under load, and within the most a Mac allows a process by default (kern.maxfilesperproc)
WANTED = 10240
# Tried in turn when the system refuses the one before (a Mac set lower than its default)
_FALLBACKS = (4096, 2048, 1024)


def raise_open_files_limit(wanted: int = WANTED) -> tuple[int, int] | None:
    """Raise this process's soft limit on open files to ``wanted``, or the most the system allows below it; never
    lowers it. Answers the limit before and after, or None on Windows."""
    if sys.platform == "win32":
        return None
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft == resource.RLIM_INFINITY:
        return soft, soft
    ceiling = wanted if hard == resource.RLIM_INFINITY else min(wanted, hard)
    for limit in (ceiling, *(f for f in _FALLBACKS if f < ceiling)):
        if limit <= soft:
            break
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (limit, hard))
        except (ValueError, OSError) as exc:  # above what the system allows a process: try a lower one
            log.debug("Open files: the system refused a limit of %d: %s", limit, exc)
            continue
        log.debug("Open files: the limit is %d (was %d)", limit, soft)
        return soft, limit
    if soft < ceiling:
        log.warning("Open files: the limit stays at %d (wanted %d): under load the core may run out", soft, ceiling)
    return soft, soft
