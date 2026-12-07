"""A phone's pass is renewed while it is used (Ground B, phase 2, Q3).

Before, the pass ended 30 days after pairing and nothing renewed it: every phone stopped working then. Now each time a
paired device speaks to the core its pass moves on; a device whose pass already ended, or that was removed, must pair
again; and the first start after the change gives every phone still paired a fresh pass.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path

import pytest

from hirocli.domain import db as db_module
from hirocli.domain import events as db_module_events
from hirocli.domain import pairing
from hirocli.domain.db import db_path, ensure_db
from hirocli.domain.pairing import ApprovedDevice, load_approved_devices, renew_device_pass, upsert_approved_device
from hirocli.runtime import device_passes
from hirocli.runtime.device_passes import DevicePasses


class _Bus:
    def publish(self, _event) -> None:
        return None


@pytest.fixture(autouse=True)
def _quiet_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pairing, "get_domain_event_bus", _Bus)


def _pair(workspace: Path, device_id: str, *, ends_in: timedelta) -> None:
    now = datetime.now(UTC)
    upsert_approved_device(
        workspace, ApprovedDevice(device_id=device_id, device_public_key="pk", paired_at=now, expires_at=now + ends_in),
    )


def _device(workspace: Path, device_id: str) -> ApprovedDevice:
    return next(d for d in load_approved_devices(workspace) if d.device_id == device_id)


async def _renewals_end() -> None:
    """Until the renewals started have ended: they run in a thread, and a fixed wait missed one on a slow Windows 10."""
    deadline = time.monotonic() + 30
    while device_passes.tasks.running():
        assert time.monotonic() < deadline, "a renewal didn't end in 30 s"
        await asyncio.sleep(0.01)


class _Clock(datetime):
    """The clock the passes read, moved by the test: a pass ending in 300 ms of real time had ended on a slow Windows
    10 before the test's first look."""

    at = datetime.now(UTC)

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> datetime:  # noqa: ARG003 — always UTC here
        return cls.at


def test_a_device_in_use_gets_a_new_end_and_is_seen(tmp_path: Path) -> None:
    _pair(tmp_path, "phone-1", ends_in=timedelta(days=2))
    now = datetime.now(UTC)

    ends = renew_device_pass(tmp_path, "phone-1", 30, now)

    device = _device(tmp_path, "phone-1")
    assert ends == now + timedelta(days=30)
    assert device.expires_at is not None and abs(device.expires_at - ends) < timedelta(seconds=1)
    assert device.last_seen_at is not None and abs(device.last_seen_at - now) < timedelta(seconds=1)


def test_a_pass_that_already_ended_is_not_renewed(tmp_path: Path) -> None:
    """An unused copy stops by itself: once its pass ended, speaking again doesn't bring it back."""
    _pair(tmp_path, "phone-old", ends_in=-timedelta(minutes=1))
    assert renew_device_pass(tmp_path, "phone-old", 30) is None
    assert _device(tmp_path, "phone-old").last_seen_at is None


def test_a_device_that_isnt_paired_is_not_renewed(tmp_path: Path) -> None:
    ensure_db(tmp_path)
    assert renew_device_pass(tmp_path, "phone-unknown", 30) is None


