"""A message whose turn never ran gets a reply, saved like any reply (Ground B, phase 6).

- Hiro not ready, a turn that failed before its reply, an error between the tick and the turn, no chat model and a
  model step that failed: each reply is a waiting row of its channel, with the message it answers, so the send line
  hands it over and sends it again when the channel is back.
- The message's row says the turn never ran, with why, so the next start doesn't report it as missed.
- A turn that failed after its reply was kept gets no second reply, and keeps its own state.
- A reply whose save failed still goes out, and the failure is logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import MESSAGE_TYPE_EVENT, MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.domain import reply_delivery
from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.message_store import persist_inbound, save_message
from hirocli.runtime import agent_manager as am
from hirocli.runtime import never_ran
from hirocli.runtime.event_hub import CONVERSATION_TURN, EventHub
from hirocli.runtime.graph_event_subscriber import _FALLBACK_ERROR_BODY, GraphEventSubscriber
from hirocli.runtime.inbound_pipeline import InboundPipeline
from hirocli.runtime.running_work import RunningWork

pytestmark = pytest.mark.asyncio


@pytest.fixture
def ws(tmp_path: Path) -> SimpleNamespace:
    get_default_user_id(tmp_path)
    return SimpleNamespace(path=tmp_path, general=int(_list_channels(tmp_path)[0].id))


def _ctx(path: Path) -> SimpleNamespace:
    return SimpleNamespace(workspace_path=path, preferences=None, stop_event=asyncio.Event(), running_work=RunningWork(),
                           device_names=SimpleNamespace(resolve=lambda d: d))


def _message(general: int, msg_id: str = "msg-1") -> UnifiedMessage:
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id=msg_id, channel="devices", direction="inbound", sender_id="dev-1",
        metadata={"chat_channel_id": f"server-{general}"}), content=[ContentItem(content_type="text", body="hi")])


def _replies(path: Path, msg_id: str = "msg-1") -> list[dict[str, Any]]:
    """The agent rows answering the message: their words and metadata."""
    with sqlite3.connect(str(data_db_path(path))) as conn:
        rows = conn.execute("SELECT external_id, body, metadata FROM messages WHERE sender_type = 'agent' "
                            "AND json_extract(metadata, '$.in_reply_to') = ? ORDER BY id", (msg_id,)).fetchall()
    return [{"id": r[0], "body": r[1], **json.loads(r[2])} for r in rows]


def _agent_state(path: Path, msg_id: str = "msg-1") -> dict[str, Any]:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        row = conn.execute("SELECT metadata FROM messages WHERE external_id = ?", (msg_id,)).fetchone()
    return json.loads(row[0]).get("agent", {})


class _Agent:
    """An agent manager whose turn does what the test says, and the frames it sends."""

    def __init__(self, ws: SimpleNamespace, turn: Any = None) -> None:
        self.sent: list[UnifiedMessage] = []
        self.manager = am.AgentManager(_ctx(ws.path), SimpleNamespace(graph_subscriber=None,
                                                                      enqueue_outbound=self._send))
        self.manager._graph = object()
        if turn is not None:
            self.manager._handle_inner = turn  # type: ignore[method-assign]
        self.manager._ready.set()

    async def _send(self, msg: UnifiedMessage) -> None:
        self.sent.append(msg)

    async def handle(self, msg: UnifiedMessage) -> None:
        await self.manager.handle(msg, inbound_pk=await persist_inbound(self.manager._ctx.workspace_path, msg))


def _assert_waiting_reply(ws: SimpleNamespace, sent: list[UnifiedMessage] | None, kind: str) -> dict[str, Any]:
    """One reply: saved waiting on the message's channel, and its frame (when the test sees it) is the saved row."""
    [reply] = _replies(ws.path)
    # Phase 8: the one mark says it is a reply that never ran, and why
    [(channel, place)] = reply["places"].items()
    assert (place["state"], channel, reply["said"]["kind"], reply["said"]["code"]) == (
        reply_delivery.WAITING, "devices", "never_ran", kind)
    if sent is None:
        return reply
    [frame] = [m for m in sent if m.message_type == MESSAGE_TYPE_MESSAGE]
    assert frame.routing.id == reply["id"] and frame.content[0].body == reply["body"]
    return reply


