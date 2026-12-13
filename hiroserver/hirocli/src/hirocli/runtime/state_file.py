"""The workspace's state file, written off the loop by one writer (Ground B, the lab run of December 10, 2026).

The running core writes what ``hiro status`` reads there: each part's health, and whether the gateway is connected.
Those writes ran on the loop, so that two of them never raced. On Windows, while another program holds the file (an
antivirus scanning the new file, ``hiro status`` reading it), its swap is tried again for about 2.75 s
(``hiro_commons.files``): each change of a part's state held the whole core that long, and on the lab's Windows 10 a
crashing channel's restarts stood still for 5 s.

A change is kept on the loop, in order; one writer applies every change waiting to one read of the file, in a thread,
and writes it once. Two writes never race, and the newest change is the last one written. With no loop running (a
command, a test), a change is written at once, as before.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from hiro_commons import tasks
from hiro_commons.log import Logger

from ..domain.config import StateChange, change_state

log = Logger.get("PARTS")


class StateFile:
    """The running core's one writer of its state file."""

    def __init__(self, workspace_path: Path) -> None:
        self._workspace_path = workspace_path
        self._waiting: list[StateChange] = []
        self._writer: asyncio.Task[None] | None = None

    def change(self, change: StateChange) -> None:
        """Keep one change; it reaches the file in a moment, after the ones kept before it."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            self._write([change])  # no loop: nothing to hold up
            return
        self._waiting.append(change)
        if self._writer is None or self._writer.done():
            self._writer = tasks.keep(self._write_waiting(), name="state-file")

    async def saved(self) -> None:
        """Every change kept so far is in the file: at the server's stop, before it exits."""
        while self._writer is not None and not self._writer.done():
            await asyncio.wait({self._writer})

    async def _write_waiting(self) -> None:
        while self._waiting:
            changes, self._waiting = self._waiting, []
            await asyncio.to_thread(self._write, changes)

    def _write(self, changes: list[StateChange]) -> None:
        try:
            change_state(self._workspace_path, changes)
        except OSError as exc:  # the file is for the status only: the core goes on, and the next change writes it
            log.warning("⚠️ Couldn't write the core's state to the state file", error=str(exc))
