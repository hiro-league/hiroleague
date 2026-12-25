"""The one way to speak and the history from the chat (Ground B, phase 8).

What an app tells a child through Hiro is kept in the child's conversation and is in Hiro's next turn with that child;
a reminder that opens an empty conversation is too; what the house says is in neither; a picture's description and a
tool its turn's end cut off are; one sending id is kept and sent once; a keep that fails still sends, with an ERROR.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import list_messages, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.preferences.models_chat import ChatPreferences
from hirocli.domain.preferences.models_feelings import FeelingsPreferences
from hirocli.domain.expression import EXPRESSION_KEY, NOT_SHOWN_KEY
from hirocli.domain.said import SAID_KEY
from hirocli.runtime import speak as speak_module
from hirocli.runtime.agent_manager import Written
from hirocli.runtime.agent_graph import chat_history
from hirocli.runtime.agent_graph.history_repair import CUT_TOOL_RESULT
from hirocli.runtime.outbound_pipeline import OutboundPipeline
from hirocli.runtime.outbound_sink import TAKEN
from hirocli.runtime.speak import APP_MESSAGE, MISSED_NOTICE, REMINDER, REPLY, STARTED, Saying, speak
from hirocli.runtime.running_work import RunningWork

CHILD = "201112223334"


class FakeChannels:
    """The channels, signed in: WhatsApp's send call and the device app's hand-over both take what they get."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.handed: list[dict[str, Any]] = []

    async def call_channel(self, channel: str, name: str, params: dict[str, Any], *, timeout: float) -> Any:
        self.calls.append(params)
        return {"sent": True}

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        self.handed.append(frame)
        return TAKEN

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None: ...

    def channel_connected(self, channel_name: str) -> bool:
        return True


class FakeAgent:
    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        return Written("Time to feed the cat 🐱", "Hiro")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={}))
    add_person(tmp_path, name="Michel", role_ids=["owner"], whatsapp="+201001234569")
    return tmp_path


def _child(workspace: Path) -> tuple[str, int]:
    person = add_person(workspace, name="Joe", role_id="kid", whatsapp=f"+{CHILD}")
    user_id = chat_user_id(workspace, person.person_id, owner=False)
    return person.person_id, int(person_conversation(workspace, user_id).id)


def _ctx(workspace: Path, channels: FakeChannels | None = None) -> SimpleNamespace:
    channels = channels or FakeChannels()
    ctx = SimpleNamespace(workspace_path=workspace, running_work=RunningWork(), agent_manager=FakeAgent(), extension_manager=channels,
                          preferences=SimpleNamespace(current=SimpleNamespace(chat=ChatPreferences(),
                                                                         feelings=FeelingsPreferences())),
                          device_targeting=SimpleNamespace(for_conversation=lambda conversation: ["phone-1"]))
    ctx.send_lines = OutboundPipeline(ctx, channels)  # type: ignore[arg-type]
    return ctx


def _message(text: str, conversation_id: int, msg_id: str) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="whatsapp", direction="inbound", sender_id=CHILD,
                               metadata={"chat_channel_id": str(conversation_id)}),
        content=[ContentItem(content_type="text", body=text)],
    )


def _rows(workspace: Path, conversation_id: int) -> list[dict[str, Any]]:
    return asyncio.run(list_messages(workspace, conversation_id))


def test_an_apps_message_to_a_child_is_in_the_childs_next_turn(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    channels = FakeChannels()
    spoken = asyncio.run(speak(_ctx(workspace, channels), Saying(kind=APP_MESSAGE.name, for_person=person_id,
                                                                 by="HomeHiro", instruction="Feed the cat")))
    assert spoken.sent and spoken.worded and channels.calls[0]["to"] == CHILD
    kept = _rows(workspace, conversation_id)
    assert [r["body"] for r in kept] == ["Time to feed the cat 🐱"]
    assert kept[0]["metadata"][SAID_KEY] == {"kind": "app_message", "by": "HomeHiro"}
    assert kept[0]["metadata"]["places"]["whatsapp"]["state"] == "sent"
    assert kept[0]["metadata"]["sent_to"] == ["whatsapp"]
    # The child answers: that turn's history holds what Hiro told them, labelled with the app
    asyncio.run(persist_inbound(workspace, _message("done!", conversation_id, "m-1")))
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6).messages
    assert len(history) == 1 and isinstance(history[0], AIMessage)
    assert str(history[0].content).startswith("[sent for HomeHiro, Today")
    assert str(history[0].content).endswith("Time to feed the cat 🐱")


def test_a_reminder_that_opens_an_empty_conversation_is_in_the_next_turn(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    asyncio.run(speak(_ctx(workspace), Saying(kind=REMINDER.name, for_person=person_id, words="Dentist at 4 PM",
                                              why="Due reminder", about="Dentist"),
                      emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("ok thanks", conversation_id, "m-1")))
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6).messages
    assert [type(m) for m in history] == [AIMessage]
    assert "[a reminder, Today" in str(history[0].content)


