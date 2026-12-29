"""WhatsAppBridge on neonize 0.5.x: client lifecycle, LID senders, sends for an extension.

neonize 0.5.x's idle() only returns after Stop() (not Disconnect()), WhatsApp's QR
window expires silently, and a Disconnect() after Stop() panics in Go. These tests
drive the bridge with a fake client so they need neither neonize nor WhatsApp: the
shared dev venv can't import neonize 0.5.x anyway (it needs protobuf 7).
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from typing import Any

import pytest

class FakeClient:
    """Records the calls the bridge makes, like neonize's NewAClient would see them."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def disconnect(self) -> None:
        if "stop" in self.calls:
            raise AssertionError("Disconnect after Stop panics in neonize's Go code")
        self.calls.append("disconnect")

    async def stop(self) -> None:
        self.calls.append("stop")

    async def logout(self) -> None:
        self.calls.append("logout")


@pytest.fixture
def wa_client(monkeypatch: pytest.MonkeyPatch, stub_neonize: None):
    monkeypatch.delitem(sys.modules, "hiro_channel_whatsapp.wa_client", raising=False)
    module = importlib.import_module("hiro_channel_whatsapp.wa_client")
    yield module
    sys.modules.pop("hiro_channel_whatsapp.wa_client", None)


async def _noop(*_args: Any) -> None:
    return None


def _bridge(wa_client, tmp_path, client: FakeClient):
    bridge = wa_client.WhatsAppBridge(
        str(tmp_path / "session.db"), on_qr=_noop, on_status=_noop, on_message=_noop
    )
    bridge._client = client
    return bridge


def test_unscanned_qr_window_stops_the_client(wa_client, tmp_path, monkeypatch):
    # Shrink the window so the watchdog fires within the test.
    monkeypatch.setattr(wa_client, "_QR_FIRST_CODE_S", 0.01)
    monkeypatch.setattr(wa_client, "_QR_NEXT_CODE_S", 0.01)
    monkeypatch.setattr(wa_client, "_QR_GRACE_S", 0.01)
    client = FakeClient()

    async def scenario() -> None:
        bridge = _bridge(wa_client, tmp_path, client)
        await bridge._on_qr_event(client, b"2@code")
        await asyncio.sleep(0.1)

    asyncio.run(scenario())
    assert client.calls == ["disconnect", "stop"]


def test_pairing_cancels_the_qr_watchdog(wa_client, tmp_path, monkeypatch):
    monkeypatch.setattr(wa_client, "_QR_FIRST_CODE_S", 0.05)
    monkeypatch.setattr(wa_client, "_QR_GRACE_S", 0.0)
    client = FakeClient()

    async def scenario() -> None:
        bridge = _bridge(wa_client, tmp_path, client)
        await bridge._on_qr_event(client, b"2@code")
        await bridge._on_connected(client, None)
        await asyncio.sleep(0.15)

    asyncio.run(scenario())
    assert client.calls == []


def test_an_outdated_client_says_to_update_not_to_link_again(wa_client, tmp_path):
    # Live, Dec 22, 2026: only the code reached the page, which then told the person to pair again.
    said: list[tuple[str, dict[str, Any]]] = []

    async def on_status(state: str, detail: dict[str, Any]) -> None:
        said.append((state, detail))

    async def scenario() -> None:
        client = FakeClient()
        bridge = _bridge(wa_client, tmp_path, client)
        bridge._on_status = on_status
        await bridge._on_client_outdated(client, None)

    asyncio.run(scenario())
    [(state, detail)] = said
    assert state == "error" and detail["code"] == "client_outdated"
    assert "Update Hiro" in detail["message"] and "won't help" in detail["message"]
    assert "reason" not in detail  # the apps show a reason before the words: the bare code would hide them


def test_client_is_stopped_only_once(wa_client, tmp_path):
    # Reconnect, then the plugin shutting down: the second must not Disconnect a
    # client neonize already deleted (that panics in Go).
    client = FakeClient()

    async def scenario() -> None:
        bridge = _bridge(wa_client, tmp_path, client)
        await bridge.reconnect()
        await bridge.stop()
        await bridge.logout()

    asyncio.run(scenario())
    assert client.calls == ["disconnect", "stop"]


class HangingClient(FakeClient):
    """idle() never returns, like neonize 0.5.x stopped mid-QR-window."""

    async def connect(self) -> None:
        self.calls.append("connect")

    async def idle(self) -> None:
        await asyncio.Event().wait()


