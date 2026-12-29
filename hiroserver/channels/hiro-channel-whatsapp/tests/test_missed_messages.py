"""WhatsApp and messages that arrive late (Michel, Dec 3, 2026): a message carries WhatsApp's own send time, so the core
can tell one held while it was off; blue ticks go only to a message the core's tick says Hiro answers. neonize is
faked (conftest.py)."""

from __future__ import annotations

import asyncio
import importlib
import sys
from datetime import datetime, timezone
from typing import Any

import pytest
from hiro_channel_sdk.constants import EVENT_DATA_ANSWERING, EVENT_TYPE_MESSAGE_RECEIVED, MESSAGE_TYPE_EVENT
from hiro_channel_sdk.models import ContentItem, EventPayload, MessageRouting, UnifiedMessage

_MODULES = ("hiro_channel_whatsapp.wa_client", "hiro_channel_whatsapp.plugin")


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch, stub_neonize: None):
    for name in _MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module("hiro_channel_whatsapp.wa_client"), importlib.import_module("hiro_channel_whatsapp.plugin")
    for name in _MODULES:
        sys.modules.pop(name, None)


class _Bridge:
    """What the channel asks the bridge about read receipts."""

    def __init__(self, offline: Exception | None = None) -> None:
        self.read: list[str] = []
        self.forgotten: list[str] = []
        self.sent: list[str] = []
        self._offline = offline

    async def deliver_text(self, jid: str, text: str, card: Any = None, quote: Any = None) -> str:
        if self._offline is not None:
            raise self._offline
        self.sent.append(text)
        return ""

    async def send_text(self, jid: str, text: str) -> str:
        self.sent.append(text)
        return ""

    def mark_read(self, wa_msg_id: str) -> None:
        self.read.append(wa_msg_id)

    def forget_unread(self, wa_msg_id: str) -> None:
        self.forgotten.append(wa_msg_id)


@pytest.fixture
def channel(modules):
    _wa, plugin_module = modules
    plugin = plugin_module.WhatsAppChannel()
    plugin.emitted = []

    async def emit(message: Any) -> None:
        plugin.emitted.append(message)

    plugin.emit = emit
    asyncio.run(plugin.on_configure({"allowed_senders": ["201000000002"]}))
    return plugin


def _inbound(**extra: Any) -> dict[str, Any]:
    return {"sender_pn": "201000000002", "sender_jid": "1234567890@lid", "text": "hi", "msg_id": "WA-1", **extra}


def _core_tick(answering: bool) -> UnifiedMessage:
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_EVENT,
        routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server",
                               recipient_id="1234567890@lid", metadata={"wa_msg_id": "WA-1"}),
        event=EventPayload(type=EVENT_TYPE_MESSAGE_RECEIVED, ref_id="core-id", data={EVENT_DATA_ANSWERING: answering}),
    )


def test_a_message_carries_whatsapps_send_time_and_id(channel) -> None:
    sent = datetime(2026, 12, 3, 9, 15, tzinfo=timezone.utc)
    asyncio.run(channel._handle_inbound(_inbound(sent_at=int(sent.timestamp()))))

    routing = channel.emitted[0].routing
    assert routing.timestamp == sent  # before: the moment it reached the channel, hours later after a stop
    assert routing.metadata["wa_msg_id"] == "WA-1"
    # WhatsApp's own id names it, so one handed over twice (after a reconnect) is answered once by the core
    assert routing.id == "wa-WA-1"


@pytest.mark.parametrize(("answering", "forgotten"), [(True, []), (False, ["WA-1"])])
def test_the_cores_tick_gives_no_blue_ticks_and_a_missed_one_stays_unread(channel, answering, forgotten) -> None:
    # Ground B, phase 6: blue ticks came with the tick, when Hiro starts, and the answer could still not come
    channel._bridge = _Bridge()
    asyncio.run(channel.send(_core_tick(answering)))
    assert channel._bridge.read == [] and channel._bridge.forgotten == forgotten


@pytest.mark.parametrize("how", ["deliver", "send"])
def test_blue_ticks_come_when_the_reply_is_relayed(channel, how) -> None:
    channel._bridge = _Bridge()
    reply = UnifiedMessage(routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server",
                                                  metadata={"wa_msg_id": "WA-1", "wa_chat_jid": "201000000002@s"}),
                           content=[ContentItem(content_type="text", body="Hello!")])
    asyncio.run(getattr(channel, how)(reply))
    assert channel._bridge.sent == ["Hello!"] and channel._bridge.read == ["WA-1"]


def test_a_reply_whatsapp_didnt_take_gives_no_blue_ticks(channel, modules) -> None:
    from hiro_channel_sdk.base import ChannelNotSent

    wa, _plugin = modules
    channel._bridge = _Bridge(offline=wa.WhatsAppNotConnected("offline"))
    reply = UnifiedMessage(routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server",
                                                  metadata={"wa_msg_id": "WA-1", "wa_chat_jid": "201000000002@s"}),
                           content=[ContentItem(content_type="text", body="Hello!")])
    with pytest.raises(ChannelNotSent):
        asyncio.run(channel.deliver(reply))
    assert channel._bridge.read == []


def test_the_bridge_marks_read_only_what_it_was_told(modules, tmp_path, monkeypatch) -> None:
    wa, _plugin = modules

    async def noop(*_a: Any) -> None:
        return None

    bridge = wa.WhatsAppBridge(str(tmp_path / "session.db"), on_qr=noop, on_status=noop, on_message=noop)
    marked: list[Any] = []

    async def mark(event: Any) -> None:
        marked.append(event)

    monkeypatch.setattr(bridge, "_mark_read", mark)
    monkeypatch.setattr(wa, "_UNREAD_KEPT", 2)

    async def scenario() -> None:
        for wa_id in ("A", "B", "C"):  # what the bridge handed the core
            bridge._unread[wa_id] = f"event-{wa_id}"
            while len(bridge._unread) > wa._UNREAD_KEPT:
                bridge._unread.popitem(last=False)
        bridge.mark_read("B")
        bridge.forget_unread("C")
        bridge.mark_read("A")  # let go: past the kept number
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert marked == ["event-B"] and not bridge._unread