def test_what_hiro_starts_names_its_chat_as_the_phone_app_files_it(workspace: Path) -> None:
    """A fix: the frame named the chat "1", which the app doesn't have, so a reminder never showed on a connected
    phone. A reply named it "server-1", as the phone's own message did."""
    person_id, conversation_id = _child(workspace)
    channels = FakeChannels()
    asyncio.run(speak(_ctx(workspace, channels), Saying(kind=REMINDER.name, for_person=person_id,
                                                        words="Dentist at 4 PM", why="Due reminder", about="Dentist")))
    assert [f["routing"]["metadata"]["chat_channel_id"] for f in channels.handed] == [f"server-{conversation_id}"]


async def _no_frames(frame: UnifiedMessage) -> None:
    return None


def test_mind_bs_stamp_reaches_the_next_wake_and_not_the_turn_that_answers(workspace: Path) -> None:
    """A fix (Mind B, phase 15): the reply read where Hiro was going with his start, and asked it again."""
    person_id, conversation_id = _child(workspace)
    asyncio.run(speak(_ctx(workspace), Saying(kind=STARTED.name, for_person=person_id, words="How did the test go?",
                                              stamp={"intent": "check in", "why": "the test was today"}),
                      emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("fine", conversation_id, "m-1")))
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6).messages
    started = str(history[0].content)
    assert started.startswith("[I started this, ") and started.endswith("] How did the test go?")
    assert "check in" not in started
    rows = chat_history.read_rows(workspace, conversation_id, "m-1")
    assert "[I started this — to: check in] How did the test go?" in chat_history.transcript(rows, "Joe")[0]


def test_what_the_house_says_is_left_out_and_the_persons_message_stays(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("are you there?", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    asyncio.run(speak(_ctx(workspace), Saying(kind=MISSED_NOTICE.name, words="I missed 1 message.", answers=first,
                                              code="missed"), emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("hello?", conversation_id, "m-2")))
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6).messages
    assert [str(m.content) for m in history] == ["are you there?"]


def test_a_reply_follows_its_message_with_its_tools_a_picture_and_a_cut_call(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("look at this", conversation_id, "m-1")
    pk = asyncio.run(persist_inbound(workspace, first))
    from hirocli.domain.message_store import patch_message_metadata

    asyncio.run(patch_message_metadata(workspace, pk, {
        chat_history.PICTURES_KEY: ["a cat on a sofa"],
        "agent": {"tools": [{"id": "c1", "name": "reminder_keep", "status": "completed", "result": "Saved: feed"}]},
    }))
    chat_history.record_cut_tools(workspace, "m-1", [{"id": "c2", "name": "notify"}])
    asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words="Cute cat!", sending_id="reply-1",
                                              conversation_id=conversation_id, answers=first), emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("thanks", conversation_id, "m-2")))
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6).messages
    assert isinstance(history[0], HumanMessage) and "[A picture: a cat on a sofa]" in str(history[0].content)
    reply = str(history[1].content)
    assert "[I used reminder_keep: Saved: feed]" in reply
    assert f"[I used notify: {CUT_TOOL_RESULT}]" in reply
    assert reply.endswith("Cute cat!")


def test_the_window_keeps_whole_exchanges_and_the_newest_one(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    for n in range(4):
        msg = _message(f"q{n}", conversation_id, f"m-{n}")
        asyncio.run(persist_inbound(workspace, msg))
        asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words=f"a{n}", sending_id=f"r-{n}",
                                                  conversation_id=conversation_id, answers=msg), emit=_no_frames))
    with opened(data_db_path(workspace)) as conn:  # after a pause: with none, the history keeps growing
        conn.execute("UPDATE messages SET created_at = ?", (utc_iso(utc_now() - timedelta(minutes=6)),))
        conn.commit()
    asyncio.run(persist_inbound(workspace, _message("q4", conversation_id, "m-4")))
    history = chat_history.history(workspace, conversation_id, "m-4", limit=4).messages
    assert [str(m.content) for m in history] == ["q2", "a2", "q3", "a3"]


