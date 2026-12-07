"""The phone's requests and connections (Ground B, phase 2: phones keep working).

- A history page is capped, whatever the phone asks.
- A phone removes its own pairing with ``device.unpair``; only the phone that asks.
- A device's connections from more than one place are warned of, and shown on the Devices page.
- A photo's hash is remembered while the file is unchanged.
"""

from __future__ import annotations

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.admin.features.devices.service import with_links
from hirocli.domain import blob_store, pairing
from hirocli.domain.pairing import ApprovedDevice, paired_device_ids, upsert_approved_device
from hirocli.runtime import request_methods
from hirocli.runtime.graph_event_subscriber import VOICED_INLINE_MAX_BYTES, audio_inside_frame
from hirocli.runtime.infra_event_handlers import InfraEventHandlers
from hirocli.runtime.request_methods import HISTORY_PAGE_MAX, handle_device_unpair, handle_messages_history


class _Bus:
    def publish(self, _event) -> None:
        return None


@pytest.fixture(autouse=True)
def _quiet_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pairing, "get_domain_event_bus", _Bus)


def _request_ctx(workspace: Path, sender: str) -> Any:
    msg = UnifiedMessage(
        routing=MessageRouting(channel="devices", direction="inbound", sender_id=sender),
        content=[ContentItem(content_type="text", body="")],
    )
    return SimpleNamespace(workspace_path=workspace, msg=msg, own_user=lambda: None)


def _pair(workspace: Path, device_id: str) -> None:
    now = datetime.now(UTC)
    upsert_approved_device(
        workspace,
        ApprovedDevice(device_id=device_id, device_public_key="pk", paired_at=now, expires_at=now + timedelta(days=30)),
    )


@pytest.mark.parametrize(("asked", "read"), [(None, 50), (50, 50), (100000, HISTORY_PAGE_MAX), (0, 50)])
def test_a_history_page_is_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asked: Any, read: int) -> None:
    limits: list[int] = []

    class _History:
        def execute(self, **kwargs: Any) -> Any:
            limits.append(kwargs["limit"])
            return SimpleNamespace(messages=[])

    monkeypatch.setattr(request_methods, "MessageHistoryTool", _History)
    monkeypatch.setattr(request_methods, "_own_conversation", lambda _ctx, _channel: None)
    params: dict[str, Any] = {"channel_id": 1}
    if asked is not None:
        params["limit"] = asked

    asyncio.run(handle_messages_history(params, _request_ctx(tmp_path, "phone-1")))

    assert limits == [read]


def test_a_phone_removes_its_own_pairing_only(tmp_path: Path) -> None:
    _pair(tmp_path, "phone-1")
    _pair(tmp_path, "phone-2")

    answer = asyncio.run(handle_device_unpair({"device_id": "phone-2"}, _request_ctx(tmp_path, "phone-1")))

    assert answer == {"removed": True}
    assert paired_device_ids(tmp_path) == {"phone-2"}  # a param naming another phone is ignored


def test_a_phone_already_removed_says_so(tmp_path: Path) -> None:
    pairing.ensure_db(tmp_path)
    assert asyncio.run(handle_device_unpair({}, _request_ctx(tmp_path, "phone-1"))) == {"removed": False}


def _handlers(workspace: Path) -> tuple[InfraEventHandlers, SimpleNamespace]:
    ctx = SimpleNamespace(
        workspace_path=workspace, device_links={}, device_passes=SimpleNamespace(seen=lambda _device_id: None),
    )
    return InfraEventHandlers(ctx), ctx  # type: ignore[arg-type]


