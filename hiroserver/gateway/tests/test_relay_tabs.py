"""Two web tabs, one device (Row 1 Ground, "The small fixes"): the web app keeps one identity for the whole browser,
so two tabs are one device. The gateway takes both connections and sends each reply to both; HiroServer hears
"connected" at the first and "gone" at the last. HiroServer's own connection stays one (the March 5, 2026 rule)."""

from __future__ import annotations

import asyncio
import json

import pytest
from hiro_channel_sdk.constants import AUTH_ROLE_DESKTOP, AUTH_ROLE_DEVICE, WS_CLOSE_DUPLICATE_DEVICE

from hirogateway import relay


class _Socket:
    def __init__(self, address: str = "192.168.1.20") -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self.remote_address = (address, 50000)

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


REPLY_ID = "6f1c2a3b-4d5e-4f60-8a71-92b3c4d5e6f7"


def _reply(target: str) -> str:
    return json.dumps({"target_device_id": target, "payload": {
        "version": "0.1", "message_type": "message",
        "routing": {"id": REPLY_ID, "channel": "devices", "direction": "outbound", "sender_id": "hiro"},
        "content": [{"content_type": "text", "body": "Hello from Hiro"}],
    }})


@pytest.fixture
def server(monkeypatch) -> _Socket:
    core = _Socket()
    monkeypatch.setattr(relay, "_registry", {"server": [core]})
    monkeypatch.setattr(relay, "_device_roles", {"server": AUTH_ROLE_DESKTOP})
    monkeypatch.setattr(relay, "_device_names", {})
    monkeypatch.setattr(relay, "_allowed_devices", None)
    monkeypatch.setattr(relay, "_desktop_ws", core)
    return core


def _events(core: _Socket) -> list[str]:
    return [f["type"] for f in core.sent if f.get("type", "").startswith("device_")]


def test_two_tabs_both_get_every_reply_and_the_core_hears_one_connection(server: _Socket) -> None:
    tab_a, tab_b = _Socket(), _Socket()

    async def scenario() -> None:
        assert await relay.register("web-1", tab_a, role=AUTH_ROLE_DEVICE)
        assert await relay.register("web-1", tab_b, role=AUTH_ROLE_DEVICE)  # before, refused as a duplicate
        await relay.relay_message("server", _reply("web-1"))

    asyncio.run(scenario())
    assert tab_b.closed is None
    assert [f["payload"]["routing"]["id"] for f in tab_a.sent] == [REPLY_ID]
    assert [f["payload"]["routing"]["id"] for f in tab_b.sent] == [REPLY_ID]
    # "connected" once, at the first tab; the second tab is a change of its connections (Ground B phase 2)
    assert _events(server) == ["device_connected", "device_connections"]
    assert server.sent[-1]["connections"] == 2 and server.sent[-1]["addresses"] == ["192.168.1.20"]


def test_the_core_hears_gone_only_when_the_last_tab_closes(server: _Socket) -> None:
    tab_a, tab_b = _Socket(), _Socket()

    async def scenario() -> list[str]:
        await relay.register("web-1", tab_a, role=AUTH_ROLE_DEVICE)
        await relay.register("web-1", tab_b, role=AUTH_ROLE_DEVICE)
        await relay.unregister("web-1", tab_a)
        after_first = _events(server)
        await relay.relay_message("server", _reply("web-1"))
        await relay.unregister("web-1", tab_b)
        return after_first

    after_first = asyncio.run(scenario())
    # one tab left: still connected, now with one connection
    assert after_first == ["device_connected", "device_connections", "device_connections"]
    assert server.sent[2]["connections"] == 1
    assert tab_a.sent == [] and len(tab_b.sent) == 1  # the closed tab gets nothing
    assert _events(server)[-1] == "device_disconnected"
    assert _events(server).count("device_disconnected") == 1
    assert "web-1" not in relay._registry and "web-1" not in relay._device_roles


