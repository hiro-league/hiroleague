"""Replying to one message and an emoji on one, on WhatsApp both ways: what a person's quote and emoji become in the
core's frame, a real quote on what Hiro sends, his emoji as a reaction, and the ids WhatsApp gave his messages told to
the core. neonize is faked (conftest.py), its messages by plain objects with the same fields; every text is made up."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from typing import Any

import pytest
from hiro_channel_sdk.base import ChannelCallRefused
from hiro_channel_sdk.models import ContentItem, EventPayload, MessageRouting, UnifiedMessage

_MODULES = ("hiro_channel_whatsapp.wa_client", "hiro_channel_whatsapp.plugin")
NUMBER, HEART = "201000000002", "❤️"
JID = f"{NUMBER}@s.whatsapp.net"


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch, stub_neonize: None):
    for name in _MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    wa = importlib.import_module("hiro_channel_whatsapp.wa_client")
    monkeypatch.setattr(wa, "build_jid", lambda user, server: types.SimpleNamespace(User=user, Server=server))
    monkeypatch.setattr(wa, "JIDToNonAD", lambda jid: types.SimpleNamespace(User=jid.User, Server=jid.Server))
    monkeypatch.setattr(wa, "Jid2String", lambda jid: f"{jid.User}@{jid.Server}")
    for name in ("Message", "ExtendedTextMessage", "ContextInfo"):
        monkeypatch.setattr(wa, name, _Proto)
    monkeypatch.setattr(wa, "_TYPING_DELAY_S", (0, 0))
    yield wa, importlib.import_module("hiro_channel_whatsapp.plugin")
    for name in _MODULES:
        sys.modules.pop(name, None)


class _Proto:
    """A protobuf message as WhatsApp's are read: a field nobody set reads as empty."""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        if name in ("text", "conversation", "caption", "stanzaID", "participant", "ID"):
            return ""
        self.__dict__[name] = _Proto()
        return self.__dict__[name]

    def HasField(self, name: str) -> bool:
        return name in self.__dict__

    def MergeFrom(self, other: _Proto) -> None:
        self.__dict__.update(other.__dict__)