def test_connections_from_two_places_are_warned_of(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    handlers, ctx = _handlers(tmp_path)
    with caplog.at_level(logging.INFO):
        asyncio.run(handlers.handle_device_connected("devices", "device_connected",
                                                     {"device_id": "phone-1", "connections": 1,
                                                      "addresses": ["192.168.1.20"]}))
        asyncio.run(handlers.handle_device_connections("devices", "device_connections",
                                                       {"device_id": "phone-1", "connections": 2,
                                                        "addresses": ["192.168.1.20", "10.0.0.7"]}))

    assert ctx.device_links["phone-1"] == {"connections": 2, "addresses": ["10.0.0.7", "192.168.1.20"],
                                           "app_version": None}
    warned = [r for r in caplog.records if "places at once" in r.getMessage()]
    assert len(warned) == 1 and warned[0].levelname == "WARNING"


def test_the_app_version_a_phone_said_is_kept_and_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The core knows which app each phone runs, from its sign-in (Ground B phase 3); a later change of its
    connections, which doesn't carry it, keeps it."""
    handlers, ctx = _handlers(tmp_path)
    with caplog.at_level(logging.INFO):
        asyncio.run(handlers.handle_device_connected("devices", "device_connected",
                                                     {"device_id": "phone-1", "device_name": "Pixel",
                                                      "app_version": "0.1.0+1"}))
        asyncio.run(handlers.handle_device_connections("devices", "device_connections",
                                                       {"device_id": "phone-1", "connections": 2}))

    assert ctx.device_links["phone-1"]["app_version"] == "0.1.0+1"
    said = [r for r in caplog.records if "Device connected — Pixel · app 0.1.0+1" in r.getMessage()]
    assert len(said) == 1 and said[0].levelname == "INFO"


def test_two_tabs_in_one_place_are_no_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    handlers, ctx = _handlers(tmp_path)
    with caplog.at_level(logging.WARNING):
        asyncio.run(handlers.handle_device_connections("devices", "device_connections",
                                                       {"device_id": "web-1", "connections": 2,
                                                        "addresses": ["192.168.1.20"]}))
    assert ctx.device_links["web-1"]["connections"] == 2
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_a_device_that_leaves_is_no_longer_shown_connected(tmp_path: Path) -> None:
    handlers, ctx = _handlers(tmp_path)
    ctx.device_links["phone-1"] = {"connections": 1, "addresses": ["192.168.1.20"]}
    asyncio.run(handlers.handle_device_disconnected("devices", "device_disconnected", {"device_id": "phone-1"}))
    assert ctx.device_links == {}


def test_the_devices_page_row_says_where_a_device_connects_from() -> None:
    row = {"device_id": "phone-1"}
    assert with_links(row, None) == {"device_id": "phone-1", "connections": 0, "addresses": [], "elsewhere": False}
    assert with_links(row, {"connections": 2, "addresses": ["10.0.0.7", "192.168.1.20"]})["elsewhere"] is True
    assert with_links(row, {"connections": 2, "addresses": ["192.168.1.20"]})["elsewhere"] is False


def test_a_photos_hash_is_remembered_until_the_file_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    photo = tmp_path / "hiro.png"
    photo.write_bytes(b"first")
    reads: list[Path] = []
    real_read = Path.read_bytes

    def counted(self: Path) -> bytes:
        reads.append(self)
        return real_read(self)

    blob_store._hash_of.cache_clear()
    monkeypatch.setattr(Path, "read_bytes", counted)
    first = blob_store.blob_id_for_file(photo)
    assert blob_store.blob_id_for_file(photo) == first
    assert len(reads) == 1  # the second ask is remembered

    photo.write_bytes(b"second, longer")
    assert blob_store.blob_id_for_file(photo) != first
    assert len(reads) == 2


def test_a_photo_replaced_by_one_of_the_same_size_and_time_gets_its_own_hash(tmp_path: Path) -> None:
    """A photo saved as a new file and renamed over the old one, of the same size, with the old one's time (a coarse
    clock, or a copy that keeps times): it is another file, so it is hashed again. Real files: how a file's identity
    and times behave differs by system."""
    blob_store._hash_of.cache_clear()
    photo = tmp_path / "hiro.png"
    photo.write_bytes(b"AAAA")
    before = blob_store.blob_id_for_file(photo)
    kept_time = photo.stat().st_mtime_ns

    fresh = tmp_path / "hiro.png.new"
    fresh.write_bytes(b"BBBB")
    os.utime(fresh, ns=(kept_time, kept_time))
    os.replace(fresh, photo)

    assert blob_store.blob_id_for_file(photo) == blob_store.blob_id_for_bytes(b"BBBB") != before


def test_photos_hashed_from_many_threads_at_once_are_each_right(tmp_path: Path) -> None:
    blob_store._hash_of.cache_clear()
    photos = []
    for i in range(20):
        photo = tmp_path / f"p{i}.png"
        photo.write_bytes(f"photo {i}".encode() * 100)
        photos.append(photo)

    def hash_all(_: int) -> list[str]:
        return [blob_store.blob_id_for_file(p) for p in photos]

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(hash_all, range(32)))

    expected = [blob_store.blob_id_for_bytes(p.read_bytes()) for p in photos]
    assert all(r == expected for r in results)


def test_a_spoken_reply_too_long_for_the_gateway_goes_without_its_audio_inside() -> None:
    """Past the gateway's frame limit the core's whole link to the gateway closed; now the phone fetches the file."""
    short, long = "a" * 1000, "a" * (VOICED_INLINE_MAX_BYTES + 1)
    assert audio_inside_frame("devices", short) == short
    assert audio_inside_frame("devices", long) == ""
    assert audio_inside_frame("whatsapp", long) == long  # its link takes far more
