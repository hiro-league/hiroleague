"""Work a turn starts that runs on after it: the memory step (Hiro Row 1 - Ground, phase 2).

A conversation answers one turn at a time, and its next turn starts when this one's graph run ends. The memory step
can take minutes (a window of exchanges ingested into the graph), so it must not hold the turn; and it must not run
inside the graph after the turn either, since the run's last save of the conversation's history would then land after
the next turn's, and overwrite it. So the memory node hands its work here, and the agent manager waits for it after
the turn, outside the conversation's line, before it closes the turn's run record.

The agent manager sets a list for each turn; with none (a test, a graph run elsewhere) the node does its work inline.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any

after_turn: ContextVar["list[asyncio.Task[Any]] | None"] = ContextVar("hiro_after_turn", default=None)
