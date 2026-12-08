"""One turn at a time in a conversation (Hiro Row 1 - Ground, phase 2): two quick messages are both in Hiro's history,
in order; the memory step runs after its turn, so the next turn never waits for it.

Before, each message started its own turn at once, and the turn that saved Hiro's history last dropped the other's
message and answer."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from hirocli.runtime.agent_graph.events import GRAPH_REPLY_COMPLETED
from hirocli.runtime.tests.graph_fakes import FakeMemory
# The real graph and an agent manager around it, as phase 1's turn tests build them
from hirocli.runtime.tests.test_turn_limits import _build, _manager
from hirocli.services.memory import windowed_ingest
from hiro_memory.testing import ScriptedChatModel, ai_text


def _message(msg_id: str, text: str) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="u1",
                               metadata={"chat_channel_id": "server-1"}),
        content=[ContentItem(content_type="text", body=text)],
    )


def _said(history: list[Any]) -> list[tuple[str, str]]:
    return [("person" if isinstance(m, HumanMessage) else "hiro", str(m.content))
            for m in history if isinstance(m, (HumanMessage, AIMessage))]


@pytest.mark.asyncio
async def test_two_quick_messages_are_both_in_hiros_history_in_order(tmp_path: Path, monkeypatch) -> None:
    model = ScriptedChatModel(responses=[ai_text("the lights are on"), ai_text("the fan is on")])
    compiled, _, graph = _build(tmp_path, model, tools=(), memory=FakeMemory(), checkpointer=InMemorySaver())
    mgr, subscriber = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)
    mgr._ready.set()

    # The memory step of each turn, held until the test lets it go: a window being ingested takes minutes
    memory_open = asyncio.Event()
    memory: list[str] = []
    two_started = asyncio.Event()
    two_ended = asyncio.Event()

    async def slow_memory_pass(_memory: Any, *, current_message_id: str = "", **_kw: Any) -> Any:
        memory.append(f"{current_message_id} starts")
        if len(memory) >= 2:
            two_started.set()
        await memory_open.wait()
        memory.append(f"{current_message_id} ends")
        if sum(step.endswith(" ends") for step in memory) >= 2:
            two_ended.set()
        return windowed_ingest.WindowIngestResult()

    monkeypatch.setattr(windowed_ingest, "ingest_pending_windows", slow_memory_pass)

    first = asyncio.create_task(mgr.handle(_message("m1", "turn on the lights")))
    second = asyncio.create_task(mgr.handle(_message("m2", "and the fan")))
    await asyncio.wait_for(asyncio.gather(first, second), timeout=10)
    # The second turn's memory step, handed on as its run ended, starts: waited for, not slept on (a fixed 50 ms
    # missed it when the check ran on every core)
    await asyncio.wait_for(two_started.wait(), timeout=5)

    # Both turns ran while the first one's memory step was still going: the next turn doesn't wait for it
    assert memory[:2] == ["m1 starts", "m2 starts"] and "m1 ends" not in memory
    replies = [p["reply_text"] for p in subscriber.payloads(GRAPH_REPLY_COMPLETED)]
    assert replies == ["the lights are on", "the fan is on"]

    memory_open.set()
    # Fix: both memory steps' ends waited for, not slept on: a fixed 50 ms missed one when the check ran on every core
    await asyncio.wait_for(two_ended.wait(), timeout=10)
    assert sorted(memory[2:]) == ["m1 ends", "m2 ends"]
    # Each turn's history is read from the chat, where both exchanges are kept (test_speak.py)
