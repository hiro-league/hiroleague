"""The limits on one turn of Hiro (the plan "Hiro Row 1 - Ground", phase 1).

- A turn that keeps calling tools ends at its cap of rounds (``chat.max_tool_rounds``) with one last answer, made
  without tools; it never goes silent.
- A turn still without its reply at its time limit (``chat.turn_time_limit_s``) is stopped: the person is told, and
  the conversation's saved history stays whole for the next turn. The time stops counting once the reply is out.
- A turn whose AI profile reaches its limit between rounds is stopped: the person reads which limit (Ground B).
- A turn stopped before its own reply went out keeps nothing of the skills it read; one cut off just as its reply went
  out keeps them (the harness plan, phase 1).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.logging_foundation.line import ATTRIBUTES
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from hirocli.domain import skill_uses
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.message_store import _sync_save
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.resolvers import ResolvedModel
from hirocli.runtime import agent_manager as am
from hirocli.runtime import loop_sentinel
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.events import GRAPH_REPLY_COMPLETED, GRAPH_RUN_COMPLETED, GRAPH_RUN_FAILED
from hirocli.runtime.agent_graph.nodes.llm import LAST_ANSWER_FALLBACK
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.services.ai_ask.gate import GateLimitReached
from hirocli.runtime.tests.graph_fakes import (
    FakeMemory,
    echo_tool,
    make_agent_services,
    make_inbound_envelope,
    run_graph,
)
from hirocli.runtime.running_work import RunningWork
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.rights import Acting
from hirocli.tools.skills import SkillReadTool
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call


class RecordingChatModel(ScriptedChatModel):
    """The scripted model, keeping what each call was sent."""

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.__dict__.setdefault("sent", []).append(list(messages))
        return super()._generate(messages, stop, run_manager, **kwargs)


def _lines(caplog: pytest.LogCaptureFixture, logger: str, words: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == logger and words in r.getMessage()]


def _build(tmp_path: Path, model: ScriptedChatModel, *, tools: tuple = (echo_tool,), memory: Any = None,
           checkpointer: Any = None, model_id: str = "fake:model") -> tuple[Any, RecordingLedgerSink, Any]:
    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": memory is not None})
    sink = RecordingLedgerSink(tmp_path)
    services = make_agent_services(
        tmp_path, ledger_sink=sink, preferences=runtime, memory=memory, checkpointer=checkpointer
    )
    graph = ChatAgentGraph(services)
    compiled = graph.build(
        ChatGraphConfig(model=model, tools=list(tools), model_id=model_id, system_prompt="You are Hiro.")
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


@pytest.mark.asyncio
async def test_every_round_of_a_claude_reply_is_sent_the_same_start_marked_to_be_kept(tmp_path: Path) -> None:
    model = RecordingChatModel(responses=[ai_tool_call("echo_tool", {"text": "1"}), ai_tool_call("echo_tool", {"text": "2"}),
                                          ai_text("Done.")])
    claude = "anthropic:claude-sonnet-5-6"
    compiled, _, _ = _build(tmp_path, model, model_id=claude)

    result = await run_graph(compiled, {**_state(tmp_path, cap=2), "model_id": claude})

    first, second, last = model.sent  # the last one is told no more tools can run
    character = [{"type": "text", "text": "You are Hiro.", "cache_control": {"type": "ephemeral", "ttl": "5m"}}]
    assert first[0].content == character
    assert second[:len(first)] == first and last[:len(second)] == second
    # The marks are the call's alone: the turn keeps its messages as they were written
    assert all(isinstance(m.content, str) for m in result.final["messages"])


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
    # The tool the last answer still asked for is named (Ground B): it was dropped, not run
    dropped = _lines(caplog, "AGENT.GRAPH", "Last answer still asked for echo_tool")
    assert len(dropped) == 1 and dropped[0].levelno == logging.WARNING
    assert getattr(dropped[0], ATTRIBUTES)["asked_tools"] == ["echo_tool"]


@pytest.mark.asyncio
async def test_each_call_of_a_turn_only_adds_to_what_the_one_before_was_sent(tmp_path: Path) -> None:
    """Claude 5.6 refuses a turn whose earlier messages changed since the model thought (a 400), so a round of tools
    is added after what was sent, the last answer's note included, and nothing before it moves."""
    thought = [{"type": "thinking", "thinking": "", "signature": "s1"}]
    first = ai_tool_call("echo_tool", {"text": "1"})
    model = RecordingChatModel(responses=[
        first.model_copy(update={"content": thought}), ai_tool_call("echo_tool", {"text": "2"}), ai_text("Done."),
    ])
    compiled, _, _ = _build(tmp_path, model)

    await run_graph(compiled, _state(tmp_path, cap=2))

    calls = [[(m.type, m.content) for m in sent] for sent in model.sent]
    assert len(calls) == 3
    for before, after in zip(calls, calls[1:], strict=False):
        assert after[: len(before)] == before and len(after) > len(before)
    # The thinking goes back exactly as it came
    assert ("ai", thought) in calls[1] and ("ai", thought) in calls[2]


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

    async def end_run(self, inbound_id: str) -> None: ...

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
        workspace_path=tmp_path, running_work=RunningWork(), preferences=None,
        device_names=SimpleNamespace(resolve=lambda device_id: device_id),
    )
    mgr = am.AgentManager(ctx, SimpleNamespace(graph_subscriber=subscriber, enqueue_outbound=_dropped))
    mgr._graph = graph
    mgr._checkpointer = getattr(compiled, "checkpointer", None)  # each turn's copy is removed when it ends
    monkeypatch.setattr(mgr, "_current_preferences", lambda: prefs)
    monkeypatch.setattr(mgr, "_resolve_thread_character", lambda msg: ("t-1", 1, "hiro", get_default_user_id(tmp_path)))
    monkeypatch.setattr(mgr, "_load_character_for_channel", lambda cid: SimpleNamespace(ai_profiles=[], name="Hiro", emotions_enabled=False))
    monkeypatch.setattr(mgr, "_get_or_compile", lambda entry, prompt: compiled)
    monkeypatch.setattr(am, "acting_for_turn", lambda *a: SimpleNamespace(
        owner=True, name="Owner", workspace_path=tmp_path, reach=lambda r: "all"))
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
    # Hiro's copy of the turn is removed with it (Ground B, phase 8): the next turn reads its history from the chat
    assert await saver.aget_tuple({"configurable": {"thread_id": am.turn_copy_id("in-1")}}) is None

    # The next turn on the same conversation answers.
    subscriber.events.clear()
    monkeypatch.setattr(am, "tools_offered", lambda *a: [])
    # The lab (Sequoia on Intel, Dec 7, 2026): a slow machine's whole turn takes more than 0.3 s, so the next turn
    # gets room; only the first one is meant to hit the limit
    mgr._current_preferences().chat.turn_time_limit_s = 30
    await mgr._handle_inner(_inbound("and now?"), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["next turn's reply"]


class LimitedAfterOneRound(ScriptedChatModel):
    """A model whose AI profile reaches its limit after its first round: the gate refuses the next one."""

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        rounds = self.__dict__.setdefault("rounds", [])
        rounds.append(1)
        if len(rounds) > 1:
            raise GateLimitReached("The AI limit is used — Main: its $1 for today is used (again after midnight)",
                                   "Main: its $1 for today is used (again after midnight)")
        return super()._generate(messages, stop, run_manager, **kwargs)


@pytest.mark.asyncio
async def test_a_turn_whose_profile_reaches_its_limit_between_rounds_stops_with_the_limits_words(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT")
    model = LimitedAfterOneRound(responses=[ai_tool_call("echo_tool", {"text": "lights"}), ai_text("never")])
    compiled, _, graph = _build(tmp_path, model)
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)
    monkeypatch.setattr(am, "tools_offered", lambda *a: ["echo_tool"])

    await mgr._handle_inner(_inbound(), inbound_pk=None)

    words = "I can't answer right now: my AI limit is used (Main: its $1 for today is used (again after midnight))."
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == [words]
    assert subscriber.payloads(GRAPH_RUN_FAILED)[-1]["code"] == "ai_limit"
    line = _lines(caplog, "AGENT", "Turn stopped at the AI limit")
    assert len(line) == 1 and line[0].levelno == logging.WARNING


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


def _reading_a_skill(tmp_path: Path, monkeypatch, *then: Any, time_limit_s: float = 30) -> tuple[Any, FakeSubscriber]:
    """A turn's parts where Hiro reads About you first, then does what ``then`` says; its message is in the chat."""
    model = ScriptedChatModel(responses=[ai_tool_call("skill_read", {"skill": "About you"}), *then])
    compiled, _, graph = _build(tmp_path, model, tools=(to_langchain(SkillReadTool()), hanging_tool),
                                memory=FakeMemory())  # the skills follow memory's own setting
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=time_limit_s)
    monkeypatch.setattr(am, "tools_offered", lambda *a: ["skill_read", "hanging_tool"])
    user_id = get_default_user_id(tmp_path)
    monkeypatch.setattr(am, "acting_for_turn", lambda *a: Acting(
        person_id="p-owner", name="Owner", user_id=user_id, owner=True, workspace_path=tmp_path))
    _sync_save(tmp_path, external_id="in-1", channel_id=1, user_id=user_id, sender_type="user", sender_id="u1",
               content_type="text", body="hello", metadata=None, created_at="2026-12-10T18:00:00+00:00")
    return mgr, subscriber


