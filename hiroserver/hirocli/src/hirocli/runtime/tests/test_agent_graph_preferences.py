from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from hirocli.domain.data_store import get_default_user_id
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.nodes.memory import MemoryNodes
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hiro_memory.testing import RecordingLedgerSink
from hirocli.runtime.agent_graph.events import GRAPH_MEMORY_RETRIEVED, GRAPH_MEMORY_STORED
from hiro_memory.ledger import LedgerEntry, current_entry
from hirocli.runtime.agent_graph.workspace_ledger import workspace_ledger_sink
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hiro_memory.conversation.results import MemoryAddResult, MemoryUsage
from hiro_memory.conversation.agent import MemoryRetriever
from hiro_memory.conversation.agent.accumulator import Accumulator
from hiro_memory.conversation.agent.retrieval_agent import RetrievalResult


def _canned_recall(
    monkeypatch,
    *,
    text: str = "User prefers concise replies",
    draft: str = "They prefer concise replies.",
) -> None:
    """Phase 2: stub the retrieval model builder + the loop so a NODE test exercises the node's own
    behavior (rows / draft / decision / preview), not the loop internals (see test_retrieval_agent)."""
    acc = Accumulator()
    acc.merge([{"kind": "fact", "uuid": "e1", "memory": text, "fact": text}], search_id=1, goal="")
    transcript = [
        {"event": "tool_call", "turn": 1, "sub_queries": 1, "cumulative_agent_turns": 1},
        {"event": "sub_result", "turn": 1, "sid": 1, "returned": 1, "new": 1, "accumulated_total": 1},
        {"event": "final", "turn": 2, "cumulative_agent_turns": 2, "answer_len_chars": len(draft)},
    ]
    result = RetrievalResult(accumulator=acc, answer_text=draft, transcript=transcript, useful=frozenset({1}),
                             note=draft)

    async def _fake_retrieve(query, **_kw):
        return result

    monkeypatch.setattr(
        "hirocli.services.memory.models.MemoryRetrievalModelCache.get",
        lambda self, *a, **k: (object(), "fake:model"),
    )
    monkeypatch.setattr(MemoryRetriever, "retrieve", staticmethod(_fake_retrieve))


class _MemoryService:
    def __init__(
        self,
        usage: MemoryUsage | None = None,
        *,
        stored_count: int = 1,
    ) -> None:
        self.added: list[dict] = []
        self._usage = usage
        self._stored_count = stored_count

    async def add(
        self,
        content: str,
        *,
        user_id: int,
        run_id: str,
        character_id: str,
        metadata: dict | None = None,
        ledger_sink=None,
    ) -> MemoryAddResult:
        self.added.append(
            {
                "content": content,
                "user_id": user_id,
                "run_id": run_id,
                "character_id": character_id,
                "metadata": metadata or {},
                "ledger_sink": ledger_sink,
            }
        )
        stored_items = tuple(
            {"memory": f"stored memory {idx + 1}"}
            for idx in range(self._stored_count)
        )
        return MemoryAddResult(
            usage=self._usage,
            stored_count=self._stored_count,
            stored_items=stored_items,
        )

    async def search(
        self,
        query: str,
        *,
        user_id: int,
        character_id: str,
        limit: int | None = None,
        threshold: float | None = None,
        rerank: bool | None = None,
        metadata_filters: dict | None = None,
    ) -> list[dict]:
        return [{"memory": "User prefers concise replies"}]

    async def list_all(self, *, user_id: int, character_id: str | None = None) -> list[dict]:
        return []

    async def clear_all(self, *, user_id: int, character_id: str | None = None) -> int:
        return 0


def _enable_memory(runtime: WorkspacePreferencesRuntime) -> None:
    runtime.update_many({"memory.enabled": True})