def test_run_moves_on_when_a_stopped_client_hangs(wa_client, tmp_path, monkeypatch):
    monkeypatch.setattr(wa_client, "_STOPPED_IDLE_GRACE_S", 0.01)
    clients: list[HangingClient] = []

    async def scenario() -> None:
        bridge = wa_client.WhatsAppBridge(
            str(tmp_path / "session.db"), on_qr=_noop, on_status=_noop, on_message=_noop
        )

        def build() -> HangingClient:
            client = HangingClient()
            clients.append(client)
            bridge._client = client
            bridge._client_ended = False
            bridge._client_ended_event = asyncio.Event()
            return client

        monkeypatch.setattr(bridge, "_build_client", build)
        monkeypatch.setattr(bridge, "_enable_receipts", _noop)
        runner = asyncio.ensure_future(bridge.run())
        await asyncio.sleep(0.05)
        await bridge._end_client(clients[0])  # e.g. the QR watchdog fired
        await asyncio.sleep(1.5)  # grace + run()'s 1 s reconnect backoff
        await bridge.stop()
        await asyncio.wait_for(runner, 1)  # stop() ends run() even with a hung client

    asyncio.run(scenario())
    assert len(clients) >= 2, "run() stayed on the hung client"
    assert clients[0].calls == ["connect", "disconnect", "stop"]


class LidClient(FakeClient):
    async def get_pn_from_lid(self, jid: Any) -> Any:
        return types.SimpleNamespace(User="201223504849", Server="s.whatsapp.net")


def _lid_event() -> Any:
    lid = types.SimpleNamespace(User="59515412152504", Server="lid")
    source = types.SimpleNamespace(Sender=lid, Chat=lid)
    return types.SimpleNamespace(Info=types.SimpleNamespace(MessageSource=source))


def test_lid_sender_gets_its_phone_number_for_the_allow_list(wa_client, tmp_path, monkeypatch):
    # neonize 0.5.x: a direct message from a LID contact carries no SenderAlt, so
    # _extract_inbound leaves sender_pn empty and the reply target is the @lid.
    monkeypatch.setattr(wa_client, "Jid2String", lambda j: f"{j.User}@{j.Server}")
    monkeypatch.setattr(wa_client, "build_jid", lambda u, s: types.SimpleNamespace(User=u, Server=s))
    monkeypatch.setattr(wa_client, "JIDToNonAD", lambda j: j)
    inbound = {"reply_jid": "59515412152504@lid", "sender_pn": ""}

    async def scenario() -> None:
        bridge = _bridge(wa_client, tmp_path, LidClient())
        await bridge._resolve_lid_sender(inbound, _lid_event())

    asyncio.run(scenario())
    assert inbound["sender_pn"] == "201223504849"
    assert inbound["reply_jid"] == "201223504849@s.whatsapp.net"


def test_a_messages_send_time_is_read_from_neonizes_milliseconds(wa_client):
    from datetime import datetime, timezone

    # The value neonize gave for a message sent at 7:45 AM on Dec 7, 2026, read as seconds: year 58902, and the message
    # never reached the core
    sent = wa_client._sent_at_s(1796622314000)
    assert datetime.fromtimestamp(sent, timezone.utc) == datetime(2026, 12, 7, 5, 45, 14, tzinfo=timezone.utc)
    assert wa_client._sent_at_s(0) == 0 and wa_client._sent_at_s(None) == 0  # no time: the plugin keeps its own


def test_logout_unlinks_then_stops(wa_client, tmp_path):
    client = FakeClient()

    async def scenario() -> None:
        bridge = _bridge(wa_client, tmp_path, client)
        await bridge.logout()

    asyncio.run(scenario())
    assert client.calls == ["logout", "disconnect", "stop"]


# -- sends for an extension (Phase 4: HomeHiro's messages through the core) ------


class SendingClient(FakeClient):
    async def send_message(self, jid: Any, message: Any) -> None:
        self.calls.append(f"text:{jid.User}:{message}")

    async def send_image(self, jid: Any, image: bytes, caption: Any = None) -> None:
        self.calls.append(f"image:{jid.User}:{len(image)}:{caption}")

    async def is_on_whatsapp(self, *numbers: str) -> list[Any]:
        return [
            types.SimpleNamespace(Query=n, IsIn=n.endswith("9"), JID=types.SimpleNamespace(User=n, Server="s.whatsapp.net"))
            for n in numbers
        ]


@pytest.fixture
def plain_jids(wa_client, monkeypatch):
    monkeypatch.setattr(wa_client, "build_jid", lambda u, s: types.SimpleNamespace(User=u, Server=s))
    return wa_client


def test_extension_send_refused_while_not_connected(plain_jids, tmp_path):
    bridge = _bridge(plain_jids, tmp_path, SendingClient())  # never reported "connected"
    with pytest.raises(plain_jids.WhatsAppNotConnected):
        asyncio.run(bridge.send_for_extension("201001234569", text="hi"))


