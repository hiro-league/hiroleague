"""What Hiro feels in a turn, handed to the step that says it aloud.

When a decision model picks feelings (``prefs.feelings.way``), a reply's is picked once its words have gone
(``runtime/speak.py``), while the voice is about to be made. The voice waits here for that same pick, never for one of
its own, and goes without past the wait: the words are out already, so only the voice waits.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any

# Replies held at once: a pick nobody took (its reply had no voice) is let go
_MOST = 100


class FeltReplies:
    """Each reply's feeling by the reply's id, for whoever comes first: the pick, or the voice that waits for it."""

    def __init__(self) -> None:
        self._held: OrderedDict[str, asyncio.Future[dict[str, Any] | None]] = OrderedDict()

    def _of(self, reply_id: str) -> asyncio.Future[dict[str, Any] | None]:
        felt = self._held.get(reply_id)
        if felt is None:
            felt = self._held[reply_id] = asyncio.get_running_loop().create_future()
            while len(self._held) > _MOST:
                self._held.popitem(last=False)
        return felt

    def give(self, reply_id: str, expression: Mapping[str, Any] | None) -> None:
        """What the reply expresses, as it was kept (None: nothing)."""
        felt = self._of(reply_id)
        if not felt.done():
            felt.set_result(dict(expression) if expression else None)

    async def wait(self, reply_id: str, limit_s: float) -> dict[str, Any] | None:
        """What the reply expresses, waited for ``limit_s`` at most; ``TimeoutError`` past it."""
        try:
            return await asyncio.wait_for(asyncio.shield(self._of(reply_id)), limit_s)
        finally:
            self._held.pop(reply_id, None)
