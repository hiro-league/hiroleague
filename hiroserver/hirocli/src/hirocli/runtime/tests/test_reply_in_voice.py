"""How a reply goes, text or voice, by its person's setting; and on WhatsApp a reply whose voice stands for its words:
one message, the words in its place when no voice can be made or sent, never lost, never sent twice.

The channels and the voice are stand-ins, every text is made up: nothing is sent or paid for.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.domain import reply_delivery
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id
from hirocli.domain.message_store import list_message_history, persist_inbound
from hirocli.domain.people import add_person, update_person
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.domain.reply_ways import ReplyAs
from hirocli.runtime import speak as speak_module
from hirocli.runtime.agent_graph import GRAPH_REPLY_COMPLETED, GRAPH_RUN_COMPLETED, GRAPH_TTS_COMPLETED
from hirocli.runtime.agent_graph.felt import FeltReplies
from hirocli.runtime.chat_writer import PERSON_ID_METADATA_KEY
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber
from hirocli.runtime.reply_way import reply_goes
from hirocli.runtime.tests.send_lines import Channels, with_send_lines

WORDS = "The bakery opens at eight tomorrow."
LINK_LINE = "Its page: https://bakery.example/hours"
MP3 = base64.b64encode(b"a made-up clip").decode()
PIECES = [{"text": WORDS, "start_ms": 0, "end_ms": 1800}]
ALONE, WITH_WORDS, TEXT = ReplyAs(voice=True, alone=True), ReplyAs(voice=True), ReplyAs(voice=False)


def _message(channel: str, kind: str, person_id: str = "", **metadata: Any) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id="m-1", channel=channel, direction="inbound", sender_id="phone-1",
                               metadata={PERSON_ID_METADATA_KEY: person_id, **metadata}),
        content=[ContentItem(content_type=kind, body="made up")])


# -- the setting decides -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("way", "channel", "to_text", "to_voice"), [
    ("same", "whatsapp", TEXT, ALONE), ("same", "devices", TEXT, WITH_WORDS),
    ("text", "whatsapp", TEXT, TEXT), ("text", "devices", TEXT, TEXT),
    ("voice", "whatsapp", ALONE, ALONE), ("voice", "devices", WITH_WORDS, WITH_WORDS),
    ("both", "whatsapp", WITH_WORDS, WITH_WORDS), ("both", "devices", WITH_WORDS, WITH_WORDS)])
def test_each_way_on_each_channel(tmp_path: Path, way: str, channel: str, to_text: ReplyAs, to_voice: ReplyAs) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult", replies_with=way).person_id
    prefs = WorkspacePreferences()
    goes = [reply_goes(tmp_path, _message(channel, kind, mona), prefs) for kind in ("text", "audio")]
    assert goes == [to_text, to_voice]


@pytest.mark.parametrize("channel", ["whatsapp", "devices"])
def test_random_is_picked_for_each_reply(tmp_path: Path, channel: str) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult", replies_with="random").person_id
    prefs = WorkspacePreferences()
    seen = {reply_goes(tmp_path, _message(channel, "text", mona), prefs) for _ in range(60)}
    assert seen == {TEXT, ALONE if channel == "whatsapp" else WITH_WORDS}


def test_a_person_with_no_choice_is_answered_as_the_house_says_and_a_messages_own_ask_counts_for_nothing(tmp_path: Path) -> None:
    mona = add_person(tmp_path, name="Mona", role_id="adult").person_id
    prefs = WorkspacePreferences()
    asked = _message("devices", "text", mona, request_voice_reply=True)
    assert prefs.voice.replies_with == "same" and reply_goes(tmp_path, asked, prefs) == TEXT
    prefs.voice.replies_with = "both"
    assert reply_goes(tmp_path, asked, prefs) == reply_goes(tmp_path, _message("devices", "text"), prefs) == WITH_WORDS
    update_person(tmp_path, mona, replies_with="text")
    assert reply_goes(tmp_path, asked, prefs) == TEXT


def test_whatsapps_own_switch_off_means_no_voice_there(tmp_path: Path) -> None:
    prefs = WorkspacePreferences()
    prefs.voice.replies_with = "voice"
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={"audio_out": False}))
    assert reply_goes(tmp_path, _message("whatsapp", "audio"), prefs) == TEXT
    assert reply_goes(tmp_path, _message("devices", "audio"), prefs) == WITH_WORDS


# -- a voice that stands for its words -----------------------------------------------------------------------------


@pytest_asyncio.fixture
async def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={}))
    person = add_person(tmp_path, name="Maro", role_ids=["owner"], whatsapp="+201112223334")
    conversation = int(person_conversation(tmp_path, chat_user_id(tmp_path, person.person_id, owner=True)).id)
    channels, events = Channels(), []

    async def told(channel_name: str, message: dict[str, Any]) -> None:
        events.append(message["event"])

    monkeypatch.setattr(channels, "send_to_channel", told)
    ctx = with_send_lines(SimpleNamespace(workspace_path=tmp_path, agent_manager=SimpleNamespace(felt=FeltReplies())), channels)
    monkeypatch.setattr(ctx.send_lines._face, "start", lambda: None)  # it would fetch a browser to draw the face with
    running = asyncio.create_task(ctx.send_lines.run())
    yield SimpleNamespace(path=tmp_path, conversation=conversation, channels=channels, events=events, ctx=ctx,
                          lines=ctx.send_lines, turn=GraphEventSubscriber(ctx, ctx.send_lines.enqueue))
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


async def _replied(house: SimpleNamespace, words: str = WORDS, *, channel: str = "whatsapp", alone: bool = True) -> UnifiedMessage:
    """A person's message, and the turn up to its reply."""
    asked = _message(channel, "text", chat_channel_id=str(house.conversation), wa_chat_jid="2011@s.whatsapp.net")
    house.turn.begin_run(asked, await persist_inbound(house.path, asked))
    await house.turn.dispatch(asked, GRAPH_REPLY_COMPLETED, {
        "inbound_id": "m-1", "chat_channel_id": house.conversation, "reply_id": "r-1", "reply_text": words,
        "request_voice_reply": True, "voice_alone": alone})
    await house.lines.join()
    return asked


