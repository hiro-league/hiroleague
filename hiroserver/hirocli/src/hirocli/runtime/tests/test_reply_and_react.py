"""Replying to one message of a chat and putting an emoji on it, for a person and for Hiro: what is kept, what the next
turn reads, when Hiro's emoji lands, and WhatsApp both ways. The channels, the clock and the dice are stand-ins, and
every text is made up: nothing is sent or paid for."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from hiro_channel_sdk.models import ContentItem, EventPayload, MessageRouting, UnifiedMessage
from hiro_commons import switchboard

from hirocli.domain import message_marks as marks
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id
from hirocli.domain.message_store import _sync_list, persist_inbound
from hirocli.domain.people import add_person
from hirocli.runtime import emojis as emojis_module
from hirocli.runtime.agent_graph import GRAPH_EMOJI_ONLY, GRAPH_REPLY_COMPLETED, GRAPH_RUN_COMPLETED, chat_history
from hirocli.runtime.emojis import AFTER_WORDS_S, ALONE_S, BEFORE_WORDS_S, EmojisIn, HirosEmoji
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber
from hirocli.runtime.inbound_pipeline import _admit
from hirocli.runtime.request_handler import RequestContext, RequestRefused
from hirocli.runtime.request_methods import handle_messages_emojis, handle_messages_react
from hirocli.runtime.tests.send_lines import Channels, with_send_lines

LAUGH, HEART = "😂", "❤️"
DUCK, BAKERY = "The duck sat on Karim's shoe", "The bakery is closed"


class _Clock:
    """The emoji's clock and dice: every wait is recorded and over once what was handed over before it has gone, and
    ``first`` says the emoji goes first."""

    def __init__(self) -> None:
        self.waits: list[float] = []
        self.first = True
        self.lines: Any = None

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        await self.lines.join()

    def uniform(self, low: float, high: float) -> float:
        return (low + high) / 2

    def random(self) -> float:
        return 0.0 if self.first else 0.99


class _Channels(Channels):
    """WhatsApp's calls with their names, and what happened in the order it did."""

    def __init__(self) -> None:
        super().__init__()
        self.order: list[str] = []
        self.reactions: list[dict[str, Any]] = []
        self.told: list[tuple[str, dict[str, str]]] = []  # what the phones hear of a message's emojis

    async def call_channel(self, channel: str, name: str, params: dict[str, Any], *, timeout: float) -> Any:
        out = await super().call_channel(channel, name, params, timeout=timeout)
        if name == "react":
            self.reactions.append(params)
            self.order.append("emoji")
        return out

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None:
        if (message.get("event") or {}).get("type") == "message.emojis":
            assert (channel_name, message["routing"]["recipient_id"]) == ("devices", "phone-1")
            self.told.append((message["event"]["ref_id"], message["event"]["data"]["emojis"]))

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        self.order.append("words")
        return await super().hand_over(channel_name, frame)


@pytest_asyncio.fixture
async def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={}))
    person = add_person(tmp_path, name="Maro", role_ids=["owner"], whatsapp="+201112223334")
    conversation = int(person_conversation(tmp_path, chat_user_id(tmp_path, person.person_id, owner=True)).id)
    channels, clock = _Channels(), _Clock()
    ctx = with_send_lines(SimpleNamespace(workspace_path=tmp_path, agent_manager=None), channels)
    clock.lines = ctx.send_lines
    monkeypatch.setattr(ctx.send_lines._face, "start", lambda: None)  # it would fetch a browser to draw the face with
    running = asyncio.create_task(ctx.send_lines.run())
    turn = GraphEventSubscriber(ctx, ctx.send_lines.enqueue)
    turn.emoji = HirosEmoji(ctx, sleep=clock.sleep, chance=clock)  # type: ignore[arg-type]
    yield SimpleNamespace(path=tmp_path, conversation=conversation, channels=channels, ctx=ctx, clock=clock,
                          lines=ctx.send_lines, turn=turn)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


def _message(house: SimpleNamespace, msg_id: str, words: str, *, channel: str = "whatsapp", **metadata: Any) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel=channel, direction="inbound", sender_id="1@lid", metadata={
            "chat_channel_id": str(house.conversation), "wa_chat_jid": "201112223334@s.whatsapp.net", **metadata}),
        content=[ContentItem(content_type="text", body=words)])


async def _asks(house: SimpleNamespace, msg_id: str = "wa-1", words: str = DUCK, **metadata: Any) -> UnifiedMessage:
    asked = _message(house, msg_id, words, **metadata)
    house.turn.begin_run(asked, await persist_inbound(house.path, asked))
    return asked


