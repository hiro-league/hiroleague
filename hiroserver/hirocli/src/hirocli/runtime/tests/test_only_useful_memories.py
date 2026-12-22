"""A reply is handed only the memories its search judged useful, or is told that it has none.

The real search (the memory library's agent) runs over a scripted model and a fake memory, then the reply's context is
put together from what it handed over.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hiro_memory.testing import RecordingLedgerSink, ScriptedChatModel, ai_text, ai_tool_call
from hirocli.domain.data_store import ensure_data_db
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.nodes.memory import MemoryNodes
from hirocli.runtime.chat_writer import PERSON_NAME_METADATA_KEY
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import make_agent_services

SAY_SO = "If Sara asks about something you don't find here or in the conversation, say so plainly instead of guessing."
USE_IT = ("Use the recalled memory where relevant — prefer the fact marked current when a validity window is shown, and "
          "if memory doesn't cover the question, say so plainly instead of guessing. Keep your own voice.")
FACTS = [{"kind": "fact", "uuid": "e1", "memory": "Sara's budget is $50", "fact": "Sara's budget is $50",
          "stated": "2026-12-01"},
         {"kind": "fact", "uuid": "e2", "memory": "Sara has a cat", "fact": "Sara has a cat"}]
# What an earlier turn left in the state: no way out of the search may leave it there
EARLIER = {"retrieved_memories": [{"memory": "from an earlier turn"}], "memory_note": "an earlier note",
           "memory_ended": "nothing_useful"}


class _Memory:
    """The library's memory as its search tool calls it: each query's answer, an exception raised."""

    def __init__(self, *answers) -> None:
        self._answers = list(answers)

    async def search(self, _query, **_kw):
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _search(*queries: str):
    return ai_tool_call("search_memory", {"queries": [{"query": q} for q in queries]}, call_id="c1")


async def _turn(tmp_path: Path, monkeypatch, *, memory, responses: list, prefs: dict | None = None,
                model: bool = True) -> tuple[str, dict, dict]:
    """One turn's search and context: the reply's context after the message, what the search handed over, and the
    search's row in the run ledger."""
    ensure_data_db(tmp_path)
    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update_many({"memory.enabled": True, **(prefs or {})})
    chat = ScriptedChatModel(responses=responses) if model else None
    monkeypatch.setattr("hirocli.services.memory.models.MemoryRetrievalModelCache.get",
                        lambda self, *a, **k: (chat, "fake:model" if model else ""))
    sink = RecordingLedgerSink(tmp_path)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime, ledger_sink=sink)
    state = {"user_text": "What's my budget?", "character_id": "hiro", **EARLIER,
             "routing_metadata": {PERSON_NAME_METADATA_KEY: "Sara"}}
    handed = await MemoryNodes(services).memory_recall_node(state, lambda _e: None)
    context = await ContextNodes(services).compose_context_node({**state, **handed}, lambda _e: None)
    after = context["turn_context_after"]
    assert "earlier" not in after and "## Memory search conclusion" not in after
    return after.partition("## Memories retrieved\n\n")[2], handed, sink.row("memory_recall") or {}


@pytest.mark.asyncio
async def test_only_the_useful_items_and_the_note_reach_the_reply(tmp_path, monkeypatch) -> None:
    memories, _, row = await _turn(tmp_path, monkeypatch, memory=_Memory(FACTS), responses=[
        _search("Sara's budget"), ai_text('{"useful": "1", "note": "The budget is set."}')])
    assert memories.startswith(
        f"### Relevant Facts\n- [2026-12-01] Sara's budget is $50\n\nThe budget is set.\n\n{USE_IT}")
    assert "cat" not in memories and SAY_SO not in memories
    assert (row["decision_kind"], row["decision_detail"]) == ("retrieved", "1useful/2found/2turns/1searches")


@pytest.mark.asyncio
@pytest.mark.parametrize("found", [FACTS, []])
async def test_nothing_useful_is_said(tmp_path, monkeypatch, found) -> None:
    """Whether it found items that don't help, or none at all. A note on nothing is left out."""
    memories, _, row = await _turn(tmp_path, monkeypatch, memory=_Memory(found), responses=[
        _search("Sara's budget"), ai_text('{"useful": [], "note": "Nothing on it."}')])
    assert memories.startswith(f"(searched, nothing useful found)\n\n{SAY_SO}")
    assert "cat" not in memories and "Nothing on it" not in memories and USE_IT not in memories
    assert (row["decision_kind"], row["decision_detail"]) == ("empty", f"0useful/{len(found)}found/2turns/1searches")


@pytest.mark.asyncio
@pytest.mark.parametrize(("memory", "responses", "model"), [
    (_Memory(), [], True),  # the search's model fails: nothing scripted to answer
    (_Memory(RuntimeError("graph locked")), [_search("budget"), ai_text("{}")], True),
    (_Memory(RuntimeError("graph locked"), []), [_search("budget", "money"), ai_text("{}")], True),  # one of two
    (None, [], True),  # switched on, and it couldn't be built
    (_Memory(), [], False),  # no model to search with
], ids=["model fails", "search fails", "part fails, rest empty", "no memory service", "no model"])
async def test_a_search_that_couldnt_run_is_said_never_nothing_found(tmp_path, monkeypatch, memory, responses,
                                                                     model) -> None:
    memories, handed, _ = await _turn(tmp_path, monkeypatch, memory=memory, responses=responses, model=model)
    assert memories.startswith(f"(the search couldn't run)\n\n{SAY_SO}")
    assert handed["retrieved_memories"] == []


@pytest.mark.asyncio
async def test_a_call_put_right_after_an_error_is_a_search_that_ran(tmp_path, monkeypatch) -> None:
    memories, _, _ = await _turn(tmp_path, monkeypatch, memory=_Memory([]), responses=[
        _search("a", "b", "c", "d", "e"), _search("budget"), ai_text("{}")])
    assert memories.startswith("(searched, nothing useful found)")


@pytest.mark.asyncio
async def test_a_message_that_needs_no_memory_says_nothing_more(tmp_path, monkeypatch) -> None:
    memories, _, row = await _turn(tmp_path, monkeypatch, memory=_Memory(), responses=[
        ai_text('{"useful": [], "note": ""}')])
    assert memories.startswith("(none for this message)")
    assert SAY_SO not in memories and USE_IT not in memories
    assert row["decision_kind"] == "abstained"


@pytest.mark.asyncio
@pytest.mark.parametrize("off", ["memory.enabled", "memory.search.enabled"])
async def test_memory_switched_off_says_nothing_more(tmp_path, monkeypatch, off) -> None:
    memories, _, _ = await _turn(tmp_path, monkeypatch, memory=None, responses=[], prefs={off: False})
    assert memories.startswith("(none for this message)") and SAY_SO not in memories


@pytest.mark.asyncio
async def test_everything_found_is_handed_over_when_the_last_answer_cant_be_read(tmp_path, monkeypatch, caplog) -> None:
    memories, handed, row = await _turn(tmp_path, monkeypatch, memory=_Memory(FACTS), responses=[
        _search("Sara's budget"), ai_text("Sara's budget is $50, I think.")])
    assert "Sara's budget is $50" in memories and "Sara has a cat" in memories
    assert USE_IT in memories and "I think" not in memories
    assert len(handed["retrieved_memories"]) == 2
    assert row["decision_detail"] == "all/2found/2turns/1searches"
    assert len([r for r in caplog.records if "can't be read" in r.getMessage()]) == 1