class _Client:
    """Takes what is sent whole and gives each message an id, as WhatsApp does."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def send_message(self, jid: Any, message: Any) -> Any:
        self.sent.append((jid.User, message))
        return types.SimpleNamespace(ID=f"ID-{len(self.sent)}")

    async def get_me(self) -> Any:
        return types.SimpleNamespace(JID=types.SimpleNamespace(User="201000000001", Server="s.whatsapp.net", Device=7))

    async def build_reaction(self, chat: Any, sender: Any, message_id: str, reaction: str) -> Any:
        return ("reaction", chat.User, sender.User, message_id, reaction)

    async def build_audio_message(self, _ogg: bytes, ptt: bool) -> Any:
        return _Proto(audioMessage=_Proto(PTT=ptt))


async def _noop(*_args: Any) -> None:
    return None


@pytest.fixture
def linked(modules, monkeypatch: pytest.MonkeyPatch, tmp_path):
    """The channel over the real bridge, whose client is a stand-in; what it tells the core is kept."""
    wa, plugin_module = modules
    monkeypatch.setattr(wa, "compute_waveform", _noop)
    bridge = wa.WhatsAppBridge(str(tmp_path / "session.db"), on_qr=_noop, on_status=_noop, on_message=_noop)
    bridge._client, bridge._online = _Client(), True
    for name in ("_type_before_send", "_record_before_send", "_clear_typing"):
        monkeypatch.setattr(bridge, name, _noop)
    plugin = plugin_module.WhatsAppChannel()
    plugin._bridge, plugin.told, plugin.emitted = bridge, [], []

    async def emit_event(event: str, data: dict[str, Any] | None = None) -> None:
        plugin.told.append((event, data))

    async def emit(message: UnifiedMessage) -> None:
        plugin.emitted.append(message)

    plugin.emit_event, plugin.emit = emit_event, emit
    asyncio.run(plugin.on_configure({"allowed_senders": [NUMBER]}))
    return plugin


# -- from the person -------------------------------------------------------------------------------------------------


def _event(message: _Proto) -> Any:
    sender = types.SimpleNamespace(User="99887766", Server="lid")
    return types.SimpleNamespace(Message=message, Info=types.SimpleNamespace(
        ID="IN-1", Timestamp=0, Pushname="Dina", MessageSource=types.SimpleNamespace(
            Chat=sender, Sender=sender, SenderAlt=types.SimpleNamespace(User=NUMBER, Server="s.whatsapp.net"),
            IsGroup=False, IsFromMe=False)))


def _comes_in(modules, plugin: Any, message: _Proto) -> UnifiedMessage:
    asyncio.run(plugin._handle_inbound(modules[0]._extract_inbound(_event(message))))
    return plugin.emitted.pop()


@pytest.mark.parametrize(("participant", "by"), [
    (JID, "person"), ("99887766:12@lid", "person"), ("201999999999@s.whatsapp.net", "hiro"), ("55@lid", "hiro")])
def test_a_persons_quote_names_the_message_and_who_wrote_it(modules, linked, participant: str, by: str) -> None:
    context = _Proto(stanzaID="OLD-1", participant=participant, quotedMessage=_Proto(conversation="It opens at eight"))
    came = _comes_in(modules, linked, _Proto(extendedTextMessage=_Proto(text="Which one?", contextInfo=context)))
    assert came.content[0].body == "Which one?"
    assert came.routing.metadata["reply_to"] == {"id": "wa-OLD-1", "by": by, "words": "It opens at eight"}


def test_a_message_that_quotes_nothing_has_no_quote(modules, linked) -> None:
    for message in (_Proto(conversation="hello"), _Proto(extendedTextMessage=_Proto(text="see https://a.example"))):
        assert "reply_to" not in _comes_in(modules, linked, message).routing.metadata


@pytest.mark.parametrize("emoji", [HEART, ""])  # put on, and taken off
def test_a_persons_emoji_goes_as_an_event_that_names_its_message(modules, linked, emoji: str) -> None:
    came = _comes_in(modules, linked, _Proto(reactionMessage=_Proto(key=_Proto(ID="OLD-1"), text=emoji)))
    assert came.message_type == "event" and came.content == [] and came.event is not None
    assert (came.event.type, came.event.ref_id, came.event.data) == ("message.emoji", "wa-OLD-1", {"emoji": emoji})
    assert came.routing.id == "wa-IN-1" and came.routing.metadata["sender_number"] == NUMBER


def test_an_emoji_from_a_number_that_isnt_allowed_is_dropped(modules, linked) -> None:
    asyncio.run(linked.on_configure({"allowed_senders": []}))
    message = _Proto(reactionMessage=_Proto(key=_Proto(ID="OLD-1"), text=HEART))
    asyncio.run(linked._handle_inbound(modules[0]._extract_inbound(_event(message))))
    assert linked.emitted == []


# -- from Hiro -------------------------------------------------------------------------------------------------------


def _reply(reply_to: dict[str, str] | None = None, *more: ContentItem) -> UnifiedMessage:
    metadata: dict[str, Any] = {"wa_chat_jid": JID, **({"reply_to": reply_to} if reply_to else {})}
    return UnifiedMessage(routing=MessageRouting(id="r-1", channel="whatsapp", direction="outbound", sender_id="server",
                                                 metadata=metadata),
                          content=[ContentItem(content_type="text", body="At eight."), *more])


QUOTED = {"id": "wa-OLD-1", "by": "person", "words": "When does it open?"}


def test_a_reply_that_quotes_shows_the_persons_message_and_tells_the_core_its_id(linked) -> None:
    asyncio.run(linked.deliver(_reply(QUOTED)))
    [(_to, message)] = linked._bridge._client.sent
    shown = message.extendedTextMessage
    assert shown.text == "At eight." and shown.contextInfo.quotedMessage.conversation == "When does it open?"
    assert (shown.contextInfo.stanzaID, shown.contextInfo.participant) == ("OLD-1", JID)
    assert linked.told == [("channel.sent_as", {"message_id": "r-1", "ids": ["wa-ID-1"]})]


def test_a_quote_of_hiros_own_message_names_whatsapps_id_of_it_and_his_account(linked) -> None:
    asyncio.run(linked.deliver(_reply({"id": "reply-1", "by": "hiro", "words": "At nine.", "sent_as": "wa-MINE"})))
    [(_to, message)] = linked._bridge._client.sent
    shown = message.extendedTextMessage.contextInfo
    assert (shown.stanzaID, shown.participant) == ("MINE", "201000000001@s.whatsapp.net")
    assert shown.quotedMessage.conversation == "At nine."


def test_a_quote_whose_writer_cant_be_read_never_holds_back_its_reply(linked, capsys) -> None:
    async def lost() -> None:
        raise ConnectionError("no account")

    linked._bridge._client.get_me = lost
    asyncio.run(linked.deliver(_reply({"id": "reply-1", "by": "hiro", "words": "At nine.", "sent_as": "wa-MINE"})))
    assert linked._bridge._client.sent == [(NUMBER, "At eight.")]
    assert "goes without its quote" in capsys.readouterr().out


@pytest.mark.parametrize("quoted", [None, {**QUOTED, "id": "page-1"}, {**QUOTED, "by": "hiro"}])
def test_a_reply_with_no_message_whatsapp_knows_goes_plain(linked, quoted: dict[str, str] | None) -> None:
    asyncio.run(linked.deliver(_reply(quoted)))
    assert linked._bridge._client.sent == [(NUMBER, "At eight.")]


def test_a_voice_note_carries_the_quote_and_both_messages_ids_are_told(modules, linked, monkeypatch) -> None:
    async def transcode(mp3: bytes) -> bytes:
        return mp3

    monkeypatch.setattr(modules[1], "transcode_to_ogg_opus", transcode)
    voice = ContentItem(content_type="audio", body="bXAz", metadata={"words_beside": "https://a.example"})
    asyncio.run(linked.deliver(_reply(QUOTED, voice)))
    [(_, note), (_, beside)] = linked._bridge._client.sent
    assert note.audioMessage.contextInfo.stanzaID == "OLD-1" and beside == "https://a.example"
    assert linked.told == [("channel.sent_as", {"message_id": "r-1", "ids": [one]}) for one in ("wa-ID-1", "wa-ID-2")]


def test_a_voice_that_follows_its_words_and_a_copy_tell_their_ids_too(modules, linked, monkeypatch) -> None:
    async def transcode(mp3: bytes) -> bytes:
        return mp3

    monkeypatch.setattr(modules[1], "transcode_to_ogg_opus", transcode)
    voiced = _reply()
    voiced.message_type, voiced.content = "event", []
    voiced.event = EventPayload(type="message.voiced", ref_id="r-1", data={"audio": "bXAz"})
    asyncio.run(linked.send(voiced))
    asyncio.run(linked.on_call("send", {"to": NUMBER, "text": "Dentist", "message_id": "reminder:1"}))
    assert [data for _event, data in linked.told] == [
        {"message_id": "r-1", "ids": ["wa-ID-1"]}, {"message_id": "reminder:1", "ids": ["wa-ID-2"]}]


def test_a_core_that_cant_be_told_the_id_never_makes_the_reply_go_again(linked, capsys) -> None:
    async def lost(_event: str, _data: Any = None) -> None:
        raise ConnectionError("the core left")

    linked.emit_event = lost
    asyncio.run(linked.deliver(_reply()))  # taken: raises nothing
    assert len(linked._bridge._client.sent) == 1
    assert sum("wasn't told a message's WhatsApp id" in line for line in capsys.readouterr().out.splitlines()) == 1


def test_hiros_emoji_goes_as_a_reaction_on_the_persons_message(linked) -> None:
    assert asyncio.run(linked.on_call("react", {"to": JID, "message_id": "wa-OLD-1", "emoji": HEART})) == {"sent": True}
    assert linked._bridge._client.sent == [(NUMBER, ("reaction", NUMBER, NUMBER, "OLD-1", HEART))]


@pytest.mark.parametrize(("params", "online", "reason"), [
    ({"to": JID, "message_id": "page-1", "emoji": HEART}, True, "invalid_params"),
    ({"to": "", "message_id": "wa-1", "emoji": HEART}, True, "invalid_params"),
    ({"to": JID, "message_id": "wa-1", "emoji": HEART}, False, "whatsapp_not_connected")])
def test_an_emoji_that_cant_go_is_refused_with_its_reason(linked, params: dict[str, str], online: bool, reason: str) -> None:
    linked._bridge._online = online
    with pytest.raises(ChannelCallRefused) as refused:
        asyncio.run(linked.on_call("react", params))
    assert refused.value.reason == reason and linked._bridge._client.sent == []