def test_a_busy_device_is_renewed_once_an_hour(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def renew(_workspace: Path, device_id: str, _days: int, _now: datetime) -> datetime:
        calls.append(device_id)
        return datetime.now(UTC)

    monkeypatch.setattr(device_passes, "renew_device_pass", renew)
    passes = DevicePasses(tmp_path, 30)

    async def frames() -> None:
        for _ in range(5):
            passes.seen("phone-1")
        passes.seen("phone-2")
        await _renewals_end()

    asyncio.run(frames())
    assert sorted(calls) == ["phone-1", "phone-2"]


def test_a_device_not_renewed_is_tried_again_next_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Paired again since, it should keep its new pass: a refusal isn't remembered for the hour."""
    calls: list[str] = []

    def renew(_workspace: Path, device_id: str, _days: int, _now: datetime) -> None:
        calls.append(device_id)

    monkeypatch.setattr(device_passes, "renew_device_pass", renew)
    passes = DevicePasses(tmp_path, 30)

    async def frames() -> None:
        passes.seen("phone-1")
        await _renewals_end()
        passes.seen("phone-1")
        await _renewals_end()

    asyncio.run(frames())
    assert calls == ["phone-1", "phone-1"]


def test_the_first_start_after_the_change_gives_every_phone_a_fresh_pass(tmp_path: Path) -> None:
    """Phones paired more than 30 days ago were refused; the first start with renewal gives each still paired a new
    pass to start from, once (the devices table gains ``last_seen_at`` then)."""
    path = db_path(tmp_path)
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE devices (device_id TEXT PRIMARY KEY, device_public_key TEXT NOT NULL, paired_at TEXT NOT NULL, "
            "expires_at TEXT, metadata TEXT NOT NULL DEFAULT '{}', device_name TEXT, person_id TEXT NOT NULL DEFAULT '')"
        )
        conn.execute(
            "INSERT INTO devices (device_id, device_public_key, paired_at, expires_at) VALUES (?, ?, ?, ?)",
            ("phone-1", "pk", "2026-10-01T10:00:00Z", "2026-10-31T10:00:00Z"),
        )

    ensure_db(tmp_path)

    device = _device(tmp_path, "phone-1")
    assert device.expires_at is not None and device.expires_at > datetime.now(UTC) + timedelta(days=29)

    # Only once: a later start leaves a pass that ended alone
    db_module._initialized.discard(str(tmp_path.resolve()))
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE devices SET expires_at = '2026-11-01T10:00:00Z'")
    ensure_db(tmp_path)
    assert _device(tmp_path, "phone-1").expires_at == datetime(2026, 11, 1, 10, tzinfo=UTC)


class _Recorder:
    def __init__(self) -> None:
        self.events: list[object] = []

    def publish(self, event) -> None:
        self.events.append(event.type)


def test_a_pass_that_ended_with_time_is_refused_and_announced_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The gateway hears of a pass that ended only when the devices change: the core announces it, once, so the
    gateway cuts the phone off and tells it to pair again (before, it hung on "Connecting")."""
    _pair(tmp_path, "phone-ended", ends_in=timedelta(seconds=-1))
    _pair(tmp_path, "phone-live", ends_in=timedelta(days=3))
    bus = _Recorder()
    monkeypatch.setattr(device_passes, "get_domain_event_bus", lambda: bus)
    passes = DevicePasses(tmp_path, 30)

    async def ask() -> tuple[bool, bool, bool, list[str]]:
        return (await passes.allows("phone-ended"), await passes.allows("phone-ended"),
                await passes.allows("phone-live"), await passes.live_ids())

    first, again, live, ids = asyncio.run(ask())

    assert (first, again, live) == (False, False, True)
    assert ids == ["phone-live"]
    assert bus.events == [db_module_events.DomainEventType.DEVICES_CHANGED]


def test_the_passes_follow_a_device_paired_or_removed_once_read_again(tmp_path: Path) -> None:
    passes = DevicePasses(tmp_path, 30)
    _pair(tmp_path, "phone-1", ends_in=timedelta(days=3))

    async def run() -> list[bool]:
        seen = [await passes.allows("phone-1")]
        _pair(tmp_path, "phone-2", ends_in=timedelta(days=3))
        pairing.revoke_approved_device(tmp_path, "phone-1")
        seen.append(await passes.allows("phone-2"))  # not read again yet: the copy is the devices as last read
        await passes.reload()
        seen += [await passes.allows("phone-1"), await passes.allows("phone-2")]
        return seen

    assert asyncio.run(run()) == [True, False, False, True]


def test_a_renewal_moves_the_copy_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pass about to end, renewed by use, still lets the phone in past its old end."""
    monkeypatch.setattr(_Clock, "at", datetime.now(UTC))
    monkeypatch.setattr(device_passes, "datetime", _Clock)
    _pair(tmp_path, "phone-1", ends_in=timedelta(minutes=5))
    passes = DevicePasses(tmp_path, 30)

    async def run() -> bool:
        assert await passes.allows("phone-1")
        passes.seen("phone-1")
        await _renewals_end()
        monkeypatch.setattr(_Clock, "at", _Clock.at + timedelta(minutes=10))  # past the old end
        return await passes.allows("phone-1")

    assert asyncio.run(run()) is True