async def _voiced(house: SimpleNamespace, asked: UnifiedMessage) -> None:
    await house.turn.dispatch(asked, GRAPH_TTS_COMPLETED, {
        "inbound_id": "m-1", "chat_channel_id": house.conversation, "reply_id": "r-1", "audio_b64": MP3, "size": 14,
        "media_type": "audio/mpeg", "duration_ms": 1800, "pieces": PIECES, "provider": "google", "model": "m", "voice": "kore"})
    await house.lines.join()


async def _ends(house: SimpleNamespace, asked: UnifiedMessage) -> None:
    await house.turn.dispatch(asked, GRAPH_RUN_COMPLETED, {"inbound_id": "m-1", "reply_id": "r-1"})
    await house.turn.end_run("m-1")
    await house.lines.join()


def _state(house: SimpleNamespace) -> str:
    return reply_delivery.places_of(house.path, "r-1")["whatsapp"].state


@pytest.mark.asyncio
async def test_on_whatsapp_the_voice_goes_in_the_words_place_as_one_message(house: SimpleNamespace) -> None:
    asked = await _replied(house)
    assert house.channels.handed == [] and _state(house) == reply_delivery.WAITING
    await _voiced(house, asked)
    await _ends(house, asked)
    [sent] = house.channels.handed
    words, voice = sent["content"]
    assert (words["body"], voice["content_type"], voice["body"]) == (WORDS, "audio", MP3)
    assert voice["metadata"]["words_beside"] == ""
    assert _state(house) == reply_delivery.SENT and house.events == []  # no second voice as an event


@pytest.mark.asyncio
async def test_the_lines_that_hold_a_link_go_as_text_beside_the_voice(house: SimpleNamespace) -> None:
    asked = await _replied(house, f"{WORDS}\n{LINK_LINE}")
    await _voiced(house, asked)
    assert house.channels.handed[0]["content"][1]["metadata"]["words_beside"] == LINK_LINE


