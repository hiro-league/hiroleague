"""The core with many phones at once, on real files (Ground B, phase 2: phones keep working).

What these tests hold depends on the operating system (SQLite's file locks, threads, the clock), so they run in the
core's suite, which the test lab runs on every system:

- many phones speaking at once each get their pass renewed once, from threads writing one database file;
- a renewal never brings back a phone the owner removed, and never collides with a phone being paired;
- the phone's requests leave the core's loop free while they read the database or files;
- the upgrade that gives every phone a fresh pass happens once, whole, even when two processes start at once.
"""

from __future__ import annotations

import asyncio
import random
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hirocli.domain import db as db_module
from hirocli.domain import pairing
from hirocli.domain.pairing import (
    ApprovedDevice,
    load_approved_devices,
    renew_device_pass,
    revoke_approved_device,
    upsert_approved_device,
)
from hirocli.runtime import device_passes, request_methods
from hirocli.runtime.device_passes import DevicePasses

from hiro_commons import tasks


class _Bus:
    def publish(self, _event) -> None:
        return None


@pytest.fixture(autouse=True)
def _quiet_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pairing, "get_domain_event_bus", _Bus)


def _pair(workspace: Path, device_id: str, *, ends_in: timedelta = timedelta(days=1)) -> None:
    now = datetime.now(UTC)
    upsert_approved_device(
        workspace, ApprovedDevice(device_id=device_id, device_public_key="pk", paired_at=now, expires_at=now + ends_in),
    )


def _devices(workspace: Path) -> dict[str, ApprovedDevice]:
    return {d.device_id: d for d in load_approved_devices(workspace)}


