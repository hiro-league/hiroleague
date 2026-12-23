"""The last search asked: the ddgs package, which reads several search sites' own pages, with no key.

Only the sites that take the adult filter are asked: Brave, Startpage and Mojeek; the others it knows ignore the
filter without a word.

These sites don't want to be read by a program, and may refuse, or hide the addresses of what they found. That is
theirs to decide: it counts as a search that failed, and nothing here tries to get around it.
"""

from __future__ import annotations

import asyncio

from .service import Found, ServiceFailed

NAME = "The search sites (ddgs)"
SITES = "brave,startpage,mojeek"
_SITE_S = 5  # one site's answer: its thread can't be stopped, so it has to end by itself


async def search(words: str, _timeout: float, *, count: int) -> list[Found]:
    return await asyncio.to_thread(_ask, words, count)


def _ask(words: str, count: int) -> list[Found]:
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    try:
        found = DDGS(timeout=_SITE_S).text(words, backend=SITES, safesearch="on", max_results=count)
    except DDGSException as exc:
        # A site that refuses reads here as one that found nothing, so nothing at all is no proof that there is
        # nothing: it is said to have failed. Its own text can hold the words asked, so only its kind is kept.
        raise ServiceFailed(f"none of its sites gave a page ({type(exc).__name__})") from exc
    return [Found(title=str(r.get("title") or ""), address=str(r.get("href") or ""), lines=str(r.get("body") or ""))
            for r in found]
