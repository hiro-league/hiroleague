"""A link's card and its message (Hiro Harness, "The web"): saved with the message as a piece of its content, told to the
phone, part of the message on WhatsApp, which waits for it a few seconds and never holds back another.

The page behind the link is a stand-in, and so are the channels: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.timestamps import utc_now
from PIL import Image

from hirocli.domain import link_cards, reply_delivery
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import clear_channel_messages, delete_channel, person_conversation
from hirocli.domain.data_store import chat_user_id, data_dir
from hirocli.domain.message_store import list_message_history, persist_inbound
from hirocli.domain.people import add_person
from hirocli.runtime import link_cards as runtime_cards
from hirocli.runtime import speak as speak_module
from hirocli.runtime.speak import APP_MESSAGE, REMINDER, REPLY, Saying, speak
from hirocli.runtime.tests.send_lines import Channels, with_send_lines
from hirocli.services.web import card as card_module
from hirocli.services.web.card import Card, Picture

pytestmark = pytest.mark.asyncio

LINK = "https://films.example/arrival"
WORDS = f"Here is the film: {LINK}"


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60, 30), (10, 90, 200)).save(out, format="JPEG")
    return out.getvalue()


JPEG = _jpeg()
CARD = Card(LINK, "Arrival", "A film.", Picture(JPEG, 60, 30))


class _Site:
    """The page behind the link: its card comes once ``answers`` is set."""

    def __init__(self) -> None:
        self.answers = asyncio.Event()
        self.answers.set()
        self.card: Card | Exception | None = CARD
        self.asked = 0

    async def make(self, _link: Any, _chat: Any) -> Card | None:
        self.asked += 1
        await self.answers.wait()
        if isinstance(self.card, Exception):
            raise self.card
        return self.card


class _Told(Channels):
    """The channels, and the events the devices are told."""

    def __init__(self, **how: Any) -> None:
        super().__init__(**how)
        self.told: list[dict[str, Any]] = []
        self.order: list[str] = []
        self.took = asyncio.Event()

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        self.order.append(frame["content"][0]["body"])
        self.took.set()
        return await super().hand_over(channel_name, frame)

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None:
        self.told.append(message)
        self.order.append(message["event"]["type"])


@pytest_asyncio.fixture
async def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={}))
    person = add_person(tmp_path, name="Maro", role_ids=["owner"], whatsapp="+201112223334")
    conversation = int(person_conversation(tmp_path, chat_user_id(tmp_path, person.person_id, owner=True)).id)
    site, channels = _Site(), _Told()
    monkeypatch.setattr(card_module, "make", site.make)
    ctx = with_send_lines(SimpleNamespace(workspace_path=tmp_path), channels)
    monkeypatch.setattr(ctx.send_lines._face, "start", lambda: None)  # it would fetch a browser to draw the face with
    running = asyncio.create_task(ctx.send_lines.run())
    yield SimpleNamespace(path=tmp_path, person=person.person_id, conversation=conversation, site=site,
                          channels=channels, ctx=ctx, lines=ctx.send_lines)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


async def _asks(house: SimpleNamespace, msg_id: str, channel: str) -> UnifiedMessage:
    """The person's message, which names the page: Hiro may give it back."""
    message = UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel=channel, direction="inbound", sender_id="phone-1",
                               metadata={"chat_channel_id": str(house.conversation), "wa_chat_jid": "2011@s.whatsapp.net"}),
        content=[ContentItem(content_type="text", body=f"what is {LINK}?")])
    await persist_inbound(house.path, message)
    return message


async def _replies(house: SimpleNamespace, words: str, *, to: UnifiedMessage, sending_id: str = "r-1") -> Any:
    return await speak(house.ctx, Saying(kind=REPLY.name, words=words, answers=to, sending_id=sending_id,
                                         conversation_id=house.conversation), house.lines.enqueue)


