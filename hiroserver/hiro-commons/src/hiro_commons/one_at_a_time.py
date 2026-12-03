"""One at a time per key, in the order they came: a line per key, made when first used and let go when empty.

    turns = OneAtATime()
    async with turns.hold(conversation_id):
        ...  # one turn of this conversation; another conversation's runs beside it

Who waits is served in arrival order (asyncio.Lock wakes its waiters first come, first served). Loop objects: use it
on the loop only.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Hashable
from contextlib import asynccontextmanager


class _Line:
    __slots__ = ("lock", "users")

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.users = 0  # holding it or waiting for it


class OneAtATime:
    """A lock per key, kept only while someone holds it or waits for it."""

    def __init__(self) -> None:
        self._lines: dict[Hashable, _Line] = {}

    def busy(self, key: Hashable) -> bool:
        """Whether someone holds ``key`` now: the next to come waits."""
        line = self._lines.get(key)
        return line is not None and line.lock.locked()

    @asynccontextmanager
    async def hold(self, key: Hashable) -> AsyncIterator[None]:
        line = self._lines.setdefault(key, _Line())
        line.users += 1
        try:
            async with line.lock:
                yield
        finally:
            line.users -= 1
            if line.users == 0:
                self._lines.pop(key, None)

    def __len__(self) -> int:
        """How many keys are held or waited for (tests)."""
        return len(self._lines)
