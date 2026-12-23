"""A page opened for Hiro (Hiro Harness, "The web"): the core reads it itself first; when almost nothing comes out,
Parallel's free reader is asked, unless only the person gave the address (a link they pasted can be a private one, so
it is never handed to an outside service). An address inside the home is refused, and never handed on either.
"""

from __future__ import annotations

import asyncio
import time

from hiro_commons.log import Logger

from . import fetch, guard, page, parallel
from .page import Page
from .service import ServiceFailed

log = Logger.get("WEB")

READER_LIMIT_S = 12.0


class NotOpened(Exception):
    """The page didn't open: it doesn't answer, refuses, or its address isn't one Hiro may reach."""


async def open_page(address: str, *, public: bool) -> Page:
    """The page at ``address`` (in its one form); an empty one when it gives no text. ``public``: a search or another
    page showed the address, so an outside reader may be asked for it. No line names the address."""
    started = time.perf_counter()
    read: Page | None = None
    why = "almost nothing came out"
    try:
        read = await asyncio.to_thread(page.read, await fetch.fetch(address))
    except guard.InsideHome as exc:
        log.warning("🛑 Web page refused — its address, or one it sends to, is inside the home", why="inside_home",
                    elapsed_ms=_ms(started))
        raise NotOpened from exc
    except fetch.NotRead as exc:
        why = exc.why
    if read is not None and not read.says_little:
        log.info(f"🌐 Web page read — {len(read.text)} characters", chars=len(read.text), facts=len(read.facts),
                 cut=read.cut, elapsed_ms=_ms(started))
        return read
    log.info(f"🌐 Web page not read here — {why}", why=why, asks_reader=public, elapsed_ms=_ms(started))
    if public:
        read = await _by_reader(address) or read
    if read is None:
        raise NotOpened
    return read


async def _by_reader(address: str) -> Page | None:
    """The page as Parallel reads it; None when it can't, or gives nothing either."""
    started = time.perf_counter()
    try:
        async with asyncio.timeout(READER_LIMIT_S):
            read = await parallel.read(address, READER_LIMIT_S)
    except (ServiceFailed, TimeoutError) as exc:
        why = exc.why if isinstance(exc, ServiceFailed) else f"no answer within {READER_LIMIT_S:.0f} s"
        log.warning(f"⚠️ Web page: {parallel.NAME}'s reader didn't answer — {why}", service_asked=parallel.NAME,
                    why=why, elapsed_ms=_ms(started))
        return None
    log.info(f"🌐 Web page read by {parallel.NAME} — {len(read.text)} characters", service_asked=parallel.NAME,
             chars=len(read.text), cut=read.cut, elapsed_ms=_ms(started))
    return None if read.empty else read


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