@pytest.mark.asyncio
async def test_the_history_window_is_the_runtime_chat_max_messages(tmp_path, monkeypatch) -> None:
    """The turn's history is read from the chat (Ground B, phase 8), within ``chat.max_messages``."""
    from hirocli.runtime.agent_graph import chat_history

    runtime = WorkspacePreferencesRuntime(tmp_path)
    runtime.update("chat.max_messages", 3)
    services = make_agent_services(tmp_path, preferences=runtime)
    graph = ContextNodes(services)
    asked: list[tuple[int, str, int]] = []

    def history(_path, channel_id, current_id, limit, _live=frozenset(), **_kw):
        asked.append((channel_id, current_id, limit))
        return chat_history.TurnHistory([HumanMessage(content="m4")], latest=1)

    monkeypatch.setattr(chat_history, "history", history)
    result = await graph.trim_history_node({"chat_channel_id": 7, "inbound_id": "m-5"})

    assert asked == [(7, "m-5", 3)]
    assert [msg.content for msg in result["messages"][1:]] == ["m4"] and result["history_latest"] == 1


def test_llm_usage_payload_uses_langchain_usage_metadata_only() -> None:
    from hiro_memory.replies import llm_usage_payload

    msg = AIMessage(
        content="hi",
        usage_metadata={
            "input_tokens": 10,
            "output_tokens": 4,
            "total_tokens": 14,
            "input_token_details": {"cache_read": 3},
            "output_token_details": {"reasoning": 2},
        },
        response_metadata={
            "token_usage": {
                "prompt_tokens": 999,
                "completion_tokens": 999,
                "total_tokens": 1998,
            }
        },
    )

    payload = llm_usage_payload(
        msg,
        inbound_id="in-1",
        chat_channel_id=1,
        model_id="openai:gpt-test",
        estimated_input_tokens=50,
    )

    assert payload == {
        "inbound_id": "in-1",
        "chat_channel_id": 1,
        "model_id": "openai:gpt-test",
        "usage_available": True,
        "input_tokens": 10,
        "output_tokens": 4,
        "total_tokens": 14,
        "cached_input_tokens": 3,
        "reasoning_tokens": 2,
    }


@pytest.mark.asyncio
async def test_memory_recall_reads_only_the_latest_messages_of_a_history_that_grew(tmp_path, monkeypatch) -> None:
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    _canned_recall(monkeypatch)
    read: dict = {}

    async def _retrieve(query, **kw):
        read.update(kw)
        return RetrievalResult(accumulator=Accumulator(), answer_text="", transcript=[], useful=frozenset(), note="")

    monkeypatch.setattr(MemoryRetriever, "retrieve", staticmethod(_retrieve))
    group = MemoryNodes(make_agent_services(tmp_path, memory=_MemoryService(), preferences=runtime))
    grown = [HumanMessage(content=str(n)) for n in range(50)]
    await group.memory_recall_node({"user_text": "and?", "character_id": "hiro", "messages": grown,
                                    "history_latest": 25}, lambda _event: None)
    assert read["history"] == grown[25:]


@pytest.mark.asyncio
async def test_memory_recall_and_compose_context_injects_memory(tmp_path, monkeypatch) -> None:
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    _canned_recall(monkeypatch)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime)
    memory_group = MemoryNodes(services)
    context_group = ContextNodes(services)
    events = []

    result = await memory_group.memory_recall_node(
        {"user_text": "what should you remember?", "character_id": "hiro"},
        events.append,
    )
    # context_build now stores ONLY the clean user turn — context must not enter messages.
    message_result = await context_group.context_build_node(
        {"user_text": "what should you remember?", **result}
    )
    # Memory is assembled ephemerally into turn_context by compose_context (blocks only, no persona).
    ctx_result = await context_group.compose_context_node(
        {"user_text": "what should you remember?", **result}, lambda _event: None
    )

    assert events[0]["event"] == GRAPH_MEMORY_RETRIEVED
    # P2: the loop yields rich recall rows (kind/search_id/goal) + its note on them.
    assert result["retrieved_memories"][0]["memory"] == "User prefers concise replies"
    assert result["memory_note"] == "They prefer concise replies."
    assert message_result["messages"][0].content == "what should you remember?"
    # Persona is NOT in the context block (it stays a stable system message). Instructions lead, before the
    # person's message; after it the Memories section renders richly (P3): kind-grouped "### Relevant Facts"
    # with the fact line.
    assert ctx_result["turn_context"].startswith("## Objective")
    turn_context = ctx_result["turn_context_after"]
    # The search's note follows its items, then the line on how to use them, all in the turn's context (not the
    # persona system prompt).
    assert ("## Memories retrieved\n\n### Relevant Facts\n- User prefers concise replies\n\n"
            "They prefer concise replies.\n\nUse the recalled memory") in turn_context


