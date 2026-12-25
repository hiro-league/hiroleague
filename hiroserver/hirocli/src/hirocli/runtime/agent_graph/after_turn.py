"""Work a turn starts that runs outside its graph run: the memory step (Hiro Row 1 - Ground, phase 2), which goes on
after it, and Hiro's reaction to the person's words, which runs beside it.

A conversation answers one turn at a time, and its next turn starts when this one's graph run ends. The memory step
can take minutes (a window of exchanges ingested into the graph), so it must not hold the turn; and it must not run
inside the graph after the turn either, since the run's last save of the conversation's history would then land after
the next turn's, and overwrite it. So the memory node hands its work here, and the agent manager waits for it after
the turn, outside the conversation's line, before it closes the turn's run record.

The reaction runs here for another reason: the graph moves in steps, each waiting for every node of the one before,
so a reaction picked inside a node held back the memory's recall, which starts one step later. What it picked is handed
to the turn's events by ``hand_on``, since the run's own stream may have ended by then.

The agent manager sets both for each turn; with none (a test, a graph run elsewhere) the node does its work inline.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

HandOn = Callable[[str, dict[str, Any]], Awaitable[None]]

after_turn: ContextVar["list[asyncio.Task[Any]] | None"] = ContextVar("hiro_after_turn", default=None)
hand_on: ContextVar["HandOn | None"] = ContextVar("hiro_hand_on", default=None)
