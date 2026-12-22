"""A search of the web: the services asked in their order (Hiro Harness, "The web").

The owner's own provider first when they gave its key, then Parallel's free search, then the search sites. When one
fails, refuses or finds nothing, the next is asked, all within one time limit, so a reply never waits on three
services in turn. A service that fails leaves one warning with its name and why, never the words searched.

A kid's search asks only the services that take an adult filter (Michel's choice): when none of them answers, it says
so rather than ask one without.
"""

from __future__ import annotations

import asyncio
import functools
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from hiro_commons.log import Logger

from . import many_sites, parallel, tavily
from .addresses import one_form
from .marks import one_line
from .service import Found, ServiceFailed

log = Logger.get("WEB")

# The whole search's time, and the most one service takes of it
TIME_LIMIT_S = 24.0
SERVICE_LIMIT_S = 10.0
LEAST_S = 1.0  # with less time left, a service isn't asked: it couldn't answer
PAGES = 8  # the pages a search gives back
_TITLE_CHARS = 200
_LINES_CHARS = 500


class NoAnswer(Exception):
    """No search service answered: whether there is anything to find isn't known."""


@dataclass(frozen=True)
class Service:
    name: str
    ask: Callable[[str, float], Awaitable[list[Found]]]  # the words, and how long it may take
    adult_filter: bool  # it is asked with its adult filter on; False: it has none


def services(workspace_path: Path, *, kid: bool) -> list[Service]:
    """The services in the order they are asked (blocking: the key is read from its store); for a ``kid``, only those
    with an adult filter."""
    from ...domain.credential_store import CredentialStore
    from ...tools.rights import workspace_id_of

    workspace_id = workspace_id_of(workspace_path)
    key = CredentialStore(workspace_path, workspace_id).get_api_key(tavily.PROVIDER_ID) if workspace_id else None
    own = ([Service(tavily.NAME, functools.partial(tavily.search, key=key, count=PAGES), adult_filter=True)]
           if key else [])
    in_order = [*own, Service(parallel.NAME, parallel.search, adult_filter=False),
                Service(many_sites.NAME, functools.partial(many_sites.search, count=PAGES), adult_filter=True)]
    if not kid:
        return in_order
    log.info("🔎 Web search for a kid — only the services with an adult filter are asked",
             left_out=", ".join(s.name for s in in_order if not s.adult_filter))
    return [s for s in in_order if s.adult_filter]


async def search(words: str, asked: Sequence[Service]) -> list[Found]:
    """The pages found for ``words``: [] when a service answered and none found anything, :class:`NoAnswer` when none
    answered."""
    end = time.monotonic() + TIME_LIMIT_S
    answered = False
    for service in asked:
        limit = min(SERVICE_LIMIT_S, end - time.monotonic())
        if limit < LEAST_S:
            log.warning("⚠️ Web search: out of time — the services left weren't asked", next_service=service.name,
                        limit_s=TIME_LIMIT_S)
            break
        started = time.perf_counter()
        try:
            async with asyncio.timeout(limit):
                pages = await service.ask(words, limit)
            found = _kept(pages)
            if pages and not found:
                raise ServiceFailed("it gave pages with no address that can be opened")
        except (ServiceFailed, TimeoutError) as exc:
            why = exc.why if isinstance(exc, ServiceFailed) else f"no answer within {limit:.0f} s"
            log.warning(f"⚠️ Web search: {service.name} didn't answer — {why}", service_asked=service.name, why=why,
                        elapsed_ms=_ms(started))
            continue
        except Exception as exc:
            # Unexpected, a bug or a site's page the package can't take: the next service is still asked. Its text and
            # its traceback can hold the words searched, so only its kind is logged
            log.error(f"❌ Web search: {service.name} broke — {type(exc).__name__}", service_asked=service.name,
                      why=type(exc).__name__, elapsed_ms=_ms(started))
            continue
        answered = True
        log.info(f"🔎 Web search — {service.name} found {len(found)} page(s)", service_asked=service.name,
                 pages=len(found), elapsed_ms=_ms(started))
        if found:
            return found
    if not answered:
        raise NoAnswer
    return []


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _kept(found: list[Found]) -> list[Found]:
    """The pages as Hiro reads them: web addresses only, each once, a short title and a few lines."""
    out: dict[str, Found] = {}
    for f in found:
        address = one_form(f.address)
        if address is not None and address not in out:
            out[address] = Found(title=one_line(f.title, _TITLE_CHARS), address=address,
                                 lines=one_line(f.lines, _LINES_CHARS))
    return list(out.values())[:PAGES]
