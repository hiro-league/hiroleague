"""The limits on one turn of Hiro (the plan "Hiro Row 1 - Ground", phase 1).

- A turn that keeps calling tools ends at its cap of rounds (``chat.max_tool_rounds``) with one last answer, made
  without tools; it never goes silent.
- A turn still without its reply at its time limit (``chat.turn_time_limit_s``) is stopped: the person is told, and
  the conversation's saved history stays whole for the next turn. The time stops counting once the reply is out.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.logging_foundation.line import ATTRIBUTES
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.resolvers import ResolvedModel
from hirocli.runtime import agent_manager as am
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.events import GRAPH_REPLY_COMPLETED, GRAPH_RUN_FAILED
from hirocli.runtime.agent_graph.nodes.llm import LAST_ANSWER_FALLBACK
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import (
    FakeMemory,
    echo_tool,
    make_agent_services,
    make_inbound_envelope,
    run_graph,
)
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call


class RecordingChatModel(ScriptedChatModel):
    """The scripted model, keeping what each call was sent."""

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.__dict__.setdefault("sent", []).append(list(messages))
        return super()._generate(messages, stop, run_manager, **kwargs)


def _lines(caplog: pytest.LogCaptureFixture, logger: str, words: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == logger and words in r.getMessage()]


def _build(tmp_path: Path, model: ScriptedChatModel, *, tools: tuple = (echo_tool,), memory: Any = None,
           checkpointer: Any = None) -> tuple[Any, RecordingLedgerSink, Any]:
    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": memory is not None})
    sink = RecordingLedgerSink(tmp_path)
    services = make_agent_services(
        tmp_path, ledger_sink=sink, preferences=runtime, memory=memory, checkpointer=checkpointer
    )
    graph = ChatAgentGraph(services)
    compiled = graph.build(
        ChatGraphConfig(model=model, tools=list(tools), model_id="fake:model", system_prompt="You are Hiro.")
    )
    return compiled, sink, graph


def _state(tmp_path: Path, *, cap: int, text: str = "use the echo tool") -> dict[str, Any]:
    return {
        "inbound_id": "in-1",
        "chat_channel_id": 1,
        "thread_id": "t-1",
        "character_id": "hiro",
        "data_user_id": get_default_user_id(tmp_path),
        "model_id": "fake:model",
        "request_voice_reply": False,
        "voice_input_allowed": False,
        "tools_enabled": True,
        "tools_offered": ["echo_tool"],
        "knowledge_enabled": False,
        "max_tool_rounds": cap,
        "tool_rounds": 0,
        "inbound_envelope": make_inbound_envelope(text=text),
        "routing_metadata": {},
        "messages": [],
    }


# ---------------------------------------------------------------------------
# The cap on rounds of tools
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_turn_that_keeps_calling_tools_ends_at_the_cap_with_a_reply(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT.GRAPH")
    # The model asks for a tool every time, the last answer included: it is answered from what the turn has.
    model = RecordingChatModel(
        responses=[ai_tool_call("echo_tool", {"text": "1"}), ai_tool_call("echo_tool", {"text": "2"}),
                   AIMessage(content="Here is what I found.", tool_calls=[
                       {"name": "echo_tool", "args": {"text": "3"}, "id": "c3", "type": "tool_call"}])]
    )
    compiled, sink, _ = _build(tmp_path, model)

    result = await run_graph(compiled, _state(tmp_path, cap=2))

    assert result.final["reply_text"] == "Here is what I found."
    assert result.final["tool_rounds"] == 2
    # Two rounds of tools ran, then the last answer: three model calls, no third round of tools.
    assert sink.nodes().count("call_model") == 2 and sink.nodes().count("last_answer") == 1
    assert [n for n in sink.nodes() if n.startswith("tools/")] == ["tools/echo_tool", "tools/echo_tool"]
    # The last answer is stored with no tool call, so the next turn's history is whole.
    last = result.final["messages"][-1]
    assert isinstance(last, AIMessage) and not last.tool_calls
    # The model was told it may run no more tools; the note is not kept in the history.
    assert "no more tools can run now" in str(model.sent[-1][-1].content)
    assert not any("no more tools can run now" in str(m.content) for m in result.final["messages"])
    assert sink.decisions()["last_answer"][0] == "last_answer"
    line = _lines(caplog, "AGENT.GRAPH", "Turn reached its cap of 2 tool rounds")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert getattr(line[0], ATTRIBUTES)["cap"] == 2 and getattr(line[0], ATTRIBUTES)["rounds"] == 2


@pytest.mark.asyncio
async def test_a_last_answer_with_no_text_gives_the_person_words(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT.GRAPH")
    model = ScriptedChatModel(responses=[ai_tool_call("echo_tool", {"text": "x"})])  # always a tool call, no text
    compiled, _, _ = _build(tmp_path, model)

    result = await run_graph(compiled, _state(tmp_path, cap=1))

    assert result.final["reply_text"] == LAST_ANSWER_FALLBACK
    assert not result.final["messages"][-1].tool_calls
    line = _lines(caplog, "AGENT.GRAPH", "Last answer came back with no text")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert getattr(line[0], ATTRIBUTES)["asked_tools"] == ["echo_tool"]


@pytest.mark.asyncio
async def test_a_turn_under_the_cap_runs_as_before(tmp_path: Path) -> None:
    compiled, sink, _ = _build(
        tmp_path, ScriptedChatModel(responses=[ai_tool_call("echo_tool", {"text": "ping"}), ai_text("done")])
    )
    result = await run_graph(compiled, _state(tmp_path, cap=10))
    assert result.final["reply_text"] == "done"
    assert "last_answer" not in sink.nodes()


# ---------------------------------------------------------------------------
# The time limit
# ---------------------------------------------------------------------------


@tool
async def hanging_tool(text: str) -> str:
    """A tool whose system never answers (test)."""
    await asyncio.sleep(3600)
    return text


class SlowMemory(FakeMemory):
    """Memory whose write takes longer than the turn's time limit (the memory step runs after the reply)."""

    async def add(self, content: str, **kw: Any) -> Any:
        await asyncio.sleep(0.6)
        return await super().add(content, **{k: v for k, v in kw.items() if k != "rebuild_fts"})