def test_extension_send_text_and_picture_once_connected(plain_jids, tmp_path):
    client = SendingClient()

    async def scenario() -> None:
        bridge = _bridge(plain_jids, tmp_path, client)
        await bridge._safe_status("connected", {})
        await bridge.send_for_extension("201001234569", text="Joe is home")
        await bridge.send_for_extension("201001234569@s.whatsapp.net", text="at the door", image=b"jpeg")
        await bridge._safe_status("disconnected", {})
        with pytest.raises(plain_jids.WhatsAppNotConnected):
            await bridge.send_for_extension("201001234569", text="again")

    asyncio.run(scenario())
    assert client.calls == ["text:201001234569:Joe is home", "image:201001234569:4:at the door"]


class _Proto:
    """Stands in for a protobuf message: keeps the fields it is given."""

    class PreviewType:
        NONE = 0

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)

    def MergeFrom(self, other: _Proto) -> None:
        self.__dict__.update(other.__dict__)


class CardClient(SendingClient):
    """Takes what is sent whole, and the upload of a card's picture, which may fail."""

    def __init__(self, upload_fails: bool = False) -> None:
        super().__init__()
        self.sent: list[Any] = []
        self.uploads: list[bytes] = []
        self.upload_fails = upload_fails

    async def send_message(self, jid: Any, message: Any) -> None:
        self.sent.append(message)

    async def upload(self, data: bytes, _kind: Any) -> Any:
        if self.upload_fails:
            raise RuntimeError("upload refused")
        self.uploads.append(data)
        return types.SimpleNamespace(DirectPath="/v/1", FileSHA256=b"s", FileEncSHA256=b"e", MediaKey=b"k")


def _sent_with_card(module, tmp_path, monkeypatch, client: CardClient, picture: bytes) -> list[dict[str, Any]]:
    """What WhatsApp is handed for a copy to a number and for a reply, both with a card: each one's fields."""
    monkeypatch.setattr(module, "ExtendedTextMessage", _Proto)
    monkeypatch.setattr(module, "Message", _Proto)
    monkeypatch.setattr(module, "_TYPING_DELAY_S", (0, 0))
    card = module.LinkCard("https://films.example/a", "Arrival", "A film.", picture, 600, 315)

    async def scenario() -> None:
        bridge = _bridge(module, tmp_path, client)
        monkeypatch.setattr(bridge, "_type_before_send", _noop)
        monkeypatch.setattr(bridge, "_clear_typing", _noop)
        await bridge._safe_status("connected", {})
        await bridge.send_for_extension("201001234569", text="See https://films.example/a", card=card)
        await bridge.deliver_text("201001234569@s.whatsapp.net", "See https://films.example/a", card)

    asyncio.run(scenario())
    return [vars(message.extendedTextMessage) for message in client.sent]


def test_a_links_card_goes_as_part_of_the_message(plain_jids, tmp_path, monkeypatch):
    client = CardClient()
    sent = _sent_with_card(plain_jids, tmp_path, monkeypatch, client, b"jpeg")
    assert len(sent) == 2 and client.uploads == [b"jpeg", b"jpeg"]
    for one in sent:
        assert (one["text"], one["matchedText"]) == ("See https://films.example/a", "https://films.example/a")
        assert (one["title"], one["description"], one["JPEGThumbnail"]) == ("Arrival", "A film.", b"jpeg")
        assert (one["thumbnailDirectPath"], one["thumbnailWidth"], one["thumbnailHeight"]) == ("/v/1", 600, 315)


def test_a_card_whose_picture_isnt_uploaded_goes_with_the_small_one(plain_jids, tmp_path, monkeypatch, capsys):
    sent = _sent_with_card(plain_jids, tmp_path, monkeypatch, CardClient(upload_fails=True), b"jpeg")
    assert [("thumbnailDirectPath" in one, one["JPEGThumbnail"]) for one in sent] == [(False, b"jpeg")] * 2
    said = [line for line in capsys.readouterr().out.splitlines() if "wasn't uploaded" in line]
    assert len(said) == 2 and all("[warning" in line for line in said)


def test_a_card_with_no_picture_uploads_nothing(plain_jids, tmp_path, monkeypatch):
    client = CardClient()
    sent = _sent_with_card(plain_jids, tmp_path, monkeypatch, client, b"")
    assert client.uploads == [] and all("JPEGThumbnail" not in one for one in sent)


def test_plugin_call_send_hands_the_card_on_and_sends_without_one_it_cant_read(plugin_module):
    plugin = plugin_module.WhatsAppChannel()
    bridge = plugin._bridge = FakeBridge()
    card = {"url": "https://a.example/", "title": "A", "line": "", "picture_b64": "T2dnUw==", "width": 6, "height": 3}
    for one in (card, {**card, "picture_b64": "%"}, {"line": "no title"}):
        asyncio.run(plugin.on_call("send", {"to": "201001234569", "text": "hi", "card": one}))
    assert [sent["card"] for sent in bridge.sent] == [
        plugin_module.LinkCard("https://a.example/", "A", "", b"OggS", 6, 3), None, None]