@pytest.mark.asyncio
async def test_with_no_voice_made_the_words_go(house: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="GRAPH_SUB")
    asked = await _replied(house, LINK_LINE)  # only a link, no voice set, or a voice that failed: no voice event comes
    await _ends(house, asked)
    [sent] = house.channels.handed
    assert [item["body"] for item in sent["content"]] == [LINK_LINE]
    assert _state(house) == reply_delivery.SENT
    assert sum("no voice for the reply" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.asyncio
async def test_a_turn_cut_off_before_its_voice_sends_the_words(house: SimpleNamespace) -> None:
    await _replied(house)
    await house.turn.end_run("m-1")
    await house.lines.join()
    assert [f["content"][0]["body"] for f in house.channels.handed] == [WORDS]


@pytest.mark.asyncio
async def test_a_core_that_stops_meanwhile_sends_the_words_once_their_wait_is_over(house: SimpleNamespace) -> None:
    await _replied(house)
    await house.lines.resend_waiting("whatsapp")  # the outbox of the core that is back, too early
    assert house.channels.handed == []
    row = reply_delivery.places_of(house.path, "r-1")["whatsapp"]
    assert row.earliest is not None and row.earliest <= row.until
    reply_delivery.go_now(house.path, row.id, "whatsapp")  # its wait is over
    await house.lines.resend_waiting("whatsapp")
    assert [f["content"][0]["body"] for f in house.channels.handed] == [WORDS]


@pytest.mark.asyncio
async def test_whatsapp_away_when_the_voice_is_ready_keeps_the_words_waiting(house: SimpleNamespace) -> None:
    asked = await _replied(house)
    house.channels.connected = False
    await _voiced(house, asked)
    assert _state(house) == reply_delivery.WAITING
    house.channels.connected = True
    row = reply_delivery.places_of(house.path, "r-1")["whatsapp"]
    await house.lines.hand_place(row.id, "whatsapp")
    assert [[i["content_type"] for i in f["content"]] for f in house.channels.handed] == [["text"]]


@pytest.mark.asyncio
async def test_a_reply_that_cant_be_kept_goes_as_its_words_at_once(house: SimpleNamespace, monkeypatch) -> None:
    async def not_kept(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(speak_module, "_keep", not_kept)
    frames: list[UnifiedMessage] = []

    async def out(frame: UnifiedMessage) -> None:
        frames.append(frame)

    house.turn._emit = out
    await _replied(house)
    assert [f.content[0].body for f in frames] == [WORDS]


@pytest.mark.asyncio
@pytest.mark.parametrize(("channel", "alone"), [("whatsapp", False), ("devices", False)])
async def test_elsewhere_the_words_go_at_once_and_their_voice_follows(house: SimpleNamespace, channel: str, alone: bool) -> None:
    asked = await _replied(house, channel=channel, alone=alone)
    assert [f["content"][0]["body"] for f in house.channels.handed] == [WORDS]
    await _voiced(house, asked)
    await _ends(house, asked)
    [event] = house.events
    assert event["type"] == "message.voiced" and event["data"]["pieces"] == PIECES
    [reply] = [m for m in await list_message_history(house.path, house.conversation) if m["id"] == "r-1"]
    [clip] = [c for c in reply["content"] if c["content_type"] == "audio"]
    assert clip["metadata"]["pieces"] == PIECES  # what the chat page follows the words by
    assert reply["metadata"]["agent"]["speaks"] is True


# -- the reply's feeling, handed to its voice ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_feeling_picked_after_the_reply_reaches_the_voice_that_waits_for_it(house: SimpleNamespace, monkeypatch) -> None:
    house.ctx.preferences.current.feelings.way = "model"
    let_go, asks = asyncio.Event(), []

    async def picked(*_a: Any, **_k: Any) -> Any:
        asks.append(1)
        await let_go.wait()
        return {"feeling": "amused", "strength": 0.9, "by": "model"}, {}

    monkeypatch.setattr(speak_module, "_picked", picked)
    asked = _message("devices", "text", chat_channel_id=str(house.conversation))
    house.turn.begin_run(asked, await persist_inbound(house.path, asked))
    await house.turn.dispatch(asked, GRAPH_REPLY_COMPLETED, {
        "inbound_id": "m-1", "chat_channel_id": house.conversation, "reply_id": "r-1", "reply_text": WORDS, "written": True})
    felt = house.ctx.agent_manager.felt
    with pytest.raises(TimeoutError):
        await felt.wait("r-1", 0.05)  # not picked yet: the voice goes without
    waiting = asyncio.create_task(felt.wait("r-1", 2))
    await asyncio.sleep(0)
    let_go.set()
    # The one pick, given to whoever waits: the first wait gave its place up, so this one finds it or times out
    result = await asyncio.wait_for(asyncio.gather(waiting, return_exceptions=True), 3)
    assert result[0]["feeling"] == "amused" and asks == [1]


@pytest.mark.asyncio
async def test_a_reply_with_no_feeling_never_keeps_its_voice_waiting(house: SimpleNamespace) -> None:
    await _replied(house, channel="devices", alone=False)
    assert await house.ctx.agent_manager.felt.wait("r-1", 0.05) is None
