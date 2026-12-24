"""Characterization net for ``ChatAgentGraph`` (docs §5.2).

Black-box tests over the *compiled* chat graph: drive a canned inbound through fakes and assert
the observable contract — ordered ``GRAPH_*`` events, final state, and the ledger rows each node
flushes. These are intentionally **internals-agnostic**: they pin behavior so the agent-graph
refactor (``docs/agent-graph-refactor-design.md``) can move code underneath them. A diff that
turns one of these red is a regression, not a refactor.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.events import (
    GRAPH_REACTION_COMPLETED,
    GRAPH_ERROR,
    GRAPH_INGEST_COMPLETED,
    GRAPH_LLM_USAGE,
    GRAPH_MEMORY_STORED,
    GRAPH_REPLY_COMPLETED,
    GRAPH_RUN_COMPLETED,
    GRAPH_STT_COMPLETED,
    GRAPH_TOOL_COMPLETED,
)
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import (
    FakeKnowledgeSubgraph,
    FakeMemory,
    FakeSTT,
    echo_tool,
    make_agent_services,
    make_inbound_envelope,
    run_graph,
)
from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call


def _build_chat(
    tmp_path: Path,
    *,
    responses: list[Any],
    tools: tuple = (),
    memory: FakeMemory | None = None,
    knowledge_subgraph: Any = None,
    stt: Any = None,
    prefs_overrides: dict[str, Any] | None = None,
) -> tuple[Any, RecordingLedgerSink, WorkspacePreferencesRuntime]:
    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": True, **(prefs_overrides or {})})
    sink = RecordingLedgerSink(tmp_path)
    services = make_agent_services(
        tmp_path,
        ledger_sink=sink,
        preferences=runtime,
        stt=stt,
        memory=memory,
        knowledge_subgraph=knowledge_subgraph,
    )
    graph = ChatAgentGraph(services)
    compiled = graph.build(
        ChatGraphConfig(
            model=ScriptedChatModel(responses=responses),
            tools=list(tools),
            model_id="fake:model",
            system_prompt="You are Hiro.",
            temperature=0.5,
            max_tokens=128,
            thinking=None,
        )
    )
    return compiled, sink, runtime


def _state(tmp_path: Path, envelope: dict[str, Any], **over: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "inbound_id": "in-1",
        "chat_channel_id": 1,
        "thread_id": "t-1",
        "character_id": "hiro",
        "data_user_id": get_default_user_id(tmp_path),
        "model_id": "fake:model",
        "request_voice_reply": False,
        "voice_input_allowed": True,
        "tools_enabled": True,
        # The tools the turn offers the model: its person may use them (Permissions phase 4)
        "tools_offered": ["echo_tool"],
        "knowledge_enabled": True,
        "inbound_envelope": envelope,
        "routing_metadata": {},
        "messages": [],
    }
    state.update(over)
    return state


# ---------------------------------------------------------------------------
# Scenario 1 — text only, memory on, no tools, no knowledge
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_text_only_turn_contract(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path, responses=[ai_text("final reply")], memory=FakeMemory()
    )
    env = make_inbound_envelope(text="hello there")
    result = await run_graph(compiled, _state(tmp_path, env))

    # Events. The reply path (…→ reply.completed → run.completed) and the memory write
    # (memory.stored) fan out from memory_out and run in PARALLEL, so memory.stored and
    # run.completed are unordered relative to each other — assert the stable prefix, then
    # that both terminal events are present. No GRAPH_MEMORY_RETRIEVED: the P2 recall node
    # runs the agentic loop, which needs a chat model; this harness configures none, so
    # recall bails ("no_model") and emits no retrieval event. (Recall behavior:
    # test_retrieval_agent + test_agent_graph_preferences.)
    # The reaction's event (here: why there is none) runs beside the reply too, so it is left out of the order.
    events = [e for e in result.event_names() if e != GRAPH_REACTION_COMPLETED]
    assert events[:3] == [GRAPH_INGEST_COMPLETED, GRAPH_LLM_USAGE, GRAPH_REPLY_COMPLETED]
    assert set(events[3:]) == {GRAPH_MEMORY_STORED, GRAPH_RUN_COMPLETED}
    # Final state — reply produced; context never leaked into durable history.
    assert result.final["reply_text"] == "final reply"
    assert result.final.get("reply_id", "").startswith("reply-")
    history = " ".join(str(getattr(m, "content", "")) for m in result.final.get("messages", []))
    assert "## Instructions" not in history and "Memories retrieved" not in history
    # Ledger — the @graph_logged nodes flushed with the expected decisions.
    nodes = set(sink.nodes())
    assert {
        "memory_recall", "compose_context", "call_model", "memory_out", "memory_ingest", "finalize"
    } <= nodes
    decisions = sink.decisions()
    assert decisions["call_model"][0] == "text_reply"
    # Ingest moved to its own parallel node — memory_out no longer stores.
    assert decisions["memory_ingest"][0] == "stored"
    assert decisions["finalize"][0] == "completed"
    assert sink.has_usage("call_model")


# ---------------------------------------------------------------------------
# Scenario 2 — tools loop
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tools_loop_contract(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path,
        responses=[ai_tool_call("echo_tool", {"text": "ping"}), ai_text("final reply")],
        tools=(echo_tool,),
        memory=FakeMemory(),
    )
    env = make_inbound_envelope(text="use the echo tool")
    result = await run_graph(compiled, _state(tmp_path, env))

    names = result.event_names()
    assert GRAPH_TOOL_COMPLETED in names
    # Two model invocations: the tool-call turn + the final text turn.
    assert names.count(GRAPH_LLM_USAGE) == 2
    assert result.final["reply_text"] == "final reply"
    tool_payload = result.event_payload(GRAPH_TOOL_COMPLETED)
    assert tool_payload is not None
    assert tool_payload["tool_name"] == "echo_tool"
    assert tool_payload["status"] == "completed"
    # The tool child row is recorded under the tools node.
    assert "tools/echo_tool" in sink.nodes()


# ---------------------------------------------------------------------------
# Scenario 3 — audio with successful STT
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audio_stt_success_contract(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path, responses=[ai_text("got your voice note")], memory=FakeMemory(), stt=FakeSTT()
    )
    env = make_inbound_envelope(audio="AAAA")
    result = await run_graph(compiled, _state(tmp_path, env))

    names = result.event_names()
    assert names[0] == GRAPH_INGEST_COMPLETED
    assert GRAPH_STT_COMPLETED in names
    assert result.final["reply_text"] == "got your voice note"
    # gather composed user_text from the transcript and cleared the audio bytes from state.
    assert result.final.get("user_text") == "hello from audio"
    assert result.final.get("audio_items") == []
    assert "stt" in sink.nodes()


# ---------------------------------------------------------------------------
# Scenario 4 — audio-only, STT fails → media_failed short-circuit (no LLM)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audio_stt_failure_short_circuits_llm(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path,
        responses=[ai_text("should never be used")],
        memory=FakeMemory(),
        stt=FakeSTT(mode="fail"),
    )
    env = make_inbound_envelope(audio="AAAA")
    result = await run_graph(compiled, _state(tmp_path, env))

    names = result.event_names()
    assert GRAPH_ERROR in names
    assert GRAPH_REPLY_COMPLETED in names
    assert GRAPH_RUN_COMPLETED in names
    # The whole point of the gate: the LLM is never invoked on an empty turn.
    assert GRAPH_LLM_USAGE not in names
    assert result.final["reply_text"].startswith("Sorry")
    assert "media_failed" in sink.nodes()
    assert "call_model" not in sink.nodes()


# ---------------------------------------------------------------------------
# Scenario 5 — knowledge branch on (with citations)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_knowledge_branch_on_attaches_sources(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path,
        responses=[ai_text("answer with knowledge")],
        memory=FakeMemory(),
        knowledge_subgraph=FakeKnowledgeSubgraph(),
        prefs_overrides={"chat.cite_sources": True},
    )
    env = make_inbound_envelope(text="what is hiro?")
    result = await run_graph(compiled, _state(tmp_path, env))

    assert result.final["reply_text"] == "answer with knowledge"
    # knowledge_retrieve ran in parallel with memory_recall and retrieved a source.
    assert "knowledge_retrieve" in sink.nodes()
    assert sink.decisions()["knowledge_retrieve"][0] == "retrieved"
    reply_payload = result.event_payload(GRAPH_REPLY_COMPLETED)
    assert reply_payload is not None
    assert len(reply_payload.get("knowledge_sources") or []) == 1


# ---------------------------------------------------------------------------
# Scenario 6 — knowledge wired but per-message toggle off
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_knowledge_toggle_off_skips_branch(tmp_path: Path) -> None:
    compiled, sink, _ = _build_chat(
        tmp_path,
        responses=[ai_text("answer without knowledge")],
        memory=FakeMemory(),
        knowledge_subgraph=FakeKnowledgeSubgraph(),
    )
    env = make_inbound_envelope(text="just chatting")
    result = await run_graph(compiled, _state(tmp_path, env, knowledge_enabled=False))

    assert result.final["reply_text"] == "answer without knowledge"
    assert "knowledge_retrieve" not in sink.nodes()
    assert "memory_recall" in sink.nodes()


# ---------------------------------------------------------------------------
# An empty answer is asked again in the same turn (the live reply speed's fix list, 15)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", ["", '{"reply": "", "feeling": "happy", "strength": 0.5}'])
async def test_an_empty_answer_is_asked_again_and_the_person_gets_the_reply(tmp_path: Path, empty: str) -> None:
    from hirocli.runtime.agent_graph.events import GRAPH_ERROR, GRAPH_LLM_TRYING_AGAIN

    compiled, sink, _ = _build_chat(tmp_path, responses=[ai_text(empty), ai_text("Here I am.")], memory=FakeMemory())
    result = await run_graph(compiled, _state(tmp_path, make_inbound_envelope(text="hi"), feelings=True))
    assert result.final["reply_text"] == "Here I am."
    names = result.event_names()
    assert GRAPH_ERROR not in names and names.count(GRAPH_LLM_USAGE) == 2  # both answers were paid for
    assert names.count(GRAPH_LLM_TRYING_AGAIN) == 1
    assert sink.nodes().count("empty_answer") == 1
    assert [m.content for m in result.final["messages"] if m.type == "ai"] == ["Here I am."]  # none kept in the history


@pytest.mark.asyncio
async def test_only_when_every_answer_is_empty_does_the_turn_say_it_couldnt(tmp_path: Path) -> None:
    from hirocli.runtime.agent_graph.events import GRAPH_ERROR

    form = '{"reply": "", "feeling": "happy", "strength": 0.5}'
    compiled, _sink, _ = _build_chat(tmp_path, responses=[ai_text(form)], memory=FakeMemory())
    result = await run_graph(compiled, _state(tmp_path, make_inbound_envelope(text="hi"), feelings=True))
    # The subscriber turns this into the fixed words; the empty form never reaches the person as text
    assert result.event_payload(GRAPH_ERROR)["error"] == "empty_reply" and not result.final.get("reply_text")


# ---------------------------------------------------------------------------
# The reaction (Hiro Row 1 - Body, phase 10): a branch of the same turn, beside the reply
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_reaction_is_picked_beside_the_turn_and_handed_on(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.runtime.agent_graph.events import GRAPH_REACTION_COMPLETED
    from hirocli.services.feelings import picker

    asked: list[tuple[str, bool, bool]] = []

    async def pick_reaction(workspace_path: Path, prefs: Any, words: str, context: Any = None, *,
                            feeling: bool = True, action: bool = True) -> picker.Picked:
        asked.append((words, feeling, action))
        return picker.Picked({"feeling": "heartbroken", "strength": 1.0, "by": "model"})

    monkeypatch.setattr(picker, "pick_reaction", pick_reaction)
    compiled, sink, _ = _build_chat(tmp_path, responses=[ai_text("I'm so sorry.")], memory=FakeMemory(),
                                    prefs_overrides={"feelings.react_action": False})
    result = await run_graph(compiled, _state(tmp_path, make_inbound_envelope(text="My cat died."), reacts=True))

    assert asked == [("My cat died.", True, False)]  # the action's switch is off: not asked
    handed = result.event_payload(GRAPH_REACTION_COMPLETED)
    assert handed["reaction"]["feeling"] == "heartbroken"
    assert handed["not_shown"] == {"action": {"why": "off"}}
    assert result.final["reply_text"] == "I'm so sorry."  # the reply goes as it does without one
    assert sink.decisions()["react"][0] == "reacted"


@pytest.mark.asyncio
async def test_the_recall_and_the_reply_never_wait_for_the_reaction(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    # The recall starts one step after the reaction's: awaited in its step, the pick held it back. Here the pick ends
    # only once the whole reply is made, which hung the turn on the old code
    from hirocli.runtime.agent_graph.after_turn import after_turn, hand_on
    from hirocli.runtime.agent_graph.events import GRAPH_REACTION_COMPLETED
    from hirocli.services.feelings import picker

    replied = asyncio.Event()

    async def pick_reaction(*_: Any, **__: Any) -> picker.Picked:
        await replied.wait()
        return picker.Picked({"feeling": "heartbroken", "strength": 1.0, "by": "model"})

    monkeypatch.setattr(picker, "pick_reaction", pick_reaction)
    compiled, sink, _ = _build_chat(tmp_path, responses=[ai_text("I'm so sorry.")], memory=FakeMemory())
    pending: list[asyncio.Task[Any]] = []
    handed: list[tuple[str, dict[str, Any]]] = []

    async def on(event: str, payload: dict[str, Any]) -> None:
        handed.append((event, payload))

    tokens = after_turn.set(pending), hand_on.set(on)
    try:
        result = await asyncio.wait_for(
            run_graph(compiled, _state(tmp_path, make_inbound_envelope(text="My cat died."), reacts=True)), 20)
    finally:
        after_turn.reset(tokens[0])
        hand_on.reset(tokens[1])
    assert result.final["reply_text"] == "I'm so sorry." and "memory_recall" in sink.nodes()
    assert handed == [] and "react" not in sink.nodes()

    replied.set()
    await asyncio.gather(*pending)
    [(event, payload)] = handed
    assert event == GRAPH_REACTION_COMPLETED and payload["reaction"]["feeling"] == "heartbroken"
    assert sink.decisions()["react"][0] == "reacted"  # its row is written once it is picked


@pytest.mark.asyncio
@pytest.mark.parametrize("text, reacts, switches, why", [
    ("hi", False, {"feelings.react_feeling": False, "feelings.react_action": False}, "off"),
    ("hi", False, {}, "character_off"),  # a switch is on, so it is the character's feelings that are off
    ("", True, {}, "no_words"),
])
async def test_no_reaction_is_asked_for_and_the_message_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 text: str, reacts: bool, switches: dict[str, Any],
                                                                 why: str) -> None:
    from hirocli.runtime.agent_graph.events import GRAPH_REACTION_COMPLETED
    from hirocli.services.feelings import picker

    async def pick_reaction(*_: Any, **__: Any) -> None:
        raise AssertionError("asked with the reaction off")

    monkeypatch.setattr(picker, "pick_reaction", pick_reaction)
    compiled, sink, _ = _build_chat(tmp_path, responses=[ai_text("Hello!")], memory=FakeMemory(),
                                    prefs_overrides=switches)
    result = await run_graph(compiled, _state(tmp_path, make_inbound_envelope(text=text), reacts=reacts))
    handed = result.event_payload(GRAPH_REACTION_COMPLETED)
    assert handed["reaction"] is None
    assert handed["not_shown"] == {"feeling": {"why": why}, "action": {"why": why}}
    assert sink.decisions()["react"][0] == "skipped"