async def _answers(house: SimpleNamespace, asked: UnifiedMessage, words: str = "Brave duck!", **payload: Any) -> None:
    """The turn's answer and its end, with everything it left running done."""
    msg_id = asked.routing.id
    if words:
        await house.turn.dispatch(asked, GRAPH_REPLY_COMPLETED, {
            "inbound_id": msg_id, "chat_channel_id": house.conversation, "reply_id": f"r-{msg_id}", "reply_text": words,
            **payload})
    else:
        await house.turn.dispatch(asked, GRAPH_EMOJI_ONLY, {"inbound_id": msg_id, **payload})
    await house.turn.dispatch(asked, GRAPH_RUN_COMPLETED, {"inbound_id": msg_id, "reply_id": f"r-{msg_id}" if words else ""})
    await house.turn.end_run(msg_id)
    await house.lines.join()
    left = [t for t in asyncio.all_tasks() if t.get_name().startswith("emoji-")]
    await asyncio.gather(*left)


def _kept(house: SimpleNamespace, msg_id: str) -> dict[str, Any]:
    [row] = [r for r in _sync_list(house.path, house.conversation, limit=None) if r["external_id"] == msg_id]
    return row["metadata"]


# -- when Hiro's emoji lands -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_written_reply_has_its_emoji_a_little_before_or_a_little_after(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house), emoji=LAUGH)
    house.clock.first = False
    await _answers(house, await _asks(house, "wa-2", BAKERY), "Try the one by the park.", emoji=HEART)
    assert house.channels.order == ["emoji", "words", "words", "emoji"]
    assert house.clock.waits == [sum(BEFORE_WORDS_S) / 2, sum(AFTER_WORDS_S) / 2]
    assert [_kept(house, m)["emojis"] for m in ("wa-1", "wa-2")] == [{"hiro": LAUGH}, {"hiro": HEART}]
    await house.lines.join()
    assert house.channels.told == [("wa-1", {"hiro": LAUGH}), ("wa-2", {"hiro": HEART})]
    assert [(r["message_id"], r["emoji"], r["to"]) for r in house.channels.reactions] == [
        ("wa-1", LAUGH, "201112223334@s.whatsapp.net"), ("wa-2", HEART, "201112223334@s.whatsapp.net")]


@pytest.mark.asyncio
async def test_a_spoken_replys_emoji_goes_at_once(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house), emoji=LAUGH, request_voice_reply=True)
    assert house.clock.waits == [] and len(house.channels.reactions) == 1


@pytest.mark.asyncio
async def test_an_emoji_alone_ends_the_turn_as_answered_with_no_words(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house), "", emoji=LAUGH)
    assert house.clock.waits == [sum(ALONE_S) / 2]
    assert house.channels.handed == [] and house.channels.order == ["emoji"]
    kept = _kept(house, "wa-1")
    assert kept["agent"]["status"] == "completed" and kept["emojis"] == {"hiro": LAUGH}
    assert len(_sync_list(house.path, house.conversation, limit=None)) == 1


