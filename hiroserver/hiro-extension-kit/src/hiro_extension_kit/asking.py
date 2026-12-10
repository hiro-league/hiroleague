"""Asking the HiroLeague core through its restarts (Ground B, phase 12): one request, asked again by the kit itself
while the core stops or starts, within the ask's own time.

What the app hears:
- the core stops and answers ``busy`` ("HiroLeague is restarting: ask again shortly"), or the link is down while the
  core restarts: an ask that waits is asked again until its time runs out; one that doesn't wait hears ``busy`` at once;
- an ask cut while it ran (the link closed after it was sent): ``cut``, never asked again by itself, since the core may
  have done (and paid for) part of it;
- an app the core has never answered: ``not_connected``, at once, as before.

Every error is the SDK's ``ExtensionRequestError``; each caller words it for its own users (llm/profiles.py,
llm/search.py, voices.py).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from hiro_channel_sdk import ExtensionRequestError

# The core's own words for an ask while it is away or stopping
RESTARTING = "HiroLeague is restarting: ask again shortly."
CUT = "cut"
CUT_WORDS = "HiroLeague stopped while it answered: nothing came back"
# How often an ask that waits looks again while the core restarts
AGAIN_EVERY_S = 1.0


def reachable(client: Any) -> bool:
    """Connected now, or welcomed before and restarting: an ask may go on (an app the core never answered may not)."""
    return bool(client.connected) or answered(client)


def answered(client: Any) -> bool:
    return bool(getattr(client, "answered", False))  # a stand-in client without it: as never answered


async def ask_core(client: Any, method: str, params: dict[str, Any], *, timeout: float, waits: bool) -> dict[str, Any]:
    """One request to the core through the link's ``client``, ``timeout`` seconds at most in all; through a restart
    when it ``waits``."""
    until = time.monotonic() + timeout
    while True:
        left = until - time.monotonic()
        if not client.connected:
            if not answered(client):
                raise ExtensionRequestError("not_connected", "not connected to the core")
            if not waits or left <= AGAIN_EVERY_S:
                raise ExtensionRequestError("busy", RESTARTING)
            await asyncio.sleep(AGAIN_EVERY_S)
            continue
        try:
            return await client.request(method, params, timeout=left)
        except ExtensionRequestError as exc:
            if exc.code == "not_connected" and exc.sent:
                raise ExtensionRequestError(CUT, CUT_WORDS) from exc
            if exc.code not in ("not_connected", "busy") or not answered(client):
                raise
            # Dropped before it was sent, or a stopping core's "busy" (the only one an ask that waits hears): asked
            # again once the core is back, within the ask's time; never at once, so a link that keeps failing waits
            if not waits:
                raise ExtensionRequestError("busy", exc.message if exc.code == "busy" else RESTARTING) from exc
            if time.monotonic() + AGAIN_EVERY_S >= until:
                raise ExtensionRequestError("busy", RESTARTING) from exc
            await asyncio.sleep(AGAIN_EVERY_S)
