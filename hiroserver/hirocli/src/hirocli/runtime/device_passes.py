"""A phone's pass is renewed while it is used (Ground B, phase 2, Q3).

A phone's pass used to end 30 days after pairing, with nothing to renew it: every phone stopped working then, and one
connected at that moment looked connected while the core dropped what it sent. Now each time a paired device speaks
to the core (it connects, or a frame arrives from it), its pass ends ``attestation_expires_days`` from then
(``domain/pairing.renew_device_pass``). The gateway follows the core's list of paired devices, which the end date
decides, so a phone in use never runs out, a copy nobody uses still stops by itself, and removing a phone cuts it off
at once. A device is renewed at most once an hour: one write an hour, not one per frame.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hiro_commons import tasks
from hiro_commons.log import Logger

from ..domain.pairing import renew_device_pass

log = Logger.get("DEVICE.PASS")

RENEW_EVERY = timedelta(hours=1)


class DevicePasses:
    """Renews a paired device's pass when it speaks to the core, at most once per ``RENEW_EVERY``. Called on the loop."""

    def __init__(self, workspace_path: Path, days: int) -> None:
        self._workspace_path = workspace_path
        self._days = days
        # device_id -> when its pass was last renewed by this process
        self._renewed: dict[str, datetime] = {}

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
        log.fineinfo("Device pass renewed", device_id=device_id, ends=ends.isoformat())
