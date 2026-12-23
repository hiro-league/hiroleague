"""Parallel's free search and page reader (https://docs.parallel.ai, its Search MCP server): no key, no account.

It speaks MCP over HTTP: one POST per call, answered as one server-sent event. Its search takes no adult filter, so a
kid's search never asks it (``search.py``). Its terms let it use what it is sent, so the search words never say who
asks, and an address only the person gave is never sent to it (``pages.py``).
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .page import Page, cut_text
from .service import Found, ServiceFailed, refusal

NAME = "Parallel"
URL = "https://mcp.parallel.ai/mcp"


async def search(words: str, timeout: float) -> list[Found]:
    answer = await _call("web_search", {"objective": words, "search_queries": [words]}, timeout)
    try:
        return [Found(title=str(r.get("title") or ""), address=str(r["url"]), lines=" ".join(r.get("excerpts") or []))
                for r in answer["results"]]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ServiceFailed("an answer that can't be read") from exc


async def read(address: str, timeout: float) -> Page:
    """The page at ``address`` as Parallel reads it."""
    answer = await _call("web_fetch", {"urls": [address]}, timeout)
    try:
        if not answer["results"]:
            raise ServiceFailed("it couldn't read the page")
        page = answer["results"][0]
        parts = [str(p) for p in page.get("excerpts") or [] if p]
        text, cut = cut_text("\n\n".join(parts), cut=len(parts) > 1)  # several parts: what is between them is left out
        return Page(title=str(page.get("title") or ""), text=text, cut=cut)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ServiceFailed("an answer that can't be read") from exc


async def _call(tool: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
    asked = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            answer = await client.post(URL, json=asked, headers={"Accept": "application/json, text/event-stream"})
    except httpx.HTTPError as exc:
        raise ServiceFailed(type(exc).__name__) from exc
    if answer.status_code != 200:
        raise ServiceFailed(refusal(answer.status_code))
    try:
        result = _message(answer)["result"]
        if result.get("isError"):
            raise ServiceFailed("it said the call failed")
        return dict(result["structuredContent"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ServiceFailed("an answer that can't be read") from exc


def _message(answer: httpx.Response) -> dict[str, Any]:
    """The call's answer: the body itself, or the last event of a stream."""
    if "text/event-stream" not in answer.headers.get("content-type", ""):
        return answer.json()
    events = [line[len("data:"):] for line in answer.text.splitlines() if line.startswith("data:")]
    if not events:
        raise ValueError("no event")
    return json.loads(events[-1])
