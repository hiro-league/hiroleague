"""The messages the plugin handed to the core, held until the core's tick says it kept them (Ground B, phase 6).

WhatsApp confirms a message as delivered on its own, before the core has it. If the plugin wasn't connected to the core
at that moment, or the core stopped before saving it, the message was gone. Each message is now held in a file beside
the WhatsApp session (inside the workspace, so the nightly backup takes it) from the moment it is handed over until
the core's tick says it is kept. Those not kept are handed again at the next sign-in, and one the core answered "not
kept yet" (its sender's lane was full) a moment later. The core keeps a message once by its id, so a message handed
twice is answered once.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.files import write_text
from hiro_commons.log import Logger

log = Logger.get("WHATSAPP.HELD")

# Messages held at most: past it the oldest goes, said once. The core keeps a message within a moment, so only a long
# time without the core comes near it.
HELD_KEPT = 500


class HeldMessages:
    """Messages handed to the core and not kept by it yet, oldest first, saved in one file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._held: dict[str, dict] = {}
        self._saving = asyncio.Lock()
        self._said_full = False

    @property
    def path(self) -> Path:
        return self._path

    async def load(self) -> None:
        """Read what a previous run held. A file that can't be read is said, and the plugin goes on without it."""
        try:
            self._held = await asyncio.to_thread(_read, self._path)
        except (OSError, ValueError) as exc:
            log.warning("⚠️ WhatsApp's held messages couldn't be read — those not kept are lost", error=str(exc),
                        path=str(self._path))
            self._held = {}

    def all(self) -> list[UnifiedMessage]:
        """The held messages, oldest first."""
        return [UnifiedMessage.model_validate(frame) for frame in self._held.values()]

    def holds(self, msg_id: str) -> bool:
        return msg_id in self._held

    async def hold(self, msg: UnifiedMessage) -> None:
        self._held[msg.routing.id] = msg.model_dump(mode="json")
        while len(self._held) > HELD_KEPT:
            dropped = next(iter(self._held))
            del self._held[dropped]
            if not self._said_full:
                self._said_full = True
                log.warning("⚠️ WhatsApp holds the most messages it keeps for the core — the oldest go",
                            limit=HELD_KEPT, msg_id=dropped)
        await self._save()

    async def release(self, msg_id: str) -> None:
        """The core kept it."""
        if self._held.pop(msg_id, None) is None:
            return
        if len(self._held) < HELD_KEPT:
            self._said_full = False
        await self._save()

    async def _save(self) -> None:
        async with self._saving:
            frames = list(self._held.values())
            try:
                await asyncio.to_thread(_write, self._path, frames)
            except OSError as exc:
                # Held in memory still: a message is lost only if the plugin also stops before the core keeps it
                log.warning("⚠️ WhatsApp's held messages couldn't be saved", error=str(exc), path=str(self._path))


def _write(path: Path, frames: list[dict]) -> None:
    write_text(path, json.dumps(frames, ensure_ascii=False), keep_previous=False)


def _read(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    frames = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(frames, list):
        raise ValueError("held messages: a list was expected")
    return {str(frame["routing"]["id"]): frame for frame in frames}