@pytest.mark.asyncio
async def test_memory_recall_records_search_and_result_previews(tmp_path, monkeypatch) -> None:
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    _canned_recall(monkeypatch)
    sink = RecordingLedgerSink(tmp_path)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime, ledger_sink=sink)
    graph = MemoryNodes(services)

    await graph.memory_recall_node(
        {"user_text": "tea preference?", "character_id": "hiro"},
        lambda _event: None,
    )

    row = sink.row("memory_recall") or {}
    # Input carries the query; output_preview is now the REAL recalled facts (numbered, scored when
    # available), and the stats (useful/found/turns/searches) moved to decision_detail.
    assert str(row.get("input_preview") or "").startswith("q: tea preference?")
    assert str(row.get("output_preview") or "").startswith("1. User prefers concise replies")
    assert row.get("decision_kind") == "retrieved"
    assert str(row.get("decision_detail")) == "1useful/1found/2turns/1searches"


def _patch_ingest(monkeypatch, *, returns: int, sink: list[dict]):
    """Replace the windowed-ingest controller with an async recorder — the node's job is to gather
    state/prefs and delegate; the controller's data.db/windowing behavior is covered by
    ``services/memory/test_windowed_ingest.py`` + ``test_windowing.py``."""
    import hirocli.services.memory.windowed_ingest as wi
    from hirocli.services.memory.windowed_ingest import WindowIngestResult

    async def _fake(_memory, **kwargs):
        sink.append(kwargs)
        return WindowIngestResult(facts=returns, triggers=("count",) if returns else ())

    monkeypatch.setattr(wi, "ingest_pending_windows", _fake)


@pytest.mark.asyncio
async def test_memory_ingest_delegates_to_windowed_ingest(tmp_path, monkeypatch) -> None:
    """memory_ingest reads the finalized reply from state, gathers the windowing prefs, and
    delegates to the windowed controller, splicing the CURRENT reply so its exchange
    completes with no lag. (Ingest was split out of memory_out so the reply/TTS path
    doesn't wait on it.)"""
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime)
    graph = MemoryNodes(services)

    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=1, sink=calls)
    events: list[dict] = []

    # memory_out puts reply_text/reply_id in state; memory_ingest consumes them.
    result = await graph.memory_ingest_node(
        {
            "reply_text": "Noted.",
            "reply_id": "reply-abc",
            "user_text": "remember that I like tea",
            "thread_id": "thread-1",
            "chat_channel_id": 12,
            "character_id": "hiro",
            "inbound_id": "in-1",
        },
        events.append,
    )

    assert result == {}
    assert events[-1]["event"] == GRAPH_MEMORY_STORED
    assert len(calls) == 1
    kw = calls[0]
    assert kw["channel_id"] == 12
    assert kw["character_id"] == "hiro"
    assert kw["run_id"] == "12"
    assert kw["user_id"] == get_default_user_id(tmp_path)
    # The current reply is spliced (external_id == the turn's reply_id) so no lag.
    assert kw["current_reply_text"] == "Noted."
    assert kw["current_reply_id"] == "reply-abc"
    # Windowing knobs threaded from memory.extraction.* (defaults).
    assert kw["window_turns"] == 8
    assert kw["session_gap_minutes"] == 120
    assert kw["chunk_min_tokens"] == 1000


