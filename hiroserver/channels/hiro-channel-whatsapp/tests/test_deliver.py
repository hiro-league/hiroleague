"""A reply the core hands over as a call (Ground B, phase 6): WhatsApp's plugin answers taken once WhatsApp took it,
"not sent now" while WhatsApp is offline (its send returned silently, and the reply was counted as sent), and refused
for a chat WhatsApp refuses for good. neonize is faked (conftest.py)."""

from __future__ import annotations

import asyncio
import importlib
import sys
from typing import Any

import pytest
from hiro_channel_sdk.base import ChannelNotSent, ChannelRefused
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

_MODULES = ("hiro_channel_whatsapp.wa_client", "hiro_channel_whatsapp.plugin")


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch, stub_neonize: None):
    for name in _MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module("hiro_channel_whatsapp.wa_client"), importlib.import_module("hiro_channel_whatsapp.plugin")
    for name in _MODULES:
        sys.modules.pop(name, None)


class _Bridge:
    def __init__(self, fails: Exception | None = None) -> None:
        self.fails = fails
        self.sent: list[tuple[str, str]] = []
        self.cards: list[Any] = []

    async def deliver_text(self, jid: str, text: str, card: Any = None) -> None:
        if self.fails is not None:
            raise self.fails
        self.sent.append((jid, text))
        self.cards.append(card)


def _reply(jid: str = "201000000002@s.whatsapp.net") -> UnifiedMessage:
    return UnifiedMessage(routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server",
                                                 metadata={"wa_chat_jid": jid}),
                          content=[ContentItem(content_type="text", body="Hello!")])


def _channel(plugin_module: Any, bridge: Any) -> Any:
    plugin = plugin_module.WhatsAppChannel()
    plugin._bridge = bridge
    return plugin


def test_taken_once_whatsapp_took_it(modules) -> None:
    _wa, plugin_module = modules
    bridge = _Bridge()
    asyncio.run(_channel(plugin_module, bridge).deliver(_reply()))
    assert bridge.sent == [("201000000002@s.whatsapp.net", "Hello!")]


def test_a_replys_card_goes_with_its_words(modules) -> None:
    wa, plugin_module = modules
    bridge, reply = _Bridge(), _reply()
    reply.content.append(ContentItem(content_type="link_card", body="https://a.example/", metadata={
        "url": "https://a.example/", "title": "A", "line": "It says", "picture_b64": "anBlZw==", "width": 6, "height": 3}))
    asyncio.run(_channel(plugin_module, bridge).deliver(reply))
    assert bridge.sent == [("201000000002@s.whatsapp.net", "Hello!")]
    assert bridge.cards == [wa.LinkCard("https://a.example/", "A", "It says", b"jpeg", 6, 3)]


def test_offline_is_not_sent_now(modules) -> None:
    wa, plugin_module = modules
    with pytest.raises(ChannelNotSent):
        asyncio.run(_channel(plugin_module, _Bridge(wa.WhatsAppNotConnected("offline"))).deliver(_reply()))
    with pytest.raises(ChannelNotSent):
        asyncio.run(_channel(plugin_module, None).deliver(_reply()))


def test_a_send_that_failed_for_now_waits_and_one_refused_for_good_is_refused(modules) -> None:
    _wa, plugin_module = modules
    with pytest.raises(ChannelNotSent):
        asyncio.run(_channel(plugin_module, _Bridge(RuntimeError("usync query timed out"))).deliver(_reply()))
    with pytest.raises(ChannelRefused):
        asyncio.run(_channel(plugin_module, _Bridge(RuntimeError("server returned error 403"))).deliver(_reply()))


def test_a_reply_with_no_chat_is_refused(modules) -> None:
    _wa, plugin_module = modules
    with pytest.raises(ChannelRefused):
        asyncio.run(_channel(plugin_module, _Bridge()).deliver(_reply(jid="")))
