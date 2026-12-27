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
        self.quotes: list[Any] = []

    async def deliver_text(self, jid: str, text: str, card: Any = None, quote: Any = None) -> str:
        if self.fails is not None:
            raise self.fails
        self.sent.append((jid, text))
        self.cards.append(card)
        self.quotes.append(quote)
        return "TEXT-ID"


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


# -- a voice that stands for the reply's words ----------------------------------------------------------------------


class _VoiceBridge(_Bridge):
    def __init__(self, voice_fails: Exception | None = None) -> None:
        super().__init__()
        self.voice_fails = voice_fails
        self.voices: list[bytes] = []

    async def deliver_audio(self, _jid: str, ogg: bytes, quote: Any = None) -> str:
        if self.voice_fails is not None:
            raise self.voice_fails
        self.voices.append(ogg)
        self.quotes.append(quote)
        return "VOICE-ID"


def _spoken(beside: str = "") -> UnifiedMessage:
    reply = _reply()
    reply.content.append(ContentItem(content_type="audio", body="bXAz", metadata={"words_beside": beside}))
    return reply


def _delivers(plugin_module: Any, bridge: Any, reply: UnifiedMessage, monkeypatch: pytest.MonkeyPatch,
              made: Any = b"ogg", audio_out: bool = True) -> None:
    async def transcode(mp3: bytes) -> bytes:
        assert mp3 == b"mp3"
        if isinstance(made, Exception):
            raise made
        return made

    monkeypatch.setattr(plugin_module, "transcode_to_ogg_opus", transcode)
    plugin = _channel(plugin_module, bridge)
    plugin._audio_out = audio_out
    asyncio.run(plugin.deliver(reply))


def test_a_voice_goes_in_its_words_place_and_the_links_go_beside_it(modules, monkeypatch) -> None:
    _wa, plugin_module = modules
    bridge = _VoiceBridge()
    _delivers(plugin_module, bridge, _spoken(), monkeypatch)
    assert (bridge.voices, bridge.sent) == ([b"ogg"], [])
    _delivers(plugin_module, bridge, _spoken("https://a.example/"), monkeypatch)
    assert bridge.voices == [b"ogg", b"ogg"] and [text for _, text in bridge.sent] == ["https://a.example/"]


def test_a_voice_already_heard_isnt_followed_by_all_the_words(modules, monkeypatch) -> None:
    wa, plugin_module = modules
    bridge, reply = _VoiceBridge(), _spoken("https://a.example/")
    bridge.fails = wa.WhatsAppNotConnected("offline")
    plugin = _channel(plugin_module, bridge)

    async def transcode(_mp3: bytes) -> bytes:
        return b"ogg"

    monkeypatch.setattr(plugin_module, "transcode_to_ogg_opus", transcode)
    with pytest.raises(ChannelNotSent):
        asyncio.run(plugin.deliver(reply))
    bridge.fails = None
    again = _reply()  # the core has only the reply's words to hand over again
    again.routing.id = reply.routing.id
    asyncio.run(plugin.deliver(again))
    assert bridge.voices == [b"ogg"] and [text for _, text in bridge.sent] == ["https://a.example/"]
    asyncio.run(plugin.deliver(_reply()))
    assert bridge.sent[-1][1] == "Hello!" and plugin._beside_left == {}


def test_a_voice_that_cant_be_made_or_sent_leaves_the_words(modules, monkeypatch, capsys) -> None:
    _wa, plugin_module = modules
    for bridge, made in ((_VoiceBridge(), plugin_module.TranscodeError("no codec")),
                         (_VoiceBridge(RuntimeError("upload failed")), b"ogg")):
        _delivers(plugin_module, bridge, _spoken("https://a.example/"), monkeypatch, made)
        assert bridge.voices == [] and [text for _, text in bridge.sent] == ["Hello!"]  # all of them
    said = [line for line in capsys.readouterr().out.splitlines() if "voice note not sent" in line]
    assert len(said) == 2 and all("[warning" in line for line in said)


def test_a_voice_while_offline_is_not_sent_now(modules, monkeypatch) -> None:
    wa, plugin_module = modules
    bridge = _VoiceBridge(wa.WhatsAppNotConnected("offline"))
    with pytest.raises(ChannelNotSent):
        _delivers(plugin_module, bridge, _spoken(), monkeypatch)
    assert bridge.sent == []  # the core sends the words once WhatsApp is back


def test_with_voice_notes_off_the_words_go(modules, monkeypatch) -> None:
    _wa, plugin_module = modules
    bridge = _VoiceBridge()
    _delivers(plugin_module, bridge, _spoken(), monkeypatch, audio_out=False)
    assert bridge.voices == [] and [text for _, text in bridge.sent] == ["Hello!"]
