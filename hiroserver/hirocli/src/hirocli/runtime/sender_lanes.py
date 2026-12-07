"""One ordered lane per sender for the frames a channel relays (Ground B, phase 6).

A channel's connection read one frame, saved it, ticked it and handed it to the hub before it read the next: on the
devices gateway, one connection for every phone, one slow voice note held up every phone's next message and request.
The connection now hands each frame to its sender's lane and reads on. A lane keeps its sender's frames in order
(messages and requests alike), is made when needed and let go when empty (the core's one-at-a-time lines, as the turn
line uses them), and holds at most ``LANE_LIMIT`` frames: a frame past it is refused, and the caller answers it "not
kept yet" so its channel offers it again. One flooding sender never holds up the others.
"""

from __future__ import annotations

from collections.abc import Coroutine, Hashable
from typing import Any

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.one_at_a_time import OneAtATime

log = Logger.get("EXTENSIONS.LANES")

# The frames one sender's lane holds, the one running included. An album of photos fits; a flood past it is answered
# "not kept yet" and offered again by its channel.
LANE_LIMIT = 50


class SenderLanes:
    """A lane per sender: its frames run one at a time, in the order they came."""

    def __init__(self) -> None:
        self._turns = OneAtATime()
        self._held: dict[Hashable, int] = {}
        self._full: set[Hashable] = set()  # said full, until a frame of theirs is taken again

    def enter(self, sender: Hashable, work: Coroutine[Any, Any, None], *, name: str) -> bool:
        """Put ``work`` in the sender's lane, behind its earlier frames; False (and ``work`` closed unrun) when the lane
        is full."""
        held = self._held.get(sender, 0)
        if held >= LANE_LIMIT:
            work.close()
            if sender not in self._full:
                self._full.add(sender)
                log.warning(f"⚠️ A sender's lane is full — their next frames are answered not kept yet · {sender}",
                            limit=LANE_LIMIT)
            return False
        if sender in self._full:
            self._full.discard(sender)
            log.info(f"A sender's lane has room again · {sender}")
        self._held[sender] = held + 1
        tasks.keep(self._run(sender, work), name=name)
        return True

    async def _run(self, sender: Hashable, work: Coroutine[Any, Any, None]) -> None:
        try:
            async with self._turns.hold(sender):
                await work
        finally:
            left = self._held[sender] - 1
            if left:
                self._held[sender] = left
            else:
                del self._held[sender]

    def held(self, sender: Hashable) -> int:
        """How many of the sender's frames the lane holds (tests)."""
        return self._held.get(sender, 0)