async def _settled(house: SimpleNamespace) -> None:
    async with asyncio.timeout(5):
        await house.lines.join()
        await house.lines.cards.settled()
        await house.lines.join()


async def _kept(house: SimpleNamespace, sending_id: str = "r-1") -> dict[str, Any]:
    return next(m for m in await list_message_history(house.path, house.conversation) if m["id"] == sending_id)


def _place(house: SimpleNamespace, sending_id: str = "r-1") -> str:
    return reply_delivery.places_of(house.path, sending_id)["whatsapp"].state


# -- the device app and the history --------------------------------------------------------------------------------

async def test_the_phone_has_the_words_at_once_and_is_told_the_card_that_history_keeps(house: SimpleNamespace) -> None:
    house.site.answers.clear()
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await house.lines.join()
    assert house.channels.order == [WORDS] and len(house.channels.handed[0]["content"]) == 1
    waiting = await _kept(house)
    assert waiting["metadata"][link_cards.UNTIL_KEY] > utc_now().isoformat() and len(waiting["content"]) == 1

    house.site.answers.set()
    await _settled(house)
    kept = await _kept(house)
    [words, piece] = kept["content"]
    assert words["body"] == WORDS and link_cards.UNTIL_KEY not in kept["metadata"]
    assert piece["content_type"] == "link_card"
    assert {k: piece["metadata"][k] for k in ("url", "title", "line", "width", "height", "media_type", "size")} == {
        "url": LINK, "title": "Arrival", "line": "A film.", "width": 60, "height": 30, "media_type": "image/jpeg",
        "size": len(JPEG)}
    [told] = house.channels.told
    assert (told["event"]["type"], told["event"]["ref_id"], told["event"]["data"]) == (
        "message.content_added", "r-1", piece)
    assert told["routing"]["recipient_id"] == "phone-1"
    assert told["routing"]["metadata"]["chat_channel_id"] == f"server-{house.conversation}"
    assert house.site.asked == 1


async def test_a_phone_that_was_away_gets_the_card_with_its_message(house: SimpleNamespace) -> None:
    house.channels.connected = False
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await _settled(house)
    assert house.channels.handed == []
    house.channels.connected = True
    reply_delivery.due_now(house.path, "devices", utc_now())
    await house.lines.resend_waiting("devices")
    [frame] = house.channels.handed
    [words, piece] = frame["content"]
    assert words["body"] == WORDS and piece == (await _kept(house))["content"][1]


