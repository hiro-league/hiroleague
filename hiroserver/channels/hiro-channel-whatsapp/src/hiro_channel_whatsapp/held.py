"""The messages the plugin took from WhatsApp, held until the core's tick says it kept them (Ground B, phase 6).

WhatsApp confirms a message as delivered on its own, before the core has it. If the plugin wasn't connected to the core
at that moment, or the core stopped before saving it, the message was gone. Each message is now held in a file beside
the WhatsApp session (inside the workspace, so the nightly backup takes it) from the moment it is taken until the core's
tick says it is kept. Those not kept are handed again at the next sign-in, and one the core answered "not kept yet"
(its sender's lane was full) a moment later. The core keeps a message once by its id, so a message handed twice is
answered once.

What is held is WhatsApp's message as the plugin took it, before the plugin turns it into the core's frame: a message
the plugin failed to turn into one (a field it read wrong: every message was lost so, live, Dec 7, 2026) stays held,
and goes once a fixed plugin reads it at a later sign-in.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_commons.files import write_text
from hiro_commons.log import Logger

log = Logger.get("WHATSAPP.HELD")

# Messages held at most: past it the oldest goes, said once. The core keeps a message within a moment, so only a long
# time without the core comes near it.
HELD_KEPT = 500


@dataclass(frozen=True)
class Held:
    """One held message: its id (the one the core's tick names) and WhatsApp's message as taken. ``frame`` is a core
    frame held by the release before this one, which held frames: handed over as it is (the family's messages move
    safely across the change)."""

    msg_id: str
    inbound: dict[str, Any] | None = None
    frame: dict[str, Any] | None = None


class HeldMessages:
    """Messages taken from WhatsApp and not kept by the core yet, oldest first, saved in one file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._held: dict[str, Held] = {}
        self._saving = asyncio.Lock()
        self._said_full = False

    @property
    def path(self) -> Path:
        return self._path

    async def load(self) -> None:
        """Read what a previous run held. A file that can't be read is said, and the plugin goes on without it."""
        try:
            self._held = await asyncio.to_thread(_read, self._path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("⚠️ WhatsApp's held messages couldn't be read — those not kept are lost", error=str(exc),
                        path=str(self._path))
            self._held = {}

    def all(self) -> list[Held]:
        """The held messages, oldest first."""
        return list(self._held.values())

    def get(self, msg_id: str) -> Held | None:
        return self._held.get(msg_id)

    def holds(self, msg_id: str) -> bool:
        return msg_id in self._held

    async def hold(self, msg_id: str, inbound: dict[str, Any]) -> None:
        """Held as taken; holding one already held again keeps its place."""
        self._held[msg_id] = Held(msg_id=msg_id, inbound=inbound)
        while len(self._held) > HELD_KEPT:
            dropped = next(iter(self._held))
            del self._held[dropped]
            if not self._said_full:
                self._said_full = True
                log.warning("⚠️ WhatsApp holds the most messages it keeps for the core — the oldest go",
                            limit=HELD_KEPT, msg_id=dropped)
        await self._save()

    async def release(self, msg_id: str) -> None:
        """The core kept it, or the plugin no longer hands it over (a sender taken off the list, nothing to read)."""
        if self._held.pop(msg_id, None) is None:
            return
        if len(self._held) < HELD_KEPT:
            self._said_full = False
        await self._save()

    async def _save(self) -> None:
        async with self._saving:
            entries = [_entry(held) for held in self._held.values()]
            try:
                await asyncio.to_thread(_write, self._path, entries)
            except (OSError, TypeError, ValueError) as exc:
                # Held in memory still: a message is lost only if the plugin also stops before the core keeps it
                log.warning("⚠️ WhatsApp's held messages couldn't be saved", error=str(exc), path=str(self._path))


def _entry(held: Held) -> dict[str, Any]:
    if held.frame is not None:
        return held.frame
    return {"msg_id": held.msg_id, "inbound": held.inbound}


def _write(path: Path, entries: list[dict[str, Any]]) -> None:
    write_text(path, json.dumps(entries, ensure_ascii=False), keep_previous=False)


def _read(path: Path) -> dict[str, Held]:
    if not path.exists():
        return {}
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("held messages: a list was expected")
    held: dict[str, Held] = {}
    for entry in entries:
        if "routing" in entry:  # a frame the release before this one held
            msg_id = str(entry["routing"]["id"])
            held[msg_id] = Held(msg_id=msg_id, frame=entry)
        else:
            msg_id = str(entry["msg_id"])
            held[msg_id] = Held(msg_id=msg_id, inbound=dict(entry["inbound"]))
    return held