def test_one_sending_id_is_kept_and_sent_once(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    channels = FakeChannels()
    saying = Saying(kind=APP_MESSAGE.name, for_person=person_id, by="HomeHiro", words="Hi", sending_id="s-1")
    asyncio.run(speak(_ctx(workspace, channels), saying))
    again = asyncio.run(speak(_ctx(workspace, channels), Saying(kind=APP_MESSAGE.name, for_person=person_id,
                                                                by="HomeHiro", words="Hi", sending_id="s-1")))
    assert again.already and len(channels.calls) == 1 and len(_rows(workspace, conversation_id)) == 1


def test_a_keep_that_fails_still_sends_and_logs_an_error(workspace: Path, monkeypatch: pytest.MonkeyPatch,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    person_id, _conversation_id = _child(workspace)

    async def broken(*_a: Any, **_k: Any) -> int:
        raise OSError("disk full")

    monkeypatch.setattr("hirocli.domain.message_store.save_message", broken)
    channels = FakeChannels()
    caplog.set_level(logging.ERROR)
    spoken = asyncio.run(speak(_ctx(workspace, channels), Saying(kind=APP_MESSAGE.name, for_person=person_id,
                                                                 by="HomeHiro", words="Hi")))
    assert spoken.sent and not spoken.kept and len(channels.calls) == 1
    assert any("not kept in the conversation" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)


class CountingAgent(FakeAgent):
    def __init__(self) -> None:
        self.asked = 0

    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        self.asked += 1
        return await super().write_as_character(chat_channel_id, instruction, plain_ending=plain_ending, feels=feels)


def test_an_apps_message_to_someone_with_no_number_is_not_kept(workspace: Path) -> None:
    # A fix: it was kept in their conversation, and Hiro's next turn read it as said, though nothing went out
    person = add_person(workspace, name="Nour", role_id="kid")
    conversation_id = int(person_conversation(workspace, chat_user_id(workspace, person.person_id, owner=False)).id)
    channels, agent = FakeChannels(), CountingAgent()
    ctx = _ctx(workspace, channels)
    ctx.agent_manager = agent

    spoken = asyncio.run(speak(ctx, Saying(kind=APP_MESSAGE.name, for_person=person.person_id, by="HomeHiro",
                                           instruction="Feed the cat")))

    assert not spoken.sent and not spoken.kept and spoken.error == "Nour has no WhatsApp number"
    assert _rows(workspace, conversation_id) == [] and channels.calls == [] and channels.handed == []
    assert agent.asked == 0  # nothing to send, so no AI call to word it


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="No kind of message"):
        speak_module.kind_of("gossip")


def test_a_past_live_read_reads_as_out_of_date(workspace: Path) -> None:
    from hirocli.domain.message_store import patch_message_metadata
    from hirocli.runtime.agent_graph.nodes.call_model_support import stale_note

    _person_id, conversation_id = _child(workspace)
    first = _message("who is home?", conversation_id, "m-1")
    pk = asyncio.run(persist_inbound(workspace, first))
    asyncio.run(patch_message_metadata(workspace, pk, {
        "agent": {"tools": [{"id": "c1", "name": "extension_state", "status": "completed", "result": "Michel, Maro"}]},
    }))
    asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words="Michel and Maro.", sending_id="reply-1",
                                              conversation_id=conversation_id, answers=first), emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("and now?", conversation_id, "m-2")))
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6, live=frozenset({"extension_state"})).messages
    reply = str(history[1].content)
    assert stale_note("extension_state") in reply and "Michel, Maro" not in reply


def test_at_start_every_past_copy_is_removed_and_a_cut_call_noted(workspace: Path) -> None:
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.graph import START, MessagesState, StateGraph

    from hirocli.domain.db import db_path
    from hirocli.runtime import agent_manager as am

    _person_id, conversation_id = _child(workspace)
    asyncio.run(persist_inbound(workspace, _message("turn on the lights", conversation_id, "m-1")))
    call = {"name": "lights", "args": {}, "id": "c1", "type": "tool_call"}

    async def run() -> tuple[int, int]:
        async with AsyncSqliteSaver.from_conn_string(str(db_path(workspace))) as saver:
            graph = StateGraph(MessagesState)
            graph.add_node("n", lambda s: {})
            graph.add_edge(START, "n")
            compiled = graph.compile(checkpointer=saver)
            # A crash's copy of one turn (its call open), and a conversation's copy from before phase 8
            await compiled.ainvoke({"messages": [HumanMessage("q"), AIMessage("", tool_calls=[call])]},
                                   {"configurable": {"thread_id": am.turn_copy_id("m-1")}})
            await compiled.ainvoke({"messages": [HumanMessage("old")]}, {"configurable": {"thread_id": "1"}})
            mgr = am.AgentManager(SimpleNamespace(workspace_path=workspace, running_work=RunningWork(), preferences=None),
                                  SimpleNamespace(enqueue_outbound=_no_frames))
            await mgr._remove_past_copies(saver)
            async with saver.conn.execute("SELECT count(*) FROM checkpoints") as c:
                checkpoints = (await c.fetchone())[0]
            async with saver.conn.execute("SELECT count(*) FROM writes") as c:
                writes = (await c.fetchone())[0]
            return checkpoints, writes

    assert asyncio.run(run()) == (0, 0)
    [row] = [r for r in _rows(workspace, conversation_id) if r["external_id"] == "m-1"]
    assert row["metadata"]["agent"]["tools"] == [{"id": "c1", "name": "lights", "status": chat_history.CUT}]


# --- Hiro Row 1 - Body: the feeling kept with what Hiro says, and carried in its frames ---

HAPPY = {"feeling": "happy", "strength": 0.7, "by": "mind"}