class FakeSubscriber:
    """What the agent manager hands the graph's events to (the person's reply, the run's status)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def begin_run(self, inbound: Any, inbound_pk: int | None) -> None: ...

    def end_run(self, inbound_id: str) -> None: ...

    def tools_of(self, inbound_id: str) -> list[dict[str, Any]]:
        return []

    async def dispatch(self, msg: Any, event_name: str, payload: dict[str, Any]) -> None:
        self.events.append((event_name, payload))

    def payloads(self, name: str) -> list[dict[str, Any]]:
        return [p for n, p in self.events if n == name]


async def _dropped(_msg: Any) -> None:
    """An outbound queue that keeps nothing (a test that reads what is sent sets its own)."""


def _manager(tmp_path: Path, monkeypatch, compiled: Any, graph: Any, *, time_limit_s: float) -> tuple[Any, FakeSubscriber]:
    prefs = load_preferences(tmp_path)
    prefs.chat.turn_time_limit_s = time_limit_s  # under the field's floor, so the test runs in a moment
    prefs.chat.max_tool_rounds = 5
    subscriber = FakeSubscriber()
    ctx = SimpleNamespace(
        workspace_path=tmp_path, preferences=None, device_names=SimpleNamespace(resolve=lambda device_id: device_id)
    )
    mgr = am.AgentManager(ctx, SimpleNamespace(graph_subscriber=subscriber, enqueue_outbound=_dropped))
    mgr._graph = graph
    monkeypatch.setattr(mgr, "_current_preferences", lambda: prefs)
    monkeypatch.setattr(mgr, "_resolve_thread_character", lambda msg: ("t-1", 1, "hiro", get_default_user_id(tmp_path)))
    monkeypatch.setattr(mgr, "_load_character_for_channel", lambda cid: SimpleNamespace(ai_profiles=[], name="Hiro"))
    monkeypatch.setattr(mgr, "_get_or_compile", lambda entry, prompt: compiled)
    monkeypatch.setattr(am, "acting_for_turn", lambda *a: SimpleNamespace(owner=True, name="Owner", reach=lambda r: "all"))
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_llm", lambda *a, **k: ResolvedModel(
        model_id="fake:model", temperature=0.0, max_tokens=128))
    monkeypatch.setattr("hirocli.domain.character.effective_character_system_prompt", lambda ch: "You are Hiro.")
    return mgr, subscriber


def _inbound(text: str = "turn on the lights") -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id="in-1", channel="devices", direction="inbound", sender_id="u1"),
        content=[ContentItem(content_type="text", body=text)],
    )


def _unanswered_tool_calls(messages: list[Any]) -> list[str]:
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return [c["id"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls if c["id"] not in answered]


@pytest.mark.asyncio
async def test_a_turn_that_hangs_ends_at_the_time_limit_and_its_history_stays_whole(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT")
    saver = InMemorySaver()
    model = ScriptedChatModel(responses=[ai_tool_call("hanging_tool", {"text": "lights"}), ai_text("next turn's reply")])
    compiled, _, graph = _build(tmp_path, model, tools=(hanging_tool,), checkpointer=saver)
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=0.3)
    monkeypatch.setattr(am, "tools_offered", lambda *a: ["hanging_tool"])

    await mgr._handle_inner(_inbound(), inbound_pk=None)

    # The person reads that it took too long, and the run is marked failed with the time limit.
    replies = subscriber.payloads(GRAPH_REPLY_COMPLETED)
    assert [r["reply_text"] for r in replies] == [am.TIME_LIMIT_WORDS]
    assert replies[0]["reply_id"].startswith("reply-")
    assert subscriber.payloads(GRAPH_RUN_FAILED)[-1]["code"] == "time_limit"
    line = _lines(caplog, "AGENT", "Turn stopped at its time limit")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert getattr(line[0], ATTRIBUTES)["limit_s"] == 0.3
    # The saved history: the tool call the turn left has its result, then the words; nothing pending.
    state = await compiled.aget_state({"configurable": {"thread_id": "t-1"}})
    history = state.values["messages"]
    assert _unanswered_tool_calls(history) == []
    assert isinstance(history[-1], AIMessage) and history[-1].content == am.TIME_LIMIT_WORDS
    assert not state.next

    # The next turn on the same conversation reads the history and answers.
    subscriber.events.clear()
    monkeypatch.setattr(am, "tools_offered", lambda *a: [])
    # The lab (Sequoia on Intel, Dec 7, 2026): a slow machine's whole turn takes more than 0.3 s, so the next turn
    # gets room; only the first one is meant to hit the limit
    mgr._current_preferences().chat.turn_time_limit_s = 30
    await mgr._handle_inner(_inbound("and now?"), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["next turn's reply"]


@pytest.mark.asyncio
async def test_the_time_limit_stops_counting_once_the_reply_is_out(tmp_path: Path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT")
    # The memory step after the reply takes longer than the limit: it runs on, and the turn completes.
    memory = SlowMemory()
    compiled, _, graph = _build(tmp_path, ScriptedChatModel(responses=[ai_text("hello")]), tools=(),
                                memory=memory, checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=0.3)

    await mgr._handle_inner(_inbound("hi"), inbound_pk=None)

    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["hello"]
    assert not subscriber.payloads(GRAPH_RUN_FAILED)
    assert not _lines(caplog, "AGENT", "Turn stopped at its time limit")


def test_the_history_closing_after_a_time_limit() -> None:
    call = {"name": "lights", "args": {}, "id": "c1", "type": "tool_call"}
    # Stopped while a tool ran: its call gets a result, then the words.
    closing = am._time_limit_closing([HumanMessage("q"), AIMessage(content="", tool_calls=[call])])
    assert isinstance(closing[0], ToolMessage) and closing[0].tool_call_id == "c1"
    assert closing[0].content == am.TIME_LIMIT_TOOL_RESULT and closing[-1].content == am.TIME_LIMIT_WORDS
    # Stopped while the model answered (after the question, or after a round of tools): the words only.
    assert [m.content for m in am._time_limit_closing([HumanMessage("q")])] == [am.TIME_LIMIT_WORDS]
    assert len(am._time_limit_closing([ToolMessage("r", tool_call_id="c1")])) == 1
    # Stopped before the question reached the history: it already ends with a reply, so nothing is added.
    assert am._time_limit_closing([HumanMessage("q"), AIMessage("a")]) == []
    assert am._time_limit_closing([]) == []


@pytest.mark.asyncio
async def test_a_chat_turn_whose_profiles_are_at_their_limit_tells_the_person(tmp_path: Path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT")
    compiled, _, graph = _build(tmp_path, ScriptedChatModel(responses=[ai_text("never")]), tools=())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=5)
    sent: list[Any] = []

    async def enqueue(reply: Any) -> None:
        sent.append(reply)

    mgr._comm.enqueue_outbound = enqueue

    def all_at_their_limit(*a: Any, limits: Any = None, **k: Any) -> None:
        limits.passed_over.append("Main: its $1 for today is used (again after midnight)")
        return None

    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_llm", all_at_their_limit)

    await mgr._handle_inner(_inbound(), inbound_pk=None)

    assert [m.content[0].body for m in sent] == [
        "I can't answer right now: my AI limit is used (Main: its $1 for today is used (again after midnight))."
    ]
    assert subscriber.events == []  # the graph never ran: no paid call
    line = _lines(caplog, "AGENT", "Fallback reply enqueued")
    assert len(line) == 1 and line[0].levelno == logging.INFO
    assert getattr(line[0], ATTRIBUTES)["passed_over"] == ["Main: its $1 for today is used (again after midnight)"]