_TURN = {
    "reply_text": "Noted.", "reply_id": "reply-abc", "user_text": "remember that I like tea", "thread_id": "thread-1",
    "chat_channel_id": 12, "character_id": "hiro", "inbound_id": "in-1",
}


@pytest.mark.asyncio
async def test_a_turn_sets_its_conversations_save_job(tmp_path, monkeypatch) -> None:
    """Ground B phase 10: the turn's trailing windows are its conversation's job, due once it has been quiet; a turn
    whose save failed sets the job as failed once, and the next turn leaves the save to it (each try pays)."""
    from hiro_commons.timestamps import utc_now

    from hirocli.domain import wake_ups
    from hirocli.services.memory import memory_saves

    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    graph = MemoryNodes(make_agent_services(tmp_path, memory=_MemoryService(), preferences=runtime))
    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=1, sink=calls)

    await graph.memory_ingest_node(dict(_TURN), [].append)
    job = wake_ups.get(tmp_path, memory_saves.PART, "conversation-12")
    assert job is not None and job.failures == 0 and job.at > utc_now()

    import hirocli.services.memory.windowed_ingest as wi

    async def _fails(_memory, **_kw):
        raise wi.WindowFailed("memory window u1 failed")

    monkeypatch.setattr(wi, "ingest_pending_windows", _fails)
    await graph.memory_ingest_node(dict(_TURN), [].append)
    assert wake_ups.get(tmp_path, memory_saves.PART, "conversation-12").failures == 1

    _patch_ingest(monkeypatch, returns=1, sink=calls)
    await graph.memory_ingest_node(dict(_TURN), [].append)
    assert len(calls) == 1  # the failing conversation's save is its job's: no third paid try by the turn


@pytest.mark.asyncio
async def test_a_turn_sets_memory_extractions_job_whatever_the_long_term_write_does(tmp_path, monkeypatch) -> None:
    """Hiro Row 1 - Mind B: memory extraction is a job of its own, set by each turn. A long-term save that is failing
    (its job tries it) doesn't hold it back, and neither does a workspace with no memory graph."""
    from hirocli.domain import wake_ups
    from hirocli.services.memory import extraction_jobs, memory_saves

    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    graph = MemoryNodes(make_agent_services(tmp_path, memory=_MemoryService(), preferences=runtime))
    memory_saves.after_turn(tmp_path, 12, 12, failed=True)
    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=1, sink=calls)

    await graph.memory_ingest_node(dict(_TURN), [].append)
    assert calls == []  # the failing save is its job's
    assert wake_ups.get(tmp_path, extraction_jobs.PART, "conversation-12") is not None

    no_graph = MemoryNodes(make_agent_services(tmp_path, memory=None, preferences=runtime))
    await no_graph.memory_ingest_node({**_TURN, "chat_channel_id": 13}, [].append)
    assert wake_ups.get(tmp_path, extraction_jobs.PART, "conversation-13") is not None


@pytest.mark.asyncio
async def test_store_turn_memory_threads_ledger_sink_and_leaves_row_usage_blank(
    tmp_path, monkeypatch
) -> None:
    """``memory_ingest`` forwards the turn's ledger_sink to the windowed write (so Graphiti's ingest
    steps nest under this node in Graph Runs) and records decision + preview — but NOT usage: the
    extraction cost is priced on the nested sub-rows, so folding it here too would double-count."""
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime)
    graph = MemoryNodes(services)

    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=1, sink=calls)

    sink = workspace_ledger_sink(tmp_path)
    entry = LedgerEntry(
        sink=sink,
        node="memory_ingest",
        run_id="run-1",
        step_index=1,
        captures=frozenset({"usage", "decision"}),
    )
    token = current_entry.set(entry)
    try:
        await graph._store_turn_memory(
            {
                "user_text": "remember that I like tea",
                "inbound_id": "in-1",
                "chat_channel_id": 12,
                "character_id": "hiro",
                "thread_id": "thread-1",
            },
            lambda _event: None,
            "Noted.",
            "reply-xyz",
        )
    finally:
        current_entry.reset(token)

    # The write is ledgered through the chat turn's own sink.
    assert calls[0]["ledger_sink"] is graph._ledger_sink
    # Parent row: decision + preview, but no usage folded on (cost is on the nested sub-rows).
    assert entry.decision_kind == "stored"
    assert entry.decision_detail == "ok"
    # Preview now carries the flush-trigger note for tuning.
    assert entry.output_preview == "stored: 1 · 1 window(s): count"
    assert entry.provider == ""
    assert entry.model == ""
    assert entry.input_tokens == ""
    assert entry.output_tokens == ""