def test_a_reconnect_shows_each_reply_once_on_each_socket(server: _Socket) -> None:
    """The one risk: a phone that reconnects before its old socket closes holds both for a moment. A reply then
    reaches each socket once, with the same message id, so the app (on its new socket) shows it once; the old socket
    is dead. Once the old one closes, the next reply reaches the new one only, and the core never heard "gone"."""
    old, new = _Socket(), _Socket()

    async def scenario() -> None:
        await relay.register("phone-1", old, role=AUTH_ROLE_DEVICE)
        await relay.register("phone-1", new, role=AUTH_ROLE_DEVICE)  # the reconnect, before the old one closed
        await relay.relay_message("server", _reply("phone-1"))
        await relay.unregister("phone-1", old)
        await relay.relay_message("server", _reply("phone-1"))

    asyncio.run(scenario())
    assert [f["payload"]["routing"]["id"] for f in old.sent] == [REPLY_ID]
    assert [f["payload"]["routing"]["id"] for f in new.sent] == [REPLY_ID, REPLY_ID]
    assert "device_disconnected" not in _events(server)


def test_the_cores_own_connection_stays_one(server: _Socket) -> None:
    second = _Socket()
    assert asyncio.run(relay.register("server", second, role=AUTH_ROLE_DESKTOP)) is False
    assert second.closed is not None and second.closed[0] == WS_CLOSE_DUPLICATE_DEVICE
    assert relay._registry["server"] == [server]


def test_a_device_removed_in_the_admin_loses_every_tab(server: _Socket) -> None:
    tab_a, tab_b = _Socket(), _Socket()

    async def scenario() -> None:
        await relay.register("web-1", tab_a, role=AUTH_ROLE_DEVICE)
        await relay.register("web-1", tab_b, role=AUTH_ROLE_DEVICE)
        await relay._set_allowed_devices({"type": "allowed_devices", "device_ids": []})

    asyncio.run(scenario())
    assert tab_a.closed is not None and tab_b.closed is not None


def test_a_copy_from_another_place_is_told_with_both_addresses(server: _Socket) -> None:
    """A copy of a device's key connecting from elsewhere (Ground B phase 2): the core hears both addresses, and warns
    of it; before, the gateway let the copy in with only an info line of its own."""
    phone, copy = _Socket("192.168.1.20"), _Socket("10.0.0.7")

    async def scenario() -> None:
        await relay.register("phone-1", phone, role=AUTH_ROLE_DEVICE)
        await relay.register("phone-1", copy, role=AUTH_ROLE_DEVICE)

    asyncio.run(scenario())
    told = [f for f in server.sent if f.get("type") == "device_connections"]
    assert told[-1]["connections"] == 2
    assert told[-1]["addresses"] == ["10.0.0.7", "192.168.1.20"]


class _SlowCore(_Socket):
    """The core's socket, slow to take a "gone" frame: what another connection does meanwhile is what races."""

    def __init__(self) -> None:
        super().__init__()
        self.hold = asyncio.Event()

    async def send(self, text: str) -> None:
        if json.loads(text).get("type") == "device_disconnected":
            await self.hold.wait()
        await super().send(text)


def test_the_core_hears_a_devices_changes_in_the_order_they_happened(monkeypatch) -> None:
    """A phone's last tab closes while a new one opens: told after the registry's lock, the core heard the new
    "connected" before the old "gone", and showed the phone gone while it was on."""
    core = _SlowCore()
    monkeypatch.setattr(relay, "_registry", {"server": [core]})
    monkeypatch.setattr(relay, "_device_roles", {"server": AUTH_ROLE_DESKTOP})
    monkeypatch.setattr(relay, "_device_names", {})
    monkeypatch.setattr(relay, "_allowed_devices", None)
    monkeypatch.setattr(relay, "_desktop_ws", core)
    monkeypatch.setattr(relay, "_registry_lock", asyncio.Lock())
    monkeypatch.setattr(relay, "_pairing_lock", asyncio.Lock())
    old_tab, new_tab = _Socket(), _Socket()

    async def scenario() -> None:
        assert await relay.register("web-1", old_tab, role=AUTH_ROLE_DEVICE)
        leaving = asyncio.create_task(relay.unregister("web-1", old_tab))
        await asyncio.sleep(0)  # the old tab's "gone" is on its way, held at the core's socket
        joining = asyncio.create_task(relay.register("web-1", new_tab, role=AUTH_ROLE_DEVICE))
        await asyncio.sleep(0.01)
        core.hold.set()
        await asyncio.gather(leaving, joining)

    asyncio.run(scenario())

    assert _events(core) == ["device_connected", "device_disconnected", "device_connected"]
    assert relay._registry["web-1"] == [new_tab]
