"""Tavily's search, with the owner's own key (https://docs.tavily.com): asked first when the owner gave one. The key is
kept with the AI providers' (``domain/credential_store.py``), and travels in a header, never in an address."""

from __future__ import annotations

import httpx

from .service import Found, ServiceFailed, refusal

NAME = "Tavily"
# Its name in the catalog, and in the credential store
PROVIDER_ID = "tavily"
URL = "https://api.tavily.com/search"


async def search(words: str, timeout: float, *, key: str, count: int) -> list[Found]:
    # "basic" is one credit of the plan a search, and the depth that takes the adult filter
    asked = {"query": words, "search_depth": "basic", "safe_search": True, "max_results": count}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            answer = await client.post(URL, json=asked, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        raise ServiceFailed(type(exc).__name__) from exc
    if answer.status_code != 200:
        raise ServiceFailed(refusal(answer.status_code))
    try:
        return [Found(title=str(r.get("title") or ""), address=str(r["url"]), lines=str(r.get("content") or ""))
                for r in answer.json()["results"]]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ServiceFailed("an answer that can't be read") from exc