class FeelingAgent(FakeAgent):
    """The character words a reminder with its feelings on: the message, and the feeling beside it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, bool]] = []

    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        self.asked.append((instruction, plain_ending, feels))
        return Written("The dentist is at 4 — you've got this!", "Hiro", dict(HAPPY))


class BrokenAgent(FakeAgent):
    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        raise RuntimeError("Hiro's wording couldn't be read as a message with its feeling")


def test_a_reply_keeps_the_feeling_the_mind_named_and_its_frame_carries_it(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("I passed!", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    frames: list[UnifiedMessage] = []

    async def keep_frame(frame: UnifiedMessage) -> None:
        frames.append(frame)

    spoken = asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words="Well done!", sending_id="reply-1",
                                                       conversation_id=conversation_id, answers=first,
                                                       expression=dict(HAPPY)), emit=keep_frame))
    assert spoken.expression == HAPPY
    reply = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"][0]
    assert reply["body"] == "Well done!" and reply["metadata"][EXPRESSION_KEY] == HAPPY
    assert frames[0].routing.metadata[EXPRESSION_KEY] == HAPPY


def test_a_reply_with_no_feeling_keeps_none(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("hi", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words="Hi!", sending_id="reply-1",
                                              conversation_id=conversation_id, answers=first), emit=_no_frames))
    reply = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"][0]
    assert EXPRESSION_KEY not in reply["metadata"]


def test_a_worded_reminder_keeps_its_feeling_and_the_apps_frame_carries_it(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    channels = FakeChannels()
    ctx = _ctx(workspace, channels)
    ctx.agent_manager = agent = FeelingAgent()
    spoken = asyncio.run(speak(ctx, Saying(kind=REMINDER.name, for_person=person_id, words="Dentist at 4 PM",
                                           instruction="Remind them of the dentist.", why="Due reminder"),
                               emit=_no_frames))
    assert spoken.worded and spoken.expression == HAPPY
    # The kind carries a feeling, and its plain ending is handed over for when the character answers in plain words
    assert agent.asked[0][1:] == ("Reply with the message only.", True)
    assert "Reply with the message only." not in agent.asked[0][0]
    kept = _rows(workspace, conversation_id)
    assert kept[0]["metadata"][EXPRESSION_KEY] == HAPPY
    assert [f["routing"]["metadata"].get(EXPRESSION_KEY) for f in channels.handed] == [HAPPY]


def test_a_reminder_the_character_couldnt_word_goes_in_plain_words_with_no_feeling(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    ctx = _ctx(workspace)
    ctx.agent_manager = BrokenAgent()
    spoken = asyncio.run(speak(ctx, Saying(kind=REMINDER.name, for_person=person_id, words="Dentist at 4 PM",
                                           instruction="Remind them of the dentist.", why="Due reminder"),
                               emit=_no_frames))
    assert not spoken.worded and spoken.words == "Dentist at 4 PM" and spoken.expression is None
    assert EXPRESSION_KEY not in _rows(workspace, conversation_id)[0]["metadata"]


def test_a_conversation_hiro_starts_keeps_the_feeling_of_its_decision(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    concerned = {"feeling": "concerned", "strength": 0.4, "by": "mind"}
    asyncio.run(speak(_ctx(workspace), Saying(kind=STARTED.name, for_person=person_id, words="How are you feeling?",
                                              expression=concerned), emit=_no_frames))
    assert _rows(workspace, conversation_id)[0]["metadata"][EXPRESSION_KEY] == concerned


def test_an_apps_message_carries_no_feeling_even_when_its_asker_hands_one(workspace: Path) -> None:
    # A kind the character words takes its feeling from that wording only: an app's message names none
    person_id, conversation_id = _child(workspace)
    asyncio.run(speak(_ctx(workspace), Saying(kind=APP_MESSAGE.name, for_person=person_id, by="HomeHiro",
                                              instruction="Feed the cat", expression=dict(HAPPY))))
    assert EXPRESSION_KEY not in _rows(workspace, conversation_id)[0]["metadata"]



def test_the_characters_wording_in_its_form_is_its_message_and_its_feeling() -> None:
    from hirocli.domain.expression import WordedForm
    from hirocli.runtime.agent_manager import _worded

    raw = AIMessage(content="")
    answer = WordedForm(message=" The dentist is at 4. ", feeling="concerned", strength=0.3)
    assert _worded({"parsed": answer, "raw": raw}, "Hiro") == (
        "The dentist is at 4.", {"feeling": "concerned", "strength": 0.3, "by": "mind"}, raw)


def test_a_wording_that_cant_be_read_as_its_form_fails_so_its_plain_words_go() -> None:
    from hirocli.runtime.agent_manager import _worded

    with pytest.raises(RuntimeError, match="couldn't be read as a message with its feeling"):
        _worded({"parsed": None, "parsing_error": ValueError("no JSON"), "raw": AIMessage(content="hi")}, "Hiro")


def test_a_message_hiro_starts_with_a_strong_feeling_is_followed_on_whatsapp_by_its_face(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Hiro Row 1 - Body, phase 8: the words go first, then the face, to the same number (the browser stood in for)
    from hirocli.services.face import recorder

    async def picture(page: str, feeling: str, strength: float, **_: Any) -> bytes:
        return b"\xff\xd8 the face"

    monkeypatch.setattr(recorder, "picture", picture)
    person_id, _ = _child(workspace)
    channels = FakeChannels()
    ctx = _ctx(workspace, channels)
    ctx.config = SimpleNamespace(admin_port=7383)
    concerned = {"feeling": "concerned", "strength": 0.9, "by": "mind"}

    async def started_then_faced() -> None:
        await speak(ctx, Saying(kind=STARTED.name, for_person=person_id, words="How are you feeling?",
                                expression=concerned))
        await asyncio.gather(*ctx.send_lines._face._jobs)  # noqa: SLF001 — the face is sent in the background

    asyncio.run(started_then_faced())
    assert [(c["to"], c.get("text"), "image_b64" in c) for c in channels.calls] == [
        (CHILD, "How are you feeling?", False), (CHILD, "", True)]


# --- Hiro Row 1 - Body, phase 5: the second way, a decision model picks the feeling from what the character wrote ---

PICKED = {"feeling": "happy", "strength": 0.75, "by": "model", "probability": 0.6}


class PickerAgent(FakeAgent):
    """A character whose feelings are on (or off), found for any conversation."""

    def __init__(self, feelings: bool = True) -> None:
        self.feelings = feelings

    def character_of(self, chat_channel_id: int | None) -> Any:
        return SimpleNamespace(emotions_enabled=self.feelings, name="Hiro")


async def _felt(ctx: Any, saying: Saying, emit: Any = None) -> Any:
    """``speak``, and then the feeling the decision model picks for it, which comes once the message has gone."""
    spoken = await speak(ctx, saying, emit)
    if spoken.feeling is not None:
        await spoken.feeling
    return spoken


def _picker_ctx(workspace: Path, monkeypatch: pytest.MonkeyPatch, *, way: str = "model",
                feelings: bool = True, **switches: Any) -> tuple[SimpleNamespace, list[dict[str, Any]]]:
    from hirocli.services.feelings import picker

    asked: list[dict[str, Any]] = []
    picked = switches.pop("picked", None)  # what the model names, from what it was asked; a plain feeling without it

    async def pick_feeling(workspace_path: Path, prefs: Any, words: str, **kw: Any) -> picker.Picked:
        asked.append({"words": words, **kw})
        found = dict(PICKED) if picked is None else picked(**kw)
        return found if isinstance(found, picker.Picked) else picker.Picked(found)

    monkeypatch.setattr(picker, "pick_feeling", pick_feeling)
    ctx = _ctx(workspace)
    ctx.agent_manager = PickerAgent(feelings)
    ctx.preferences.current.feelings = FeelingsPreferences(way=way, **switches)
    return ctx, asked


def test_with_the_decision_model_a_reply_the_character_wrote_gets_the_feeling_it_picks(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("I passed!", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    ctx, asked = _picker_ctx(workspace, monkeypatch)
    spoken = asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words="Well done!", sending_id="reply-1",
                                           conversation_id=conversation_id, answers=first, by_character=True,
                                           answers_text="I passed!"), emit=_no_frames))
    assert spoken.expression == PICKED
    assert asked[0]["words"] == "Well done!" and asked[0]["answers"] == "I passed!"
    reply = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"][0]
    assert reply["metadata"][EXPRESSION_KEY] == PICKED


def test_a_message_hiro_starts_is_picked_alone_and_words_it_didnt_write_are_not_picked(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    person_id, conversation_id = _child(workspace)
    first = _message("hi", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    ctx, asked = _picker_ctx(workspace, monkeypatch)
    asyncio.run(_felt(ctx, Saying(kind=STARTED.name, for_person=person_id, words="How was the match?",
                                  by_character=True), emit=_no_frames))
    # Who is who goes with it (phase 10); the picker reads no conversation for a message Hiro starts
    assert [{k: v for k, v in a.items() if k != "context"} for a in asked] == [
        {"words": "How was the match?", "answers": "", "person": "Joe", "hiro": "Hiro", "feeling": True, "strip": True,
         "action": True}]
    # A reply the model didn't write (a time limit's words) and an app's message carry none
    asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words="That took too long.", sending_id="reply-2",
                                  conversation_id=conversation_id, answers=first), emit=_no_frames))
    asyncio.run(_felt(ctx, Saying(kind=APP_MESSAGE.name, for_person=person_id, by="HomeHiro",
                                  instruction="Feed the cat")))
    assert len(asked) == 1


@pytest.mark.parametrize("way, feelings", [("mind", True), ("model", False)])
def test_nothing_is_picked_when_the_mind_names_feelings_or_the_characters_are_off(
        workspace: Path, monkeypatch: pytest.MonkeyPatch, way: str, feelings: bool) -> None:
    person_id, conversation_id = _child(workspace)
    ctx, asked = _picker_ctx(workspace, monkeypatch, way=way, feelings=feelings)
    asyncio.run(_felt(ctx, Saying(kind=STARTED.name, for_person=person_id, words="How was the match?",
                                  by_character=True), emit=_no_frames))
    assert asked == []
    kept = _rows(workspace, conversation_id)[0]["metadata"]
    assert EXPRESSION_KEY not in kept
    why = {"why": "mind_none" if feelings else "character_off"}
    assert kept[NOT_SHOWN_KEY] == {"feeling": why, "strip": why, "action": why}


def _reply_with_sign(workspace: Path, conversation_id: int, n: int, sign: str = "yes") -> dict[str, Any] | None:
    asked = _message(f"message {n}", conversation_id, f"m-{n}")
    asyncio.run(persist_inbound(workspace, asked))
    spoken = asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words=f"answer {n}", sending_id=f"reply-{n}",
                                                       conversation_id=conversation_id, answers=asked,
                                                       expression={**HAPPY, "strip": sign}), emit=_no_frames))
    return spoken.expression


def test_the_strips_sign_shows_at_most_once_in_four_messages_and_never_twice_in_a_row(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    shown = [bool((_reply_with_sign(workspace, conversation_id, n) or {}).get("strip")) for n in range(1, 10)]
    assert shown == [True, False, False, False, True, False, False, False, True]
    kept = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"]
    # the message whose sign was left out keeps its feeling, and only the shown ones carry a sign
    assert all(r["metadata"][EXPRESSION_KEY]["feeling"] == "happy" for r in kept)
    assert [bool(r["metadata"][EXPRESSION_KEY].get("strip")) for r in kept] == shown


def _reply_laughing(workspace: Path, conversation_id: int, n: int) -> dict[str, Any] | None:
    asked = _message(f"joke {n}", conversation_id, f"j-{n}")
    asyncio.run(persist_inbound(workspace, asked))
    laugh = {**HAPPY, "strip": "haha", "action": {"name": "laughing", "when": "before"}}
    spoken = asyncio.run(speak(_ctx(workspace), Saying(kind=REPLY.name, words=f"ha {n}", sending_id=f"laugh-{n}",
                                                       conversation_id=conversation_id, answers=asked,
                                                       expression=laugh), emit=_no_frames))
    return spoken.expression


def test_a_laugh_plays_at_most_once_in_six_messages_and_brings_its_own_sign(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    said = [_reply_laughing(workspace, conversation_id, n) or {} for n in range(1, 9)]
    assert [bool(e.get("action")) for e in said] == [True, False, False, False, False, False, True, False]
    # with the laugh, its own sign (HA HA HA) is the strip's: the message's goes; without it, the sign stays when it may
    assert [e.get("strip") for e in said] == [None, "haha", None, None, None, "haha", None, None]
    kept = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"]
    assert kept[0]["metadata"][EXPRESSION_KEY]["action"] == {"name": "laughing", "when": "before"}


# --- Hiro Row 1 - Body, phase 11: the decision model picks the sign and the action too, kept rare by the same count ---


def _all_of_it(*, feeling: bool, strip: bool, action: bool, **_: Any) -> dict[str, Any] | None:
    """A model that names a sign and an action each time it is asked for one."""
    named: dict[str, Any] = {**(PICKED if feeling else {"by": "model"})}
    if strip:
        named["strip"] = "yes"
    if action:
        named["action"] = {"name": "singing", "when": "during"}
    return named


def _picked_reply(workspace: Path, ctx: SimpleNamespace, conversation_id: int, n: int,
                  reaction: dict[str, Any] | None = None) -> dict[str, Any]:
    asked = _message(f"message {n}", conversation_id, f"p-{n}")
    asyncio.run(persist_inbound(workspace, asked))
    if reaction:
        from hirocli.domain.data_store import data_db_path
        from hirocli.domain.expression import REACTION_KEY
        from hiro_commons.sqlite import opened

        with opened(str(data_db_path(workspace))) as conn:
            conn.execute("UPDATE messages SET metadata = json_set(COALESCE(metadata, '{}'), ?, json(?)) "
                         "WHERE external_id = ?", (f"$.{REACTION_KEY}", json.dumps(reaction), f"p-{n}"))
    spoken = asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words=f"answer {n}", sending_id=f"picked-{n}",
                                           conversation_id=conversation_id, answers=asked, by_character=True,
                                           answers_text=f"message {n}"), emit=_no_frames))
    return spoken.expression or {}


@pytest.mark.parametrize("reply_feeling, reply_action, asked_for", [
    (True, True, (True, True, True)),
    (True, False, (True, True, False)),  # the sign goes with the feeling's switch
    (False, True, (False, False, True)),
    (False, False, None),
])
def test_the_replys_switches_say_what_the_decision_model_is_asked(
        workspace: Path, monkeypatch: pytest.MonkeyPatch, reply_feeling: bool, reply_action: bool,
        asked_for: tuple[bool, bool, bool] | None) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, asked = _picker_ctx(workspace, monkeypatch, reply_feeling=reply_feeling, reply_action=reply_action,
                             picked=_all_of_it)
    said = _picked_reply(workspace, ctx, conversation_id, 1)
    assert [(a["feeling"], a["strip"], a["action"]) for a in asked] == ([asked_for] if asked_for else [])
    assert bool(said.get("feeling")) is reply_feeling and bool(said.get("action")) is reply_action
    assert bool(said.get("strip")) is (reply_feeling and not reply_action)  # an action brings its own sign


def test_the_decision_model_isnt_asked_for_what_showed_lately(workspace: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, asked = _picker_ctx(workspace, monkeypatch, picked=_all_of_it)
    said = [_picked_reply(workspace, ctx, conversation_id, n) for n in range(1, 9)]
    assert [bool(e.get("action")) for e in said] == [True, False, False, False, False, False, True, False]
    assert [bool(e.get("strip")) for e in said] == [False, True, False, False, False, True, False, False]
    assert [a["action"] for a in asked] == [True, False, False, False, False, False, True, False]
    assert [a["strip"] for a in asked] == [True, True, False, False, False, True, False, False]
    assert all(a["feeling"] for a in asked)  # the feeling is asked each time


def test_a_reply_whose_reaction_acted_isnt_asked_for_an_action(workspace: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, asked = _picker_ctx(workspace, monkeypatch, picked=_all_of_it)
    laughed = {"feeling": "amused", "strength": 1.0, "by": "model", "action": {"name": "laughing"}}
    said = _picked_reply(workspace, ctx, conversation_id, 1, reaction=laughed)
    assert asked[0]["action"] is False and "action" not in said
    assert said["strip"] == "yes"  # the sign is counted on its own


def test_with_only_the_actions_switch_on_nothing_is_asked_after_one_went_lately(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, asked = _picker_ctx(workspace, monkeypatch, reply_feeling=False, picked=_all_of_it)
    first = _picked_reply(workspace, ctx, conversation_id, 1)
    assert first == {"by": "model", "action": {"name": "singing", "when": "during"}}
    assert _picked_reply(workspace, ctx, conversation_id, 2) == {}
    assert len(asked) == 1  # no request at all, so no cost


# --- Hiro Row 1 - Body, phase 12: each part that doesn't show keeps its reason on the message, apart from the expression


def _why(workspace: Path, conversation_id: int) -> dict[str, Any]:
    """What the newest message of Hiro's keeps about the parts that didn't show."""
    newest = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"][-1]
    return newest["metadata"].get(NOT_SHOWN_KEY, {})


def test_a_switched_off_part_says_so_and_the_shown_ones_say_nothing(workspace: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, _asked = _picker_ctx(workspace, monkeypatch, reply_action=False, picked=_all_of_it)
    _picked_reply(workspace, ctx, conversation_id, 1)
    assert _why(workspace, conversation_id) == {"action": {"why": "off"}}
    ctx, _asked = _picker_ctx(workspace, monkeypatch, reply_feeling=False, reply_action=False)
    _picked_reply(workspace, ctx, conversation_id, 2)
    assert _why(workspace, conversation_id) == {part: {"why": "off"} for part in ("feeling", "strip", "action")}


def test_one_that_went_lately_and_an_actions_own_sign_say_so(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _person_id, conversation_id = _child(workspace)
    ctx, _asked = _picker_ctx(workspace, monkeypatch, picked=_all_of_it)
    _picked_reply(workspace, ctx, conversation_id, 1)
    assert _why(workspace, conversation_id) == {"strip": {"why": "action_has_one"}}
    _picked_reply(workspace, ctx, conversation_id, 2)
    assert _why(workspace, conversation_id) == {"action": {"why": "lately"}}
    _picked_reply(workspace, ctx, conversation_id, 3)
    assert _why(workspace, conversation_id) == {"strip": {"why": "lately"}, "action": {"why": "lately"}}


def test_a_sign_the_mind_named_and_code_left_out_keeps_its_name(workspace: Path) -> None:
    _person_id, conversation_id = _child(workspace)
    _reply_with_sign(workspace, conversation_id, 1)
    assert _why(workspace, conversation_id) == {"action": {"why": "mind_none"}}
    _reply_with_sign(workspace, conversation_id, 2)
    assert _why(workspace, conversation_id) == {"strip": {"why": "lately", "name": "yes"},
                                                "action": {"why": "mind_none"}}


def test_what_the_picker_says_is_kept_as_it_is_and_never_travels(workspace: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.services.feelings.picker import Picked

    unsure = {"feeling": {"why": "unsure", "name": "happy", "chance": 0.08}, "strip": {"why": "no_feeling"},
              "action": {"why": "none"}}
    _person_id, conversation_id = _child(workspace)
    first = _message("hi", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    ctx, _asked = _picker_ctx(workspace, monkeypatch, picked=lambda **_: Picked(None, unsure))
    frames: list[Any] = []

    async def keep_frame(frame: Any) -> None:
        frames.append(frame)

    spoken = asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words="Hello.", sending_id="r-1", by_character=True,
                                           conversation_id=conversation_id, answers=first), emit=keep_frame))
    assert spoken.expression is None and _why(workspace, conversation_id) == unsure
    assert len(frames) == 1 and NOT_SHOWN_KEY not in frames[0].model_dump_json()


def test_the_reply_goes_out_before_its_feeling_is_picked(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.services.feelings import picker

    _person_id, conversation_id = _child(workspace)
    first = _message("I passed!", conversation_id, "m-1")
    asyncio.run(persist_inbound(workspace, first))
    ctx, _asked = _picker_ctx(workspace, monkeypatch)
    frames: list[UnifiedMessage] = []

    async def keep_frame(frame: UnifiedMessage) -> None:
        frames.append(frame)

    async def go() -> None:
        may_pick = asyncio.Event()

        async def pick_feeling(*_: Any, context: Any, **__: Any) -> picker.Picked:
            await may_pick.wait()
            assert "Well done!" not in [words for _mine, words in context.turns]  # its own row isn't its context
            return picker.Picked(dict(PICKED))

        monkeypatch.setattr(picker, "pick_feeling", pick_feeling)
        spoken = await speak(ctx, Saying(kind=REPLY.name, words="Well done!", sending_id="reply-1", answers=first,
                                         conversation_id=conversation_id, by_character=True,
                                         answers_text="I passed!"), emit=keep_frame)
        # Sent and kept while the model still thinks; on the old code this waited for the pick
        assert [f.routing.id for f in frames] == ["reply-1"] and spoken.kept and spoken.feeling is not None
        reply = [r for r in await asyncio.to_thread(_rows, workspace, conversation_id) if r["sender_type"] == "agent"][0]
        assert EXPRESSION_KEY not in reply["metadata"] and NOT_SHOWN_KEY not in reply["metadata"]
        may_pick.set()
        await spoken.feeling

    asyncio.run(go())
    reply = [r for r in _rows(workspace, conversation_id) if r["sender_type"] == "agent"][0]
    assert reply["metadata"][EXPRESSION_KEY] == PICKED and reply["metadata"]["in_reply_to"] == "m-1"


@pytest.mark.parametrize("sent_first", [True, False])
def test_on_whatsapp_the_face_waits_for_the_message_and_its_feeling(workspace: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    sent_first: bool) -> None:
    _person_id, conversation_id = _child(workspace)
    first = _message("I passed!", conversation_id, "m-1")
    first.routing.channel = "whatsapp"
    asyncio.run(persist_inbound(workspace, first))
    ctx, _asked = _picker_ctx(workspace, monkeypatch)
    ctx.preferences.current.feelings.whatsapp_face_strength = 0.5
    face = ctx.send_lines._face  # noqa: SLF001 — what the send line tells once WhatsApp took the message
    faces: list[tuple[str, Any]] = []
    monkeypatch.setattr(face, "_decide", lambda to, expression, sending_id: faces.append((to, expression["feeling"])))

    async def sent(_frame: UnifiedMessage) -> None:
        if sent_first:
            face.after_sent("2010", {}, "reply-1")

    asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words="Well done!", sending_id="reply-1", answers=first,
                                  conversation_id=conversation_id, by_character=True), emit=sent))
    if not sent_first:
        assert faces == []
        face.after_sent("2010", {}, "reply-1")  # the send had read the row before the feeling was on it
    assert faces == [("2010", "happy")]


def test_a_bug_in_the_pick_and_words_hiro_didnt_write_say_so_and_an_apps_message_says_nothing(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    person_id, conversation_id = _child(workspace)

    def broken(**_: Any) -> None:
        raise RuntimeError("a bug")

    ctx, _asked = _picker_ctx(workspace, monkeypatch, picked=broken)
    _picked_reply(workspace, ctx, conversation_id, 1)
    assert {w["why"] for w in _why(workspace, conversation_id).values()} == {"failed"}
    asked = _message("more", conversation_id, "m-9")
    asyncio.run(persist_inbound(workspace, asked))
    asyncio.run(_felt(ctx, Saying(kind=REPLY.name, words="That took too long.", sending_id="r-9",
                                  conversation_id=conversation_id, answers=asked), emit=_no_frames))
    assert {w["why"] for w in _why(workspace, conversation_id).values()} == {"plain"}
    asyncio.run(_felt(ctx, Saying(kind=APP_MESSAGE.name, for_person=person_id, by="HomeHiro",
                                  words="The door is open")))
    assert _why(workspace, conversation_id) == {}