@pytest.mark.parametrize("comes", [None, RuntimeError("a page this code can't take")])
async def test_a_card_that_isnt_made_leaves_the_message_as_it_is(house: SimpleNamespace, comes: Any,
                                                                 caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    house.site.card = comes
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await _settled(house)
    kept = await _kept(house)
    assert len(kept["content"]) == 1 and link_cards.UNTIL_KEY not in kept["metadata"] and house.channels.told == []
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == (1 if isinstance(comes, Exception) else 0)


async def test_a_card_with_no_picture_names_no_file(house: SimpleNamespace) -> None:
    house.site.card = Card(LINK, "Arrival")
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await _settled(house)
    [_, piece] = (await _kept(house))["content"]
    assert piece["metadata"] == {"url": LINK, "title": "Arrival", "line": ""}


async def test_no_card_for_a_link_only_hiro_wrote_nor_for_an_apps_message(house: SimpleNamespace) -> None:
    asked = await _asks(house, "m-1", "devices")
    await _replies(house, "Read https://made.example/up", to=asked)
    await speak(house.ctx, Saying(kind=APP_MESSAGE.name, for_person=house.person, by="HomeHiro", words=WORDS))
    await _settled(house)
    assert house.site.asked == 0 and link_cards.UNTIL_KEY not in (await _kept(house))["metadata"]
    assert [c["text"] for c in house.channels.calls] == [WORDS]


# -- WhatsApp ------------------------------------------------------------------------------------------------------

async def test_a_whatsapp_reply_goes_once_with_its_card(house: SimpleNamespace) -> None:
    await _replies(house, WORDS, to=await _asks(house, "m-1", "whatsapp"))
    await _settled(house)
    [frame] = house.channels.handed
    [words, piece] = frame["content"]
    assert words["body"] == WORDS and piece["content_type"] == "link_card"
    assert (piece["metadata"]["url"], piece["metadata"]["title"]) == (LINK, "Arrival")
    assert base64.b64decode(piece["metadata"]["picture_b64"]) == JPEG
    assert _place(house) == reply_delivery.SENT
    assert [e["event"]["type"] for e in house.channels.told] == ["message.content_added"]  # the phone shows it too


async def test_a_reminder_goes_on_whatsapp_with_its_card_and_to_the_phone_at_once(house: SimpleNamespace) -> None:
    house.site.answers.clear()
    await _asks(house, "m-1", "devices")
    spoken = await speak(house.ctx, Saying(kind=REMINDER.name, for_person=house.person, words=WORDS, sending_id="r-1"))
    assert spoken.waits_for_card and spoken.sent and spoken.sent_to == ["app"] and house.channels.calls == []
    house.site.answers.set()
    await _settled(house)
    [call] = house.channels.calls
    assert call["text"] == WORDS and call["card"]["title"] == "Arrival"
    assert base64.b64decode(call["card"]["picture_b64"]) == JPEG
    assert sorted((await _kept(house))["metadata"]["sent_to"]) == ["app", "whatsapp"]


async def test_a_whatsapp_message_whose_card_is_late_goes_without_it(
        house: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(runtime_cards, "WAIT_S", 0.05)
    house.site.answers.clear()
    await _replies(house, WORDS, to=await _asks(house, "m-1", "whatsapp"))
    await asyncio.wait_for(house.channels.took.wait(), 5)
    await house.lines.join()
    [frame] = house.channels.handed
    assert [c["content_type"] for c in frame["content"]] == ["text"]
    assert any("not ready within" in r.getMessage() for r in caplog.records)
    house.site.answers.set()
    await _settled(house)
    assert len(house.channels.handed) == 1  # WhatsApp can't add to a sent message; the chat elsewhere has the card
    assert len((await _kept(house))["content"]) == 2


async def test_a_late_card_never_holds_back_another_message(house: SimpleNamespace) -> None:
    house.site.answers.clear()
    first, second = await _asks(house, "m-1", "whatsapp"), await _asks(house, "m-2", "whatsapp")
    await _replies(house, WORDS, to=first)
    await _replies(house, "And it is on tonight.", to=second, sending_id="r-2")
    await asyncio.wait_for(house.lines.join(), 2)  # the card never came yet
    assert house.channels.order == [WORDS, "And it is on tonight."]
    house.site.answers.set()
    await _settled(house)
    assert [len(f["content"]) for f in house.channels.handed] == [1, 1]


async def test_the_replys_own_voice_comes_after_it(house: SimpleNamespace) -> None:
    from hiro_channel_sdk.models import EventPayload

    house.site.answers.clear()
    await _replies(house, WORDS, to=await _asks(house, "m-1", "whatsapp"))
    await house.lines.enqueue(UnifiedMessage(
        message_type="event", event=EventPayload(type="message.voiced", ref_id="r-1", data={}),
        routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server", metadata={})))
    await asyncio.wait_for(house.lines.join(), 2)
    assert house.channels.order == [WORDS, "message.voiced"]
    house.site.answers.set()
    await _settled(house)


async def test_a_message_let_go_behind_another_in_the_line_still_goes_first(house: SimpleNamespace) -> None:
    """The one that follows was in the send line already when the card came."""
    asked = await _asks(house, "m-1", "whatsapp")
    house.site.answers.clear()
    await _replies(house, WORDS, to=asked)
    await house.lines.join()
    [held] = house.lines.cards._held.values()
    await reply_and_queue(house, asked)
    await house.lines.cards._let_go(held, on_its_line=True)
    house.site.answers.set()
    await _settled(house)
    assert [f["content"][0]["body"] for f in house.channels.handed] == [WORDS, "Second"]
    assert _place(house) == _place(house, "r-2") == reply_delivery.SENT


async def reply_and_queue(house: SimpleNamespace, asked: UnifiedMessage) -> None:
    """A second reply, queued with no turn of the loop between, so its send line hasn't taken it."""
    from hirocli.runtime.graph_event_subscriber import _build_reply_envelope

    await speak_module._keep(house.path, house.conversation, "Second",
                             Saying(kind=REPLY.name, sending_id="r-2"), REPLY,
                             {"in_reply_to": "m-1", **reply_delivery.waiting("whatsapp",
                                                                              until=utc_now() + timedelta(minutes=5))},
                             None, {})
    house.lines._put(house.lines._line("whatsapp"), _build_reply_envelope(asked, "Second", "r-2", None))


async def test_a_core_that_stopped_while_it_waited_sends_it_without_its_card(house: SimpleNamespace) -> None:
    house.site.answers.clear()
    await _replies(house, WORDS, to=await _asks(house, "m-1", "whatsapp"))
    await house.lines.join()
    await house.lines.cards.stop()
    [row] = reply_delivery.places_of(house.path, "r-1").values()
    assert row.state == reply_delivery.WAITING and row.earliest is not None
    assert row.earliest - utc_now() < timedelta(seconds=runtime_cards.PLACE_WAITS_S)
    # The next start's outbox, once its earliest time came
    again = with_send_lines(SimpleNamespace(workspace_path=house.path), house.channels)
    reply_delivery.go_now(house.path, row.id, "whatsapp")
    await again.send_lines.resend_waiting("whatsapp")
    assert [len(f["content"]) for f in house.channels.handed] == [1] and _place(house) == reply_delivery.SENT


async def test_a_card_that_cant_be_read_never_stops_its_message(house: SimpleNamespace,
                                                                caplog: pytest.LogCaptureFixture,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: Any) -> None:
        raise OSError("the disk is away")

    monkeypatch.setattr(link_cards, "with_picture", broken)
    await _replies(house, WORDS, to=await _asks(house, "m-1", "whatsapp"))
    await _settled(house)
    assert [len(f["content"]) for f in house.channels.handed] == [1] and _place(house) == reply_delivery.SENT
    assert [r.levelno for r in caplog.records if "couldn't be read" in r.getMessage()] == [logging.ERROR]


# -- the family's data ---------------------------------------------------------------------------------------------

def _pictures(path: Path) -> list[Path]:
    return [f for f in data_dir(path).rglob("*.jpg") if f.read_bytes() == JPEG]


@pytest.mark.parametrize("ends", [clear_channel_messages, delete_channel])
async def test_a_card_goes_when_its_message_goes(house: SimpleNamespace, ends: Any) -> None:
    child = add_person(house.path, name="Joe", role_id="kid")  # the first conversation can't be deleted
    house.conversation = int(person_conversation(
        house.path, chat_user_id(house.path, child.person_id, owner=False)).id)
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await _settled(house)
    assert len(_pictures(house.path)) == 1
    ends(house.path, house.conversation)
    assert _pictures(house.path) == []


async def test_a_message_deleted_while_its_card_is_made_leaves_nothing_behind(house: SimpleNamespace) -> None:
    house.site.answers.clear()
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await house.lines.join()
    clear_channel_messages(house.path, house.conversation)
    house.site.answers.set()
    await _settled(house)
    assert _pictures(house.path) == [] and house.channels.told == []


async def test_the_frame_told_to_the_phone_is_json(house: SimpleNamespace) -> None:
    await _replies(house, WORDS, to=await _asks(house, "m-1", "devices"))
    await _settled(house)
    assert "picture_b64" not in json.dumps(house.channels.told)  # the phone fetches the core's copy
