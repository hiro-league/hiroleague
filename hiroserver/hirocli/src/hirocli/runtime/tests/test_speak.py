"""The one way to speak and the history from the chat (Ground B, phase 8).

What an app tells a child through Hiro is kept in the child's conversation and is in Hiro's next turn with that child;
a reminder that opens an empty conversation is too; what the house says is in neither; a picture's description and a
tool its turn's end cut off are; one sending id is kept and sent once; a keep that fails still sends, with an ERROR.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id
from hirocli.domain.message_store import list_messages, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.preferences.models_chat import ChatPreferences
from hirocli.domain.said import SAID_KEY
from hirocli.runtime import speak as speak_module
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
    async def write_as_character(self, chat_channel_id: int | None, instruction: str) -> tuple[str, str]:
        return "Time to feed the cat 🐱", "Hiro"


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
                          preferences=SimpleNamespace(current=SimpleNamespace(chat=ChatPreferences())),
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
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6)
    assert len(history) == 1 and isinstance(history[0], AIMessage)
    assert str(history[0].content).startswith("[sent for HomeHiro, Today")
    assert str(history[0].content).endswith("Time to feed the cat 🐱")


def test_a_reminder_that_opens_an_empty_conversation_is_in_the_next_turn(workspace: Path) -> None:
    person_id, conversation_id = _child(workspace)
    asyncio.run(speak(_ctx(workspace), Saying(kind=REMINDER.name, for_person=person_id, words="Dentist at 4 PM",
                                              why="Due reminder", about="Dentist"),
                      emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("ok thanks", conversation_id, "m-1")))
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6)
    assert [type(m) for m in history] == [AIMessage]
    assert "[a reminder, Today" in str(history[0].content)


async def _no_frames(frame: UnifiedMessage) -> None:
    return None


def test_mind_bs_stamp_reaches_the_next_wake_and_not_the_turn_that_answers(workspace: Path) -> None:
    """A fix (Mind B, phase 15): the reply read where Hiro was going with his start, and asked it again."""
    person_id, conversation_id = _child(workspace)
    asyncio.run(speak(_ctx(workspace), Saying(kind=STARTED.name, for_person=person_id, words="How did the test go?",
                                              stamp={"intent": "check in", "why": "the test was today"}),
                      emit=_no_frames))
    asyncio.run(persist_inbound(workspace, _message("fine", conversation_id, "m-1")))
    history = chat_history.history(workspace, conversation_id, "m-1", limit=6)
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
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6)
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
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6)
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
    asyncio.run(persist_inbound(workspace, _message("q4", conversation_id, "m-4")))
    history = chat_history.history(workspace, conversation_id, "m-4", limit=4)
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

    async def write_as_character(self, chat_channel_id: int | None, instruction: str) -> tuple[str, str]:
        self.asked += 1
        return await super().write_as_character(chat_channel_id, instruction)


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
    history = chat_history.history(workspace, conversation_id, "m-2", limit=6, live=frozenset({"extension_state"}))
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