@pytest.mark.asyncio
async def test_store_turn_memory_no_new_facts_is_not_a_failure(tmp_path, monkeypatch) -> None:
    """A turn that flushed no window / no facts (controller returns 0) is a NORMAL
    ``no_new_facts`` store, not a failure — the window may just still be accumulating."""
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime)
    graph = MemoryNodes(services)

    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=0, sink=calls)

    sink = workspace_ledger_sink(tmp_path)
    entry = LedgerEntry(
        sink=sink,
        node="memory_ingest",
        run_id="run-1",
        step_index=1,
        captures=frozenset({"usage", "decision"}),
    )
    events: list[dict] = []
    token = current_entry.set(entry)
    try:
        await graph._store_turn_memory(
            {
                "user_text": "just remember my name haha",
                "inbound_id": "in-1",
                "chat_channel_id": 12,
                "character_id": "hiro",
                "thread_id": "thread-1",
            },
            events.append,
            "Got it.",
            "reply-abc",
        )
    finally:
        current_entry.reset(token)

    assert entry.decision_kind == "stored"
    assert entry.decision_detail == "no_new_facts"
    assert entry.error_code == ""  # not a failure
    assert events[-1]["event"] == GRAPH_MEMORY_STORED
    assert events[-1]["payload"]["count"] == 0


@pytest.mark.asyncio
async def test_store_turn_memory_skipped_without_channel(tmp_path, monkeypatch) -> None:
    """Windowing needs a durable channel to read pending turns from — a turn with no
    ``chat_channel_id`` skips ingestion cleanly (never calls the controller)."""
    memory = _MemoryService()
    runtime = WorkspacePreferencesRuntime(tmp_path)
    _enable_memory(runtime)
    services = make_agent_services(tmp_path, memory=memory, preferences=runtime)
    graph = MemoryNodes(services)

    calls: list[dict] = []
    _patch_ingest(monkeypatch, returns=1, sink=calls)

    await graph._store_turn_memory(
        {"user_text": "hi", "inbound_id": "in-1", "character_id": "hiro", "thread_id": "thread-1"},
        lambda _event: None,
        "Noted.",
        "reply-1",
    )

    assert calls == []  # no channel → no windowed ingest


def test_chat_graph_exposes_ledger_sink_for_run_accumulator(tmp_path) -> None:
    """Regression: agent_manager opens the per-turn RunAccumulator (which writes the chat ``@run``
    aggregate row + sets ``current_run``) from ``graph.services.ledger_sink``. ``ChatAgentGraph``
    exposes no ``_ledger_sink`` attribute, so if this path breaks, chat turns write NO ``@run`` row
    and vanish from the Graph Runs list (and memory ingests can't nest under the turn)."""
    from hirocli.runtime.agent_graph.chat import ChatAgentGraph

    services = make_agent_services(tmp_path)
    graph = ChatAgentGraph(services)
    # The EXACT resolution agent_manager.handle uses — must yield the same sink the nodes write to.
    sink = getattr(getattr(graph, "services", None), "ledger_sink", None)
    assert sink is not None
    assert sink is services.ledger_sink