def _skills_kept(tmp_path: Path) -> list[tuple[str, str]]:
    return [(u.skill, u.read_at) for u in skill_uses.open_in(tmp_path, 1)]


@pytest.mark.asyncio
async def test_a_reply_that_never_went_out_keeps_nothing_of_the_skills_it_read(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="SKILLS")
    mgr, subscriber = _reading_a_skill(tmp_path, monkeypatch, ai_tool_call("hanging_tool", {"text": "x"}),
                                       time_limit_s=1.5)
    await mgr._handle_inner(_inbound(), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == [am.TIME_LIMIT_WORDS]
    assert _lines(caplog, "SKILLS", "Hiro read About you")
    assert _skills_kept(tmp_path) == []


@pytest.mark.asyncio
async def test_a_reply_that_went_out_keeps_the_skills_it_read(tmp_path: Path, monkeypatch) -> None:
    mgr, subscriber = _reading_a_skill(tmp_path, monkeypatch, ai_text("So, what do you do?"))
    await mgr._handle_inner(_inbound(), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["So, what do you do?"]
    assert _skills_kept(tmp_path) == [("about_you", "in-1")]


@pytest.mark.asyncio
async def test_a_skill_switched_off_while_hiro_wrote_is_in_no_use_after_the_reply(tmp_path: Path, monkeypatch) -> None:
    mgr, subscriber = _reading_a_skill(tmp_path, monkeypatch, ai_text("So, what do you do?"))
    send = subscriber.dispatch

    async def switched_off_then_sent(msg: Any, event_name: str, payload: dict[str, Any]) -> None:
        if event_name == GRAPH_REPLY_COMPLETED:
            await asyncio.to_thread(WorkspacePreferencesRuntime(tmp_path).update_many,
                                    {"chat.skills_off": ["about_you"]})
        await send(msg, event_name, payload)

    monkeypatch.setattr(subscriber, "dispatch", switched_off_then_sent)
    await mgr._handle_inner(_inbound(), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["So, what do you do?"]
    assert _skills_kept(tmp_path) == []


@pytest.mark.asyncio
async def test_a_turn_cut_off_just_as_its_reply_went_out_keeps_the_skills_it_read(tmp_path: Path, monkeypatch) -> None:
    mgr, subscriber = _reading_a_skill(tmp_path, monkeypatch, ai_text("So, what do you do?"))
    send = subscriber.dispatch

    async def sent_then_stopped(msg: Any, event_name: str, payload: dict[str, Any]) -> None:
        await send(msg, event_name, payload)
        if event_name == GRAPH_REPLY_COMPLETED:
            raise asyncio.CancelledError

    monkeypatch.setattr(subscriber, "dispatch", sent_then_stopped)
    with contextlib.suppress(asyncio.CancelledError):
        await mgr._handle_inner(_inbound(), inbound_pk=None)
    assert _skills_kept(tmp_path) == [("about_you", "in-1")]


async def _voice_never_ends(*_a: Any, **_k: Any) -> Any:
    await asyncio.sleep(3600)


@pytest.mark.asyncio
async def test_a_slow_voice_reply_runs_after_the_time_limit_and_stops_at_the_after_reply_limit(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    # Ground B: the voice runs after the reply, outside the turn's limit, but its conversation waits no longer than
    # the after-reply limit; the text reply stands and the turn ends completed.
    caplog.set_level(logging.DEBUG, logger="AGENT")
    from hirocli.domain.preferences import VoiceProfile
    from hirocli.runtime.agent_graph.nodes.tts import TTSNodes

    voice = SimpleNamespace(profile=VoiceProfile(label="Voice", model="google:gemini-3.8-flash-tts", voice="kore"),
                            profile_id="voice-1")
    monkeypatch.setattr(TTSNodes, "_voice_for", lambda self, character_id: voice)
    monkeypatch.setattr("hirocli.services.voice.engine.synthesize", _voice_never_ends)
    compiled, _, graph = _build(tmp_path, ScriptedChatModel(responses=[ai_text("hello"), ai_text("again")]), tools=(),
                                checkpointer=InMemorySaver())
    # The lab's slow Windows 10 machine took longer than 0.4 s to reach the text reply, and the time limit's notice
    # came where "hello" was expected: the limit leaves the reply room, and the voice's wait is its share of it
    time_limit_s = 3.0
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=time_limit_s)
    asks_voice = _inbound("hi")
    mgr._current_preferences().voice.replies_with = "voice"

    started = asyncio.get_running_loop().time()
    await mgr._handle_inner(asks_voice, inbound_pk=None)
    took = asyncio.get_running_loop().time() - started

    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["hello"]
    assert not subscriber.payloads(GRAPH_RUN_FAILED)
    assert [p["reply_id"] for p in subscriber.payloads(GRAPH_RUN_COMPLETED)] == [
        subscriber.payloads(GRAPH_REPLY_COMPLETED)[0]["reply_id"]]
    assert took < time_limit_s * (1 + am.AFTER_REPLY_SHARE) + 1.0  # the voice's hour never held the conversation
    line = _lines(caplog, "AGENT", "Voice reply dropped at the after-reply limit")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert not _lines(caplog, "AGENT", "Turn stopped at its time limit")

    # The cut turn's copy is removed, so its voice step never runs again before the next message
    assert (await compiled.aget_state({"configurable": {"thread_id": am.turn_copy_id("in-1")}})).next == ()
    subscriber.events.clear()
    await mgr._handle_inner(_inbound("and now?"), inbound_pk=None)
    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["again"]


class HangingModel(ScriptedChatModel):
    """A provider that never answers (its own timeout is minutes away)."""

    async def _agenerate(self, *a: Any, **k: Any) -> Any:
        await asyncio.sleep(3600)


class FailingModel(ScriptedChatModel):
    async def _agenerate(self, *a: Any, **k: Any) -> Any:
        raise ConnectionError("provider down")


def _backups(*models: Any) -> Any:
    from hirocli.services.ai_ask.backups import Try, WithBackups

    return WithBackups([Try(f"p{i}", f"Profile {i}", f"fake:m{i}", "api", None, m) for i, m in enumerate(models)])


@pytest.mark.asyncio
async def test_a_turn_whose_first_model_hangs_is_answered_by_the_backup_inside_the_limit(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    # Ground B: one slow provider waited out its own timeout and retries, and the person read "took too long"
    caplog.set_level(logging.DEBUG, logger="AGENT")
    model = _backups(HangingModel(responses=[ai_text("never")]), ScriptedChatModel(responses=[ai_text("from the backup")]))
    compiled, sink, graph = _build(tmp_path, model, tools=(), checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=1.0)

    await mgr._handle_inner(_inbound("hi"), inbound_pk=None)

    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["from the backup"]
    assert not subscriber.payloads(GRAPH_RUN_FAILED)
    assert not _lines(caplog, "AGENT", "Turn stopped at its time limit")
    assert (sink.row("call_model") or {}).get("model") == "fake:m1"  # Graph Runs names the model that answered


@pytest.mark.asyncio
async def test_a_turn_whose_every_model_fails_tells_the_person_at_once(tmp_path: Path, monkeypatch) -> None:
    model = _backups(FailingModel(responses=[ai_text("x")]), FailingModel(responses=[ai_text("x")]))
    compiled, _, graph = _build(tmp_path, model, tools=(), checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)

    started = asyncio.get_running_loop().time()
    await mgr._handle_inner(_inbound("hi"), inbound_pk=None)

    assert asyncio.get_running_loop().time() - started < 5  # no hang toward the 30 s limit
    failed = subscriber.payloads(GRAPH_RUN_FAILED)
    assert failed and failed[-1]["code"] != "time_limit"


class CountingTool:
    """A tool that never answers, counting its runs (a turn cut during it must not run it again)."""

    def __init__(self) -> None:
        self.runs = 0
        self.started = asyncio.Event()

        @tool
        async def lights(room: str) -> str:
            """Turn on a room's lights (test)."""
            self.runs += 1
            self.started.set()
            await asyncio.sleep(3600)
            return room

        self.tool = lights


@pytest.mark.asyncio
async def test_a_turn_cut_during_a_tool_call_leaves_the_next_turn_whole(tmp_path: Path, monkeypatch, caplog) -> None:
    # Ground B: a stop or a crash during a tool round left the call with no result, and its step pending: providers
    # refused the next turns, and LangGraph ran the cut tool again before the next message.
    caplog.set_level(logging.DEBUG, logger="AGENT")
    lights = CountingTool()
    model = RecordingChatModel(responses=[ai_tool_call("lights", {"room": "hall"}), ai_text("the lights may be on")])
    compiled, _, graph = _build(tmp_path, model, tools=(lights.tool,), checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)
    monkeypatch.setattr(am, "tools_offered", lambda *a: ["lights"])

    # The core stops while the tool runs: the turn's task is cancelled, nothing closes the history
    turn = asyncio.create_task(mgr._handle_inner(_inbound(), inbound_pk=None))
    await lights.started.wait()
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    # The turn's end removed its copy, after noting the cut call for the next turn's history (chat_history.py)
    assert (await compiled.aget_state({"configurable": {"thread_id": am.turn_copy_id("in-1")}})).next == ()
    line = _lines(caplog, "AGENT", "tool call(s) cut off")
    assert len(line) == 1 and line[0].levelno == logging.WARNING
    assert getattr(line[0], ATTRIBUTES)["tools"] == ["lights"]

    subscriber.events.clear()
    await mgr._handle_inner(_inbound("and now?"), inbound_pk=None)

    assert [r["reply_text"] for r in subscriber.payloads(GRAPH_REPLY_COMPLETED)] == ["the lights may be on"]
    assert lights.runs == 1  # never run again


def test_a_reply_late_inside_the_limit_writes_a_warning(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT")
    ctx = SimpleNamespace(workspace_path=tmp_path, running_work=RunningWork(), preferences=None, device_names=SimpleNamespace(resolve=lambda d: d))
    mgr = am.AgentManager(ctx, SimpleNamespace(graph_subscriber=FakeSubscriber(), enqueue_outbound=_dropped))
    limit_ms = 120_000
    mgr._warn_if_slow(_inbound(), "Owner", int(limit_ms * am.SLOW_REPLY_SHARE) - 1, 120)
    assert not _lines(caplog, "AGENT", "Reply was slow")
    mgr._warn_if_slow(_inbound(), "Owner", int(limit_ms * am.SLOW_REPLY_SHARE) + 500, 120)
    (line,) = _lines(caplog, "AGENT", "Reply was slow")
    assert line.levelno == logging.WARNING
    assert getattr(line, ATTRIBUTES)["elapsed_ms"] == int(limit_ms * am.SLOW_REPLY_SHARE) + 500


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


# ---------------------------------------------------------------------------
# Under load (Ground B's stress cases)
# ---------------------------------------------------------------------------


class EchoingModel(ScriptedChatModel):
    """Answers each conversation with its own words; slow for a message that says "slow" (a provider slow for one
    conversation)."""

    async def _agenerate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        # The person's words alone: the message holds the reply's form too, and an echo of that would be read as one
        asked = next(str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage))
        asked = asked.split("## Last User Message\n\n")[-1].split("\n\n## ")[0]
        if "slow" in asked:
            await asyncio.sleep(3)
        return ChatResult(generations=[ChatGeneration(message=ai_text(f"re: {asked}"))])


def _inbound_as(msg_id: str, text: str) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id=f"u-{msg_id}"),
        content=[ContentItem(content_type="text", body=text)],
    )


@pytest.mark.asyncio
async def test_many_conversations_at_once_dont_wait_for_one_slow_provider_and_the_loop_never_stalls(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="RUNTIME.LOOP")
    compiled, _, graph = _build(tmp_path, EchoingModel(responses=[ai_text("x")]), tools=(), memory=FakeMemory(),
                                checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)
    user = get_default_user_id(tmp_path)
    # Each message its own conversation: its own thread and channel
    monkeypatch.setattr(mgr, "_resolve_thread_character",
                        lambda msg: (f"t-{msg.routing.id}", int(msg.routing.id.removeprefix("in-")), "hiro", user))
    loop = asyncio.get_running_loop()
    replied_at: dict[str, float] = {}
    keep = subscriber.dispatch

    async def dispatch(msg: Any, event_name: str, payload: dict[str, Any]) -> None:
        if event_name == GRAPH_REPLY_COMPLETED:
            replied_at[msg.routing.id] = loop.time()
        await keep(msg, event_name, payload)

    subscriber.dispatch = dispatch  # type: ignore[method-assign]
    sentinel = asyncio.create_task(loop_sentinel.run_loop_stall_sentinel(warn_s=0.5, every_s=0.05, sample_s=0.1))
    messages = [_inbound_as(f"in-{i}", "slow please" if i == 1 else f"conversation {i}") for i in range(1, 13)]

    await asyncio.gather(*(mgr._handle_inner(m, inbound_pk=None) for m in messages))
    sentinel.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await sentinel

    assert sorted(replied_at) == sorted(m.routing.id for m in messages)
    fast = max(t for msg_id, t in replied_at.items() if msg_id != "in-1")
    assert fast < replied_at["in-1"] - 1.5  # every other conversation answered long before the slow one
    replies = [p["reply_text"] for p in subscriber.payloads(GRAPH_REPLY_COMPLETED)]
    assert all(any(f"conversation {i}" in r for r in replies) for i in range(2, 13))  # each its own reply
    stalls = [r.getMessage() for r in caplog.records if r.name == "RUNTIME.LOOP" and r.levelno == logging.WARNING]
    assert not [s for s in stalls if "agent_" in s or "memory" in s]  # nothing in the turn's or memory's code held it
