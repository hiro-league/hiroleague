"""Hiro's history keeps whole exchanges, and only what the person sees counts toward its window.

The case behind it: two exchanges, then "who is home?" answered with three tool calls in a row.
With the window at its default of 6, the old trim counted the tool calls and results, cut the
turn's own question off, and left the history empty.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call
from hirocli.domain.data_store import ensure_data_db
from hirocli.runtime.agent_graph import ChatAgentGraph, ChatGraphConfig
from hirocli.runtime.agent_graph.nodes.call_model_support import retire_live_results, stale_note
from hirocli.runtime.agent_graph.nodes.context import _trim_chat_history
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import echo_tool, make_agent_services, make_inbound_envelope, run_graph
from hirocli.runtime.tests.state_contract_helpers import turn_state


def _exchange(question: str, answer: str) -> list:
    return [HumanMessage(question), AIMessage(answer)]


def _tool_step(call_id: str, name: str, result: str) -> list:
    call = AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": {}}])
    return [call, ToolMessage(content=result, tool_call_id=call_id, name=name)]


def _who_is_home() -> list:
    return [
        HumanMessage("Who is home?"),
        *_tool_step("c1", "extension_state", "Maro: away"),
        *_tool_step("c2", "people_list", "Michel, Maro"),
        *_tool_step("c3", "extension_state", "Michel: home"),
        AIMessage("Only Michel."),
    ]


def test_a_turn_with_several_tool_calls_keeps_the_earlier_exchanges() -> None:
    messages = [*_exchange("Hi", "Hello!"), *_exchange("What's 8 x 7?", "56."), *_who_is_home()]
    assert _trim_chat_history(messages, limit=6) == messages


def test_parallel_tool_calls_stay_with_their_exchange() -> None:
    parallel = [
        HumanMessage("Lights and doors?"),
        AIMessage(
            content="",
            tool_calls=[
                {"id": "p1", "name": "lights", "args": {}},
                {"id": "p2", "name": "doors", "args": {}},
            ],
        ),
        ToolMessage(content="all off", tool_call_id="p1", name="lights"),
        ToolMessage(content="locked", tool_call_id="p2", name="doors"),
        AIMessage("Lights off, doors locked."),
    ]
    messages = [*_exchange("a", "b"), *_exchange("c", "d"), *parallel]
    assert _trim_chat_history(messages, limit=4) == [*messages[2:]]


def test_the_window_counts_only_the_persons_messages_and_hiros_replies() -> None:
    first, second, third = _exchange("a", "b"), _exchange("c", "d"), _who_is_home()
    messages = [*first, *second, *third]
    # 4 seen messages: the last two exchanges, whatever their tool steps.
    assert _trim_chat_history(messages, limit=4) == [*second, *third]
    # An odd window rounds down to whole exchanges: never half of one.
    assert _trim_chat_history(messages, limit=5) == [*second, *third]


def test_the_newest_exchange_is_always_kept() -> None:
    messages = [*_exchange("a", "b"), *_who_is_home()]
    assert _trim_chat_history(messages, limit=1) == _who_is_home()


def test_tool_leftovers_before_the_first_persons_message_are_dropped() -> None:
    leftovers = [*_tool_step("old", "status", "running"), AIMessage("Running.")]
    messages = [*leftovers, *_exchange("a", "b")]
    assert _trim_chat_history(messages, limit=6) == messages[3:]
    assert _trim_chat_history(leftovers, limit=6) == []


def test_live_reads_in_the_kept_history_are_still_marked_out_of_date() -> None:
    kept = _trim_chat_history([*_exchange("Hi", "Hello!"), *_who_is_home()], limit=6)
    out = retire_live_results([*kept, HumanMessage("And now?")], frozenset({"extension_state"}))
    results = [m.content for m in out if isinstance(m, ToolMessage)]
    assert results == [stale_note("extension_state"), "Michel, Maro", stale_note("extension_state")]


@pytest.mark.asyncio
async def test_the_next_turn_after_a_tool_turn_still_has_the_earlier_exchanges(tmp_path: Path) -> None:
    """The real chat graph and its stored conversation, over four turns, the window at its default."""
    from langgraph.checkpoint.memory import InMemorySaver

    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": False, "chat.tools_enabled": True})
    services = make_agent_services(
        tmp_path, ledger_sink=RecordingLedgerSink(tmp_path), preferences=runtime, checkpointer=InMemorySaver()
    )
    replies = [
        ai_text("Hello!"),
        ai_text("56."),
        *(ai_tool_call("echo_tool", {"text": f"look {n}"}, call_id=f"call-{n}") for n in range(3)),
        ai_text("Only Michel."),
        ai_text("Still Michel."),
    ]
    compiled = ChatAgentGraph(services).build(
        ChatGraphConfig(
            model=ScriptedChatModel(responses=replies),
            tools=[echo_tool],
            model_id="fake:model",
            system_prompt="You are Hiro.",
        )
    )
    config = {"configurable": {"thread_id": "t1"}}
    questions = ["Hi", "What's 8 x 7?", "Who is home?", "And now?"]
    for n, question in enumerate(questions):
        envelope = make_inbound_envelope(text=question)
        await run_graph(compiled, turn_state(tmp_path, envelope, inbound_id=f"in-{n}"), config=config)

    stored = compiled.get_state(config).values["messages"]
    assert [m.content for m in stored if isinstance(m, HumanMessage)] == questions
    assert sum(1 for m in stored if isinstance(m, ToolMessage)) == 3
    assert stored[-1].content == "Still Michel."