async def _kept_tasks_done(timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while tasks.running():
        assert time.monotonic() < deadline, "renewals never finished"
        await asyncio.sleep(0.01)


def test_many_phones_speaking_at_once_are_each_renewed_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Thirty phones, forty frames each, in a shuffled order: one renewal per phone, all written to the same file
    from threads at once, none lost."""
    phones = [f"phone-{i}" for i in range(30)]
    for phone in phones:
        _pair(tmp_path, phone)
    renewals: list[str] = []
    real_renew = device_passes.renew_device_pass

    def counted(workspace: Path, device_id: str, days: int, now: datetime) -> datetime | None:
        renewals.append(device_id)
        return real_renew(workspace, device_id, days, now)

    monkeypatch.setattr(device_passes, "renew_device_pass", counted)
    passes = DevicePasses(tmp_path, 30)
    frames = [p for p in phones for _ in range(40)]
    random.Random(3).shuffle(frames)

    async def speak() -> None:
        for i, phone in enumerate(frames):
            passes.seen(phone)
            if i % 50 == 0:
                await asyncio.sleep(0)  # let renewals already started run beside new frames
        await _kept_tasks_done()

    asyncio.run(speak())

    assert sorted(renewals) == sorted(phones)
    later = datetime.now(UTC) + timedelta(days=29)
    stored = _devices(tmp_path)
    assert all(stored[p].expires_at > later and stored[p].last_seen_at is not None for p in phones)


def test_a_renewal_never_brings_back_a_phone_the_owner_removed(tmp_path: Path) -> None:
    """Renewals keep coming from threads while the owner removes the phone: once removed, it stays removed."""
    _pair(tmp_path, "phone-1")
    removed = threading.Event()
    renewed_after_removal: list[datetime] = []

    def keep_renewing() -> None:
        for _ in range(150):
            was_removed = removed.is_set()
            ends = renew_device_pass(tmp_path, "phone-1", 30)
            if was_removed and ends is not None:
                renewed_after_removal.append(ends)

    workers = [threading.Thread(target=keep_renewing) for _ in range(6)]
    for worker in workers:
        worker.start()
    time.sleep(0.05)
    assert revoke_approved_device(tmp_path, "phone-1")
    removed.set()
    for worker in workers:
        worker.join()

    assert "phone-1" not in _devices(tmp_path)
    assert renewed_after_removal == []


def test_renewals_and_new_pairings_share_the_file_without_a_lock_error(tmp_path: Path) -> None:
    """Phones renewed from threads while new phones are paired: SQLite's file lock behaves differently on Windows,
    Linux and macOS, and a "database is locked" here would refuse a phone's frames."""
    for i in range(10):
        _pair(tmp_path, f"phone-{i}")
    errors: list[BaseException] = []

    def renew_all() -> None:
        try:
            for round_ in range(30):
                for i in range(10):
                    renew_device_pass(tmp_path, f"phone-{i}", 30, datetime.now(UTC) + timedelta(seconds=round_))
        except BaseException as exc:  # recorded for the assertion below, the thread's only way to report it
            errors.append(exc)

    def pair_new(start: int) -> None:
        try:
            for i in range(start, start + 40):
                _pair(tmp_path, f"new-{i}")
        except BaseException as exc:  # recorded for the assertion below
            errors.append(exc)

    workers = [threading.Thread(target=renew_all) for _ in range(4)]
    workers += [threading.Thread(target=pair_new, args=(n * 100,)) for n in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert errors == []
    assert len(_devices(tmp_path)) == 10 + 3 * 40


# The phone's requests leave the loop -------------------------------------------------------------------------------

BLOCK_SECONDS = 0.5
# A loop left free answers a 10 ms tick within this, even on a slow lab machine; a loop held by the request misses
# it by the whole block.
FREE_LOOP_GAP_SECONDS = 0.25


class _SlowTool:
    """Stands in for a tool whose database read takes long: it holds the thread that runs it."""

    def __init__(self, answer: Any) -> None:
        self._answer = answer

    def execute(self, **_kwargs: Any) -> Any:
        time.sleep(BLOCK_SECONDS)
        return self._answer


def _ctx(workspace: Path) -> Any:
    return SimpleNamespace(workspace_path=workspace, own_user=lambda: None, resource_versions=None, msg=None)


def _slow_requests(monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[Any, dict[str, Any]]]:
    monkeypatch.setattr(request_methods, "ConversationChannelListTool", lambda: _SlowTool(SimpleNamespace(channels=[])))
    monkeypatch.setattr(request_methods, "MessageHistoryTool", lambda: _SlowTool(SimpleNamespace(messages=[])))
    monkeypatch.setattr(request_methods, "PolicyGetTool", lambda: _SlowTool(SimpleNamespace(snapshot={})))
    monkeypatch.setattr(request_methods, "_own_conversation", lambda _ctx, _channel: None)
    monkeypatch.setattr(request_methods, "_characters_with_photos", lambda _ctx: _SlowTool([]).execute())
    return {
        "channels.list": (request_methods.handle_channels_list, {}),
        "messages.history": (request_methods.handle_messages_history, {"channel_id": 1}),
        "policy.get": (request_methods.handle_policy_get, {}),
        "characters.list": (request_methods.handle_characters_list, {}),
    }


@pytest.mark.parametrize("method", ["channels.list", "messages.history", "policy.get", "characters.list"])
def test_a_slow_phone_request_leaves_the_loop_free(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
    handler, params = _slow_requests(monkeypatch)[method]

    async def measure() -> float:
        longest = 0.0
        request = asyncio.create_task(handler(params, _ctx(tmp_path)))
        last = time.perf_counter()
        while not request.done():
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            longest = max(longest, now - last)
            last = now
        await request
        return longest

    assert asyncio.run(measure()) < FREE_LOOP_GAP_SECONDS


def test_ten_phones_asking_at_once_are_answered_side_by_side(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ten slow history reads at once take about one read's time, not ten: they run in threads, not in turn."""
    handler, params = _slow_requests(monkeypatch)["messages.history"]

    async def ask_all() -> float:
        started = time.perf_counter()
        await asyncio.gather(*(handler(params, _ctx(tmp_path)) for _ in range(10)))
        return time.perf_counter() - started

    assert asyncio.run(ask_all()) < BLOCK_SECONDS * 5


# The upgrade that gives every phone a fresh pass ------------------------------------------------------------------

def _old_workspace(workspace: Path, phones: int) -> Path:
    """A workspace from before passes were renewed: its devices table has no ``last_seen_at``, its passes ended."""
    path = db_module.db_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE devices (device_id TEXT PRIMARY KEY, device_public_key TEXT NOT NULL, paired_at TEXT NOT NULL, "
            "expires_at TEXT, metadata TEXT NOT NULL DEFAULT '{}', device_name TEXT, person_id TEXT NOT NULL DEFAULT '')"
        )
        conn.executemany(
            "INSERT INTO devices (device_id, device_public_key, paired_at, expires_at) VALUES (?, 'pk', ?, ?)",
            [(f"phone-{i}", "2026-10-01T10:00:00Z", "2026-10-31T10:00:00Z") for i in range(phones)],
        )
    return path


def _start_again(workspace: Path) -> None:
    db_module._initialized.discard(str(workspace.resolve()))
    db_module.ensure_db(workspace)


def test_an_upgrade_cut_short_is_tried_again_at_the_next_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The new column and the renewal are one step: cut between them (another process holding the file), neither is
    kept, and the next start does both. Apart, the column stayed and the renewal never ran again."""
    _old_workspace(tmp_path, 3)

    def held(_when: datetime) -> str:
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as patch:
        patch.setattr(db_module, "utc_iso", held)
        with pytest.raises(sqlite3.OperationalError):
            _start_again(tmp_path)

    _start_again(tmp_path)

    later = datetime.now(UTC) + timedelta(days=29)
    assert all(d.expires_at > later for d in _devices(tmp_path).values())


def test_two_starts_at_once_renew_once_without_a_lock_error(tmp_path: Path) -> None:
    """The server and a command opening an old workspace at the same moment: one does the upgrade, the other finds it
    done; SQLite's lock waits differ by system."""
    _old_workspace(tmp_path, 20)
    errors: list[BaseException] = []
    gate = threading.Barrier(4)

    def start() -> None:
        try:
            gate.wait()
            _start_again(tmp_path)
        except BaseException as exc:  # recorded for the assertion below
            errors.append(exc)

    workers = [threading.Thread(target=start) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert errors == []
    devices = _devices(tmp_path)
    assert len(devices) == 20
    ends = {d.expires_at for d in devices.values()}
    assert len(ends) == 1 and next(iter(ends)) > datetime.now(UTC) + timedelta(days=29)
