"""Which paired devices hold a live pass, and its renewal while they are used (Ground B, phase 2, Q3).

A phone's pass used to end 30 days after pairing, with nothing to renew it: every phone stopped working then, and one
connected at that moment looked connected while the core dropped what it sent. Now:

- **Renewed while used:** each time a paired device speaks to the core (it connects, or a frame arrives from it), its
  pass ends ``attestation_expires_days`` from then (``domain/pairing.renew_device_pass``), at most once an hour: one
  write an hour, not one per frame. A phone in use never runs out; a copy nobody uses still stops by itself.
- **Kept in memory:** every frame a phone sends asks whether its sender may talk; the answer comes from this copy of
  the devices' pass ends, read again when the devices change (paired, removed), never from the database per frame.
- **A pass that ends is said:** the gateway follows the core's list of devices with a live pass, and that list only
  changes when a device is paired or removed. A pass that ends with time is found here, at the device's next frame,
  and announced as a devices change, so the gateway hears the new list, cuts the device off and tells it why: it
  shows "Pair again" instead of "Connecting" for good.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hiro_commons import tasks
from hiro_commons.log import Logger

from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.pairing import load_approved_devices, renew_device_pass

log = Logger.get("DEVICE.PASS")

RENEW_EVERY = timedelta(hours=1)


def _pass_ends(workspace_path: Path) -> dict[str, datetime | None]:
    """Each paired device's pass end (None: no end)."""
    return {d.device_id: d.expires_at for d in load_approved_devices(workspace_path)}


class DevicePasses:
    """The paired devices' passes, kept in memory, and their renewal. Used on the loop only."""

    def __init__(self, workspace_path: Path, days: int) -> None:
        self._workspace_path = workspace_path
        self._days = days
        # device_id -> its pass end; None until first read
        self._ends: dict[str, datetime | None] | None = None
        # device_id -> when its pass was last renewed by this process
        self._renewed: dict[str, datetime] = {}

    async def reload(self) -> None:
        """Reads the devices' pass ends again (a device was paired or removed)."""
        self._ends = await asyncio.to_thread(_pass_ends, self._workspace_path)

    async def _known(self) -> dict[str, datetime | None]:
        if self._ends is None:
            await self.reload()
        assert self._ends is not None
        return self._ends

    async def live_ids(self) -> list[str]:
        """The devices whose pass hasn't ended: the list the gateway lets in."""
        now = datetime.now(UTC)
        return sorted(d for d, ends in (await self._known()).items() if ends is None or ends > now)

    async def allows(self, device_id: str) -> bool:
        """Whether ``device_id`` holds a live pass. One whose pass just ended is announced (see the module's doc)."""
        known = await self._known()
        if device_id not in known:
            return False
        ends = known[device_id]
        if ends is None or ends > datetime.now(UTC):
            return True
        # Its pass ended with time: announced once (it leaves the copy), so the gateway cuts it off and says why.
        del known[device_id]
        log.info("Device pass ended — the device must pair again", device_id=device_id, ended=ends.isoformat())
        get_domain_event_bus().publish(
            DomainEvent(type=DomainEventType.DEVICES_CHANGED, workspace_path=self._workspace_path, payload={})
        )
        return False

    def seen(self, device_id: str) -> None:
        """A paired device spoke: renew its pass in a thread unless it was renewed within the hour."""
        if not device_id:
            return
        now = datetime.now(UTC)
        last = self._renewed.get(device_id)
        if last is not None and now - last < RENEW_EVERY:
            return
        self._renewed[device_id] = now
        tasks.keep(self._renew(device_id, now), name=f"device-pass-{device_id}")

    async def _renew(self, device_id: str, now: datetime) -> None:
        ends = await asyncio.to_thread(renew_device_pass, self._workspace_path, device_id, self._days, now)
        if ends is None:
            # Not paired, or its pass already ended: nothing to renew (the core refuses its frames). Try again next
            # time it speaks, in case it was paired again since.
            self._renewed.pop(device_id, None)
            log.debug("Device pass not renewed — not paired, or its pass already ended", device_id=device_id)
            return
        if self._ends is not None and device_id in self._ends:
            self._ends[device_id] = ends
        log.fineinfo("Device pass renewed", device_id=device_id, ends=ends.isoformat())