def test_number_check_answers_each_number(plain_jids, tmp_path):
    async def scenario() -> list[dict[str, Any]]:
        bridge = _bridge(plain_jids, tmp_path, SendingClient())
        await bridge._safe_status("connected", {})
        return await bridge.check_numbers(["201001234569", "201001234560"])

    answers = asyncio.run(scenario())
    assert answers == [
        {"query": "201001234569", "on_whatsapp": True, "jid": "201001234569@s.whatsapp.net"},
        {"query": "201001234560", "on_whatsapp": False, "jid": "201001234560@s.whatsapp.net"},
    ]


@pytest.fixture
def plugin_module(wa_client):
    sys.modules.pop("hiro_channel_whatsapp.plugin", None)
    module = importlib.import_module("hiro_channel_whatsapp.plugin")
    yield module
    sys.modules.pop("hiro_channel_whatsapp.plugin", None)


class FakeBridge:
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.error = error

    async def send_for_extension(self, to: str, **kwargs: Any) -> str:
        if self.error is not None:
            raise self.error
        self.sent.append({"to": to, **kwargs})
        return "SENT-ID"


def test_plugin_call_send_decodes_and_answers(plugin_module):
    plugin = plugin_module.WhatsAppChannel()
    bridge = FakeBridge()
    plugin._bridge = bridge
    result = asyncio.run(
        plugin.on_call("send", {"to": "201001234569", "voice_b64": "T2dnUw==", "voice_seconds": 2.4, "waveform_b64": "YWI="})
    )
    assert result == {"sent": True}
    assert bridge.sent == [
        {"to": "201001234569", "text": "", "image": None, "voice": b"OggS", "voice_seconds": 2.4, "waveform": b"ab",
         "card": None}
    ]


def test_plugin_call_send_says_why_not(plugin_module, wa_client):
    from hiro_channel_sdk.base import ChannelCallNotSupported, ChannelCallRefused

    plugin = plugin_module.WhatsAppChannel()
    with pytest.raises(ChannelCallRefused) as not_started:
        asyncio.run(plugin.on_call("send", {"to": "201001234569", "text": "hi"}))
    assert not_started.value.reason == "whatsapp_not_connected"

    plugin._bridge = FakeBridge(error=plugin_module.WhatsAppNotConnected("WhatsApp isn't connected"))
    with pytest.raises(ChannelCallRefused) as offline:
        asyncio.run(plugin.on_call("send", {"to": "201001234569", "text": "hi"}))
    assert offline.value.reason == "whatsapp_not_connected"

    plugin._bridge = FakeBridge(error=RuntimeError("usync timeout"))
    with pytest.raises(ChannelCallRefused) as failed:
        asyncio.run(plugin.on_call("send", {"to": "201001234569", "text": "hi"}))
    assert failed.value.reason == "whatsapp_failed"

    with pytest.raises(ChannelCallRefused) as bad:
        asyncio.run(plugin.on_call("send", {"to": "201001234569", "image_b64": "not base64!"}))
    assert bad.value.reason == "invalid_params"

    with pytest.raises(ChannelCallNotSupported):
        asyncio.run(plugin.on_call("dance", {}))


def test_the_library_log_level_reaches_neonize_and_whatsmeow(wa_client) -> None:
    import logging

    from hiro_channel_whatsapp.config import WhatsAppChannelConfig

    set_library_log_level = wa_client.set_library_log_level
    names = ("neonize.utils.log", "whatsmeow", "Whatsmeow.Database")
    try:
        set_library_log_level("DEBUG")
        assert [logging.getLogger(n).level for n in names] == [logging.DEBUG] * 3
        assert logging.getLogger("whatsmeow.Client").getEffectiveLevel() == logging.DEBUG
        set_library_log_level("")
        assert [logging.getLogger(n).level for n in names] == [logging.WARNING] * 3
        with pytest.raises(ValueError):
            set_library_log_level("LOUD")
    finally:
        set_library_log_level("")
    # The admin draws the setting from the schema, with its three choices
    prop = WhatsAppChannelConfig.model_json_schema()["properties"]["whatsmeow_log_level"]
    assert prop["enum"] == ["", "INFO", "DEBUG"] and prop["default"] == ""


def test_the_default_character_names_its_feature_and_keeps_its_place() -> None:
    from hiro_channel_whatsapp.config import WhatsAppChannelConfig

    # The admin's form leaves it out while the core's ledger hides characters; a value saved before stays valid
    assert WhatsAppChannelConfig.model_json_schema()["properties"]["default_character_id"]["feature"] == "characters"
    assert WhatsAppChannelConfig(default_character_id="hiro").default_character_id == "hiro"