@pytest.mark.asyncio
async def test_an_emoji_whatsapp_doesnt_take_never_holds_back_the_words(
        house: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    house.channels.fails = "whatsapp_failed"
    await _answers(house, await _asks(house), emoji=LAUGH)
    assert [frame["content"][0]["body"] for frame in house.channels.handed] == ["Brave duck!"]
    assert _kept(house, "wa-1")["emojis"] == {"hiro": LAUGH}  # it still shows in the chat
    said = [r for r in caplog.records if "isn't on WhatsApp" in r.getMessage()]
    assert len(said) == 1 and said[0].levelno == logging.WARNING


@pytest.mark.asyncio
async def test_a_whatsapp_slow_to_take_the_emoji_never_holds_back_the_words(
        house: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    taken = asyncio.Event()

    async def slow(*_a: Any) -> bool:
        return await taken.wait()

    monkeypatch.setattr(house.lines, "react", slow)
    answering = asyncio.create_task(_answers(house, await _asks(house), emoji=LAUGH))
    for _ in range(200):
        if house.channels.handed:
            break
        await asyncio.sleep(0.01)
    assert [frame["content"][0]["body"] for frame in house.channels.handed] == ["Brave duck!"]
    taken.set()
    await answering


@pytest.mark.asyncio
async def test_an_emoji_that_cant_be_kept_never_holds_back_the_words(
        house: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def broken(*_a: Any) -> None:
        raise OSError("disk")

    monkeypatch.setattr(emojis_module.message_marks, "set_emoji", broken)
    await _answers(house, await _asks(house), emoji=LAUGH)
    assert len(house.channels.handed) == 1
    assert [r.levelno for r in caplog.records if "couldn't be kept on its message" in r.getMessage()] == [logging.ERROR]


@pytest.mark.asyncio
async def test_a_message_written_on_the_page_gets_no_whatsapp_reaction(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house, "page-1", channel="devices"), emoji=LAUGH)
    assert house.channels.reactions == [] and _kept(house, "page-1")["emojis"] == {"hiro": LAUGH}


@pytest.mark.parametrize("mode", ["fake", "off"])
@pytest.mark.asyncio
async def test_where_whatsapp_isnt_real_the_emoji_is_only_logged(
        house: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(switchboard, "mode", lambda _system: mode)
    assert await house.lines.react("2011@s.whatsapp.net", "wa-1", LAUGH) is (mode == "fake")
    assert house.channels.calls == [] and any(f"WhatsApp is {mode} here" in r.getMessage() for r in caplog.records)


# -- the message Hiro quotes -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_reply_shows_the_earlier_message_it_quotes_and_hands_whatsapp_its_id(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house))
    asked = await _asks(house, "wa-2", BAKERY, reply_to={"id": "r-wa-1", "by": "hiro", "words": "Brave duck!"})
    await _answers(house, asked, "What did Karim do?", quote="the duck sat")
    quoted = {"id": "wa-1", "by": "person", "words": DUCK}
    assert _kept(house, "r-wa-2")["reply_to"] == quoted
    assert house.channels.handed[-1]["routing"]["metadata"]["reply_to"] == quoted


@pytest.mark.asyncio
async def test_a_reply_that_quotes_hiros_own_hands_whatsapp_the_id_it_gave_that_message(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house))
    marks.add_sent_as(house.path, "r-wa-1", ["wa-SENT"])
    await _asks(house, "wa-2", BAKERY)
    await _answers(house, await _asks(house, "wa-3", "What did you call her?"), "Brave!", quote="brave duck")
    quoted = {"id": "r-wa-1", "by": "hiro", "words": "Brave duck!", "sent_as": "wa-SENT"}
    assert _kept(house, "r-wa-3")["reply_to"] == quoted
    assert house.channels.handed[-1]["routing"]["metadata"]["reply_to"] == quoted


@pytest.mark.parametrize("quote", ["the bakery is closed", "the cat", ""])
@pytest.mark.asyncio
async def test_a_reply_to_the_last_message_or_with_words_nobody_said_shows_no_quote(house: SimpleNamespace, quote: str) -> None:
    await _asks(house)
    # The person's own message quotes one: that quote is never the reply's
    asked = await _asks(house, "wa-2", BAKERY, reply_to={"id": "wa-1", "by": "person", "words": DUCK})
    await _answers(house, asked, "Try the one by the park.", quote=quote)
    assert "reply_to" not in _kept(house, "r-wa-2")
    assert "reply_to" not in house.channels.handed[-1]["routing"]["metadata"]


# -- what the next turn reads ----------------------------------------------------------------------------------------


def _row(ext: str, by: str, body: str, **metadata: Any) -> dict[str, Any]:
    return {"external_id": ext, "sender_type": by, "body": body, "created_at": "2026-12-27T10:00:00Z", "metadata": metadata}


def _read(*rows: dict[str, Any]) -> list[str]:
    return [str(m.content) for m in chat_history.to_messages(list(rows), name="Maro")]


def test_each_note_sits_with_its_message_in_the_agreed_words() -> None:
    assert _read(
        _row("p1", "user", DUCK, emojis={"hiro": LAUGH}),
        _row("h1", "agent", "Brave duck!", in_reply_to="p1", emojis={"person": HEART}),
        _row("p2", "user", "It bit him", reply_to={"id": "h1", "by": "hiro", "words": "Brave duck!"}),
        _row("h2", "agent", "Ouch.", in_reply_to="p2", reply_to={"id": "p1", "by": "person", "words": DUCK}),
        _row("p3", "user", "That one", reply_to={"id": "p1", "by": "person", "words": DUCK}),
        _row("h3", "agent", "I called her brave.", in_reply_to="p3", reply_to={"id": "h1", "by": "hiro", "words": "Brave duck!"}),
    ) == [
        f"{DUCK}\n[You reacted with {LAUGH}]",
        f"Brave duck!\n[Maro reacted with {HEART}]",
        '[In reply to your message: "Brave duck!"]\nIt bit him',
        f'[In reply to their message: "{DUCK}"]\nOuch.',
        f'[In reply to their own message: "{DUCK}"]\nThat one',
        '[In reply to your own message: "Brave duck!"]\nI called her brave.',
    ]


def test_a_message_answered_with_an_emoji_alone_stays_in_the_history() -> None:
    rows = [_row("p1", "user", "thanks", emojis={"hiro": HEART}), _row("p2", "user", "good morning"),
            _row("h2", "agent", "Morning!", in_reply_to="p2")]
    assert [r["external_id"] for r in chat_history.window(rows, 25)] == ["p1", "p2", "h2"]
    assert _read(*rows)[0] == f"thanks\n[You reacted with {HEART}]"


# -- a person's reply and emoji coming in ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_persons_reply_is_kept_with_the_message_as_the_chat_has_it(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house))
    marks.add_sent_as(house.path, "r-wa-1", ["wa-SENT"])
    came = _message(house, "wa-2", "She is", sender_number="201112223334",
                    reply_to={"id": "wa-SENT", "by": "person", "words": "cut by WhatsA"})
    _admit(house.path, came, None)
    await persist_inbound(house.path, came)
    assert _kept(house, "wa-2")["reply_to"] == {"id": "r-wa-1", "by": "hiro", "words": "Brave duck!"}


def test_a_reply_to_a_message_the_chat_doesnt_hold_goes_without_its_quote(
        house: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    came = _message(house, "wa-2", "yes", sender_number="201112223334", reply_to={"id": "wa-X", "by": "hiro", "words": ""})
    _admit(house.path, came, None)
    assert "reply_to" not in came.routing.metadata
    assert sum("isn't in the conversation" in r.getMessage() for r in caplog.records) == 1


def _emoji(house: SimpleNamespace, target: str, emoji: str, number: str = "201112223334") -> UnifiedMessage:
    return UnifiedMessage(message_type="event", routing=MessageRouting(
        id="wa-R", channel="whatsapp", direction="inbound", sender_id="1@lid",
        metadata={"sender_number": number, "wa_msg_id": "R"}),
        event=EventPayload(type="message.emoji", ref_id=target, data={"emoji": emoji}))


@pytest.mark.asyncio
async def test_a_persons_whatsapp_emoji_is_kept_starts_no_turn_and_is_told_dealt_with(
        house: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    await _answers(house, await _asks(house))
    told: list[UnifiedMessage] = []

    async def emit(message: UnifiedMessage) -> None:
        told.append(message)

    came = EmojisIn(house.ctx, emit)
    await came.sent_as("whatsapp", "channel.sent_as", {"message_id": "r-wa-1", "ids": ["wa-SENT"]})
    await came.emoji(_emoji(house, "wa-SENT", HEART))
    assert _kept(house, "r-wa-1")["emojis"] == {"person": HEART}
    await came.emoji(_emoji(house, "wa-SENT", ""))
    assert _kept(house, "r-wa-1")["emojis"] == {}
    # One on a message from before Hiro, one that isn't an emoji, one from a number nobody has: said, and no failure
    for lost in (_emoji(house, "wa-OLD", HEART), _emoji(house, "wa-SENT", "ok"), _emoji(house, "wa-SENT", HEART, "2099")):
        await came.emoji(lost)
    dropped = [r for r in caplog.records if "An emoji dropped" in r.getMessage()]
    assert [r.levelno for r in dropped] == [logging.INFO] * 3 and _kept(house, "r-wa-1")["emojis"] == {}
    assert [(m.event.ref_id, m.event.data) for m in told if m.event] == [("wa-R", {"answering": False, "kept": True})] * 5
    assert len(_sync_list(house.path, house.conversation, limit=None)) == 2  # no message, so no turn


@pytest.mark.asyncio
async def test_a_phone_puts_an_emoji_and_one_that_was_away_reads_them_all(house: SimpleNamespace) -> None:
    await _answers(house, await _asks(house), emoji=LAUGH)
    ctx = RequestContext(house.ctx, SimpleNamespace())  # type: ignore[arg-type]
    ask = {"channel_id": house.conversation, "message_id": "r-wa-1"}
    assert await handle_messages_react({**ask, "emoji": HEART}, ctx) == {"emojis": {"person": HEART}}
    await house.lines.join()
    assert house.channels.told[-1] == ("r-wa-1", {"person": HEART})
    assert await handle_messages_emojis(ask, ctx) == {"emojis": {"wa-1": {"hiro": LAUGH}, "r-wa-1": {"person": HEART}}}
    # Taken off: a phone that was away hears that too
    await handle_messages_react(ask, ctx)
    assert (await handle_messages_emojis(ask, ctx))["emojis"]["r-wa-1"] == {}
    for wrong in ({"message_id": "wa-X", "emoji": HEART}, {"emoji": "ok"}):
        with pytest.raises(RequestRefused) as refused:
            await handle_messages_react({**ask, **wrong}, ctx)
        assert refused.value.code == "invalid"