async def test_a_message_hiro_isnt_ready_for_gets_a_reply_and_its_row_says_why(
        ws: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    # It was dropped with a warning, after the tick had said Hiro answers it
    agent = _Agent(ws)
    agent.manager._graph = None
    caplog.set_level(logging.WARNING, logger="AGENT")
    await agent.handle(_message(ws.general))

    reply = _assert_waiting_reply(ws, agent.sent, never_ran.NOT_READY)
    assert reply["body"] == never_ran.NOT_ANSWERED_WORDS
    state = _agent_state(ws.path)
    assert (state["status"], state["error"]["code"]) == ("failed", never_ran.NOT_READY)
    assert any("Graph not ready" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


async def test_a_turn_that_fails_before_its_reply_gets_one(ws: SimpleNamespace,
                                                           caplog: pytest.LogCaptureFixture) -> None:
    async def fails(msg: UnifiedMessage, **_: Any) -> None:
        raise RuntimeError("broken step")

    agent = _Agent(ws, fails)
    caplog.set_level(logging.ERROR, logger="AGENT")
    await agent.handle(_message(ws.general))

    _assert_waiting_reply(ws, agent.sent, never_ran.TURN_FAILED)
    assert _agent_state(ws.path)["error"]["code"] == never_ran.TURN_FAILED
    assert any("graph run failed" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)


async def test_a_turn_that_fails_after_its_reply_was_kept_gets_no_second(ws: SimpleNamespace) -> None:
    async def replies_then_fails(msg: UnifiedMessage, **_: Any) -> None:
        await save_message(ws.path, external_id="reply-real", channel_id=ws.general, sender_type="agent",
                           sender_id="server", content_type="text", body="Hello!",
                           metadata={"in_reply_to": msg.routing.id})
        raise RuntimeError("after the reply")

    agent = _Agent(ws, replies_then_fails)
    await agent.handle(_message(ws.general))

    assert [r["id"] for r in _replies(ws.path)] == ["reply-real"]
    assert agent.sent == []
    assert _agent_state(ws.path).get("status") != "failed"  # the turn's own state stands


async def test_an_error_between_the_tick_and_the_turn_gets_a_reply(ws: SimpleNamespace,
                                                                   caplog: pytest.LogCaptureFixture) -> None:
    sent: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        sent.append(msg)

    async def broken_turn(event: Any) -> None:
        raise RuntimeError("hub route broke")

    hub = EventHub()
    hub.route(CONVERSATION_TURN, broken_turn)
    pipeline = InboundPipeline(_ctx(ws.path), hub, emit)  # type: ignore[arg-type]
    caplog.set_level(logging.ERROR, logger="INBOUND")
    await pipeline.receive(_message(ws.general).model_dump(mode="json"))

    assert sent[0].message_type == MESSAGE_TYPE_EVENT  # the tick first
    _assert_waiting_reply(ws, sent, never_ran.TURN_FAILED)
    assert _agent_state(ws.path)["error"]["code"] == never_ran.TURN_FAILED
    assert any("couldn't reach its turn" in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)


async def test_no_chat_model_reply_is_saved_waiting(ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from hiro_memory.testing import ScriptedChatModel

    from hirocli.runtime.tests.test_turn_limits import _build, _manager

    compiled, _, graph = _build(ws.path, ScriptedChatModel(responses=[]), tools=())
    mgr, _ = _manager(ws.path, monkeypatch, compiled, graph, time_limit_s=30)
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_llm", lambda *a, **k: None)
    msg = _message(ws.general)
    await mgr._handle_inner(msg, inbound_pk=await persist_inbound(ws.path, msg))

    reply = _assert_waiting_reply(ws, None, "no_chat_model")
    assert "no chat model is configured" in reply["body"]
    assert _agent_state(ws.path)["error"]["code"] == "no_chat_model"


async def test_a_model_step_that_failed_gets_its_fallback_saved_waiting(ws: SimpleNamespace) -> None:
    sent: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        sent.append(msg)

    sub = GraphEventSubscriber(ctx=_ctx(ws.path), emit_outbound=emit)  # type: ignore[arg-type]
    msg = _message(ws.general)
    await persist_inbound(ws.path, msg)
    failed = {"node": "call_model", "inbound_id": msg.routing.id}
    await sub._emit_error_fallback(msg, failed, emit)
    await sub._emit_error_fallback(msg, failed, emit)  # once only

    reply = _assert_waiting_reply(ws, sent, "model_failed")
    assert reply["body"] == _FALLBACK_ERROR_BODY


async def test_a_reply_whose_save_failed_still_goes_out(ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
                                                        caplog: pytest.LogCaptureFixture) -> None:
    async def save_fails(*_: Any, **__: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("hirocli.domain.message_store.save_message", save_fails)
    sent: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        sent.append(msg)

    caplog.set_level(logging.ERROR, logger="SPEAK")
    await never_ran.reply(_ctx(ws.path), emit, _message(ws.general), never_ran.NOT_ANSWERED_WORDS, kind="x")

    assert len(sent) == 1 and _replies(ws.path) == []
    [line] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "not kept in the conversation" in line.getMessage() and line.exc_info is not None


async def test_ai_limit_reply_is_saved_waiting(ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from hiro_memory.testing import ScriptedChatModel

    from hirocli.runtime.tests.test_turn_limits import _build, _manager

    compiled, _, graph = _build(ws.path, ScriptedChatModel(responses=[]), tools=())
    mgr, _ = _manager(ws.path, monkeypatch, compiled, graph, time_limit_s=30)

    def all_at_their_limit(*a: Any, limits: Any = None, **k: Any) -> None:
        limits.passed_over.append("Main: its $1 for today is used")
        return None

    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_llm", all_at_their_limit)
    msg = _message(ws.general)
    await mgr._handle_inner(msg, inbound_pk=await persist_inbound(ws.path, msg))

    reply = _assert_waiting_reply(ws, None, "ai_limit_used")
    assert reply["body"].startswith("I can't answer right now: my AI limit is used")
    assert _agent_state(ws.path)["error"]["code"] == "ai_limit_used"
