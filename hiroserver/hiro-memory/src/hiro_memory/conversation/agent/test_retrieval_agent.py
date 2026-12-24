"""Tests for the bounded retrieval-agent loop (P3; P9 multi-arg tool).

Reduce removed (2026-06): the loop runs a tool-bound SEARCH phase (``bind_tools``) and ends two
ways — exit A (the model emits a no-tool turn whose content IS the answer, reused with no extra
call) or exit B (the turn budget is exhausted while still searching, so ONE
``_final_answer_turn``, where no search runs, composes the answer). ``ScriptedChatModel`` replays responses in order across
both the search turns and the final turn (shared cursor); :func:`ai_final` is a plain
answer reply, :func:`ai_text` a plain no-tool turn.
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from pydantic import PrivateAttr

from hiro_memory.settings import RetrievalAgentLimits
from hiro_memory.testing import ScriptedChatModel, ai_final, ai_text
from hiro_memory.conversation.agent.retrieval_agent import run_retrieval
from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory

_PROMPT = "MAX={MAX_AGENT_TURNS} PAR={MAX_PARALLEL_SEARCHES} LIM={MAX_LIMIT}"


class _SlowFakeGraph:
    """Graph stub whose search sleeps so concurrent sub-query gather timing is observable."""

    observability = "ledger"

    def __init__(self, *, delay_s: float = 0.0, hits: list[dict] | None = None) -> None:
        self.delay_s = delay_s
        self._hits = list(hits or [])
        self.search_calls: list[dict] = []

    async def search_chunk_ids(
        self,
        query,
        *,
        group_id,
        num_results,
        temporal,
        k_hop=None,
        show_expiry=False,
    ):
        self.search_calls.append({"query": query, "num_results": num_results})
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        fact_rows = tuple(dict(h) for h in self._hits)
        return SimpleNamespace(
            facts=tuple(h.get("memory", "") for h in self._hits),
            chunk_ids=(),
            facts_total=len(self._hits),
            facts_used=len(self._hits),
            fact_rows=fact_rows,
            node_rows=(),
            episode_rows=(),
            node_memories=(),
            episode_memories=(),
        )


class _FailOnQueryGraph(_SlowFakeGraph):
    """Raises on one query so a single bad sub-query can be exercised."""

    def __init__(self, *, fail_query: str, hits: list[dict] | None = None) -> None:
        super().__init__(hits=hits)
        self.fail_query = fail_query

    async def search_chunk_ids(self, query, **kwargs):
        if query == self.fail_query:
            raise RuntimeError("simulated search failure")
        return await super().search_chunk_ids(query, **kwargs)


def _memory(*, graph: _SlowFakeGraph) -> GraphitiConversationMemory:
    return GraphitiConversationMemory(graph, temporal_default="current")


def _hit(uuid: str, text: str) -> dict:
    return {"kind": "fact", "uuid": uuid, "memory": text, "fact": text}


def _q(query: str, **knobs) -> dict:
    return {"query": query, "temporal": "current", "limit": 20, "hops": 1, "goal": "", **knobs}


def _search_call(*queries: dict, call_id: str = "c1"):
    from hiro_memory.testing import ai_tool_call

    return ai_tool_call("search_memory", {"queries": list(queries)}, call_id=call_id)


async def _run(*, model, memory, limits=None, question="Q?", allow_abstain=False, history=None) -> object:
    return await run_retrieval(
        question=question,
        memory=memory,
        limits=limits or RetrievalAgentLimits(),
        prompt_text=_PROMPT,
        model=model,
        user_id=1,
        character_id="aria",
        allow_abstain=allow_abstain,
        history=history,
    )


@pytest.mark.asyncio
async def test_loop_llm_usage_attributed_to_ledger_entry(tmp_path) -> None:
    """The loop's own search + answer LLM token usage must land on the active memory_recall entry.
    Exercised across 4 LLM calls (3 search turns + the answer turn) so both search-turn and
    answer-turn usage folding are covered.

    Regression guard for the agentic-cost fix: before it, run_retrieval drove its own LLM calls but
    never read usage_metadata, so the memory_recall node showed no model/tokens/cost ($0)."""
    from hiro_memory.ledger import LedgerSink, current_entry

    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    # 3 search turns (in 8 / out 3 each) + the answer turn (in 8 / out 4)
    # → totals in 32 / out 13, summed across all four LLM calls.
    model = ScriptedChatModel(
        responses=[
            _search_call(_q("q1"), call_id="c1"),
            _search_call(_q("q2"), call_id="c2"),
            _search_call(_q("q3"), call_id="c3"),
            ai_final("The budget is $50."),
        ]
    )

    sink = LedgerSink(tmp_path)
    entry = sink.open_entry(
        "memory_recall", {}, None, captures=frozenset({"usage", "decision"})
    )
    token = current_entry.set(entry)
    try:
        await run_retrieval(
            question="Q?",
            memory=_memory(graph=graph),
            limits=RetrievalAgentLimits(max_agent_turns=4),
            prompt_text=_PROMPT,
            model=model,
            user_id=1,
            character_id="aria",
            model_id="openai:gpt-5.4",
        )
    finally:
        current_entry.reset(token)

    assert entry.model == "openai:gpt-5.4"
    assert entry.provider == "openai"
    assert entry.input_tokens == 32
    assert entry.output_tokens == 13


@pytest.mark.asyncio
async def test_verbatim_fallback_when_model_never_searches() -> None:
    """H3 floor: a model that emits zero searches must NOT recall nothing — one verbatim search
    with the raw question runs so recall is never worse than the pre-agentic single-shot baseline."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    # No search call: a no-tool stop turn (groundless — acc empty), then the exit-B answer turn.
    model = ScriptedChatModel(responses=[ai_text("Let me answer."), ai_final("The budget is $50.")])
    result = await _run(model=model, memory=_memory(graph=graph), question="What's the budget?")
    # The verbatim fallback populated the accumulator from the raw question.
    assert result.accumulator.size() == 1
    assert len(graph.search_calls) == 1
    assert graph.search_calls[0]["query"] == "What's the budget?"
    assert result.answer_text == "The budget is $50."
    fallback = [r for r in result.transcript if r.get("sub_queries") or r.get("event") == "sub_result"]
    assert fallback, "fallback search should appear in the transcript"


@pytest.mark.asyncio
async def test_max_agent_turns_one_grants_one_real_search_turn() -> None:
    """Regression for the turns=1 starvation (M3 fix, 2026-07-03): ``max_agent_turns`` now == the
    search-turn budget, so max_agent_turns=1 grants ONE real search turn (previously ZERO — every
    turns=1 recall could only fall back / abstain). The model searches on its one turn, then the
    exit-B compose turn answers over what it found — no verbatim fallback, because the loop recalled."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    model = ScriptedChatModel(responses=[_search_call(_q("budget")), ai_final("The budget is $50.")])
    result = await _run(
        model=model,
        memory=_memory(graph=graph),
        limits=RetrievalAgentLimits(max_agent_turns=1),
        question="What's the budget?",
    )
    assert len(graph.search_calls) == 1  # the MODEL's own search turn, not a fallback
    assert graph.search_calls[0]["query"] == "budget"  # its query, not the raw question
    assert result.accumulator.size() == 1
    assert result.answer_text == "The budget is $50."


@pytest.mark.asyncio
async def test_no_verbatim_fallback_when_loop_already_recalled() -> None:
    """The floor must NOT fire when the loop already accumulated facts (no wasted extra search)."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    model = ScriptedChatModel(
        responses=[_search_call(_q("monthly budget")), ai_final("The budget is $50.")]
    )
    result = await _run(model=model, memory=_memory(graph=graph))
    assert result.accumulator.size() == 1
    assert len(graph.search_calls) == 1  # the loop's one search only — no extra fallback search


class _BoundModel(ScriptedChatModel):
    """The scripted model, noting for each call whether the tools were bound."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self.bind(tools=[t.name for t in tools])

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> Any:
        self.__dict__.setdefault("calls", []).append((kwargs.get("tools"), list(messages)))
        return super()._generate(messages, stop, run_manager)


@pytest.mark.asyncio
@pytest.mark.parametrize("last", ["answers", "searches again"])
async def test_the_final_turn_keeps_the_search_turns_tools_and_runs_no_search(last: str, caplog) -> None:
    """Claude 5.6 refuses the call when the tool list changes under thinking it is sent back, so the final turn has
    the search turns' tools and their messages as they were; a search it asks for isn't run."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    final = ai_final("The budget is $50.") if last == "answers" else _search_call(_q("again"))
    model = _BoundModel(responses=[_search_call(_q("budget")), final])
    result = await _run(
        model=model, memory=_memory(graph=graph), question="What's the budget?",
        limits=RetrievalAgentLimits(max_agent_turns=1),
    )
    (search_tools, searched), (final_tools, finished) = model.calls
    assert search_tools == final_tools == ["search_memory"]
    assert finished[: len(searched)] == searched
    assert len(graph.search_calls) == 1
    assert result.answer_text == ("The budget is $50." if last == "answers" else "")
    assert ("asked to search again" in caplog.text) == (last != "answers")


@pytest.mark.asyncio
async def test_exit_a_reuses_stop_turn_no_extra_call() -> None:
    """Exit A: search, then a no-tool stop turn whose content IS the answer — reused directly, with
    NO extra model call (the stop turn = 2 invocations total, no forced final turn)."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    model = ScriptedChatModel(
        responses=[_search_call(_q("monthly budget")), ai_final("The budget is $50.")]
    )
    result = await _run(model=model, memory=_memory(graph=graph))
    assert result.accumulator.size() == 1
    assert result.answer_text == "The budget is $50."
    assert len(graph.search_calls) == 1
    final = next(row for row in result.transcript if row["event"] == "final")
    assert final["cumulative_agent_turns"] == 2  # search turn + the stop turn (no separate final)


@pytest.mark.asyncio
async def test_exit_a_reuses_block_content_stop_turn() -> None:
    """Provider parity: Gemini/Anthropic return the stop turn's content as a LIST of blocks
    ([{"type":"text","text":...}]). Exit A must flatten and reuse it — a str-only guard regressed
    this to forcing the exit-B answer turn on EVERY question (a duplicate answer call)."""
    from langchain_core.messages import AIMessage

    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    block_stop = AIMessage(
        content=[{"type": "text", "text": "The budget is $50."}],
        usage_metadata={"input_tokens": 8, "output_tokens": 4, "total_tokens": 12},
    )
    model = ScriptedChatModel(responses=[_search_call(_q("monthly budget")), block_stop])
    result = await _run(model=model, memory=_memory(graph=graph))
    assert result.answer_text == "The budget is $50."  # flattened from blocks, reused
    assert len(graph.search_calls) == 1
    final = next(row for row in result.transcript if row["event"] == "final")
    assert final["cumulative_agent_turns"] == 2  # search + stop only — NO forced final turn


@pytest.mark.asyncio
async def test_decomposition_sub_queries_gathered_concurrently() -> None:
    graph = _SlowFakeGraph(delay_s=0.1, hits=[_hit("e1", "fact")])
    model = ScriptedChatModel(
        responses=[
            _search_call(_q("job"), _q("hobby"), _q("trip", temporal="all")),
            ai_final("job, hobby, trip"),
        ]
    )

    real_gather = asyncio.gather
    gather_widths: list[int] = []

    async def spy_gather(*coros, **kwargs):
        gather_widths.append(len(coros))
        return await real_gather(*coros, **kwargs)

    started = time.perf_counter()
    with patch("hiro_memory.conversation.agent.search_tool.asyncio.gather", side_effect=spy_gather):
        result = await _run(
            model=model,
            memory=_memory(graph=graph),
            limits=RetrievalAgentLimits(max_parallel_searches=3),
        )
    elapsed = time.perf_counter() - started

    assert result.answer_text == "job, hobby, trip"
    assert gather_widths.count(3) == 1  # one tool call, three sub-queries gathered together
    assert len(graph.search_calls) == 3
    assert elapsed < 0.25


@pytest.mark.asyncio
async def test_exit_b_caps_search_turns_then_forces_answer_turn() -> None:
    """Exit B: max_agent_turns=4 → the model searches all 4 tool-bound turns (never stops), then ONE
    forced tool-free answer turn composes the answer. The compose turn is NOT counted as a search
    turn, so the counter tops out at exactly 4 (not 5)."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = ScriptedChatModel(
        responses=[
            _search_call(_q("q1"), call_id="c1"),
            _search_call(_q("q2"), call_id="c2"),
            _search_call(_q("q3"), call_id="c3"),
            _search_call(_q("q4"), call_id="c4"),
            ai_final("forced final"),
        ]
    )
    result = await _run(
        model=model, memory=_memory(graph=graph), limits=RetrievalAgentLimits(max_agent_turns=4)
    )
    assert len(graph.search_calls) == 4
    assert result.answer_text == "forced final"
    final = next(row for row in result.transcript if row["event"] == "final")
    assert final["cumulative_agent_turns"] == 4  # 4 search turns; the forced compose turn isn't counted


@pytest.mark.asyncio
async def test_exit_a_counter_counts_search_and_stop_only() -> None:
    """Exit A early stop: one search turn + one no-tool stop turn = 2 invocations, no forced final."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = ScriptedChatModel(responses=[_search_call(_q("q1")), ai_text("done")])
    result = await _run(model=model, memory=_memory(graph=graph))
    assert result.answer_text == "done"
    final = next(row for row in result.transcript if row["event"] == "final")
    assert final["cumulative_agent_turns"] == 2


@pytest.mark.asyncio
async def test_turns_one_floor_when_model_skips_its_search_turn() -> None:
    """max_agent_turns=1 grants one search turn, but if the model spends it answering WITHOUT
    searching, the accumulator is empty → the verbatim-fallback floor (H3) still runs one search
    (raw question) and the forced tool-free answer turn composes. The compose turn isn't counted, so
    the counter stays at 1 (the single search-or-stop turn)."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = ScriptedChatModel(responses=[ai_text("answering directly"), ai_final("only final")])
    result = await _run(
        model=model, memory=_memory(graph=graph), limits=RetrievalAgentLimits(max_agent_turns=1)
    )
    assert len(graph.search_calls) == 1  # the verbatim fallback (the model didn't search)
    assert graph.search_calls[0]["query"] == "Q?"
    assert result.accumulator.size() == 1
    assert result.answer_text == "only final"
    final = next(row for row in result.transcript if row["event"] == "final")
    assert final["cumulative_agent_turns"] == 1


@pytest.mark.asyncio
async def test_no_search_direct_answer_empty_graph() -> None:
    graph = _SlowFakeGraph()  # no hits
    model = ScriptedChatModel(responses=[ai_text("nothing found"), ai_final("No information available.")])
    result = await _run(model=model, memory=_memory(graph=graph))
    # The verbatim fallback (H3) still runs as a floor, but the empty graph yields nothing to recall.
    assert len(graph.search_calls) == 1
    assert result.answer_text == "No information available."
    assert result.accumulator.size() == 0


@pytest.mark.asyncio
async def test_trace_event_shapes() -> None:
    """A search turn yields a ``turn`` row (per-turn usage) + tool_call + one sub_result per
    sub-query; the exit-A stop turn adds its own ``turn`` row; then a final row."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    model = ScriptedChatModel(
        responses=[_search_call(_q("monthly budget")), ai_final("The budget is $50.")]
    )
    result = await _run(model=model, memory=_memory(graph=graph))
    events = [row["event"] for row in result.transcript]
    # turn(search) → its tool_call+sub_result → turn(stop, exit A) → final.
    assert events == ["turn", "tool_call", "sub_result", "turn", "final"]
    turns = [row for row in result.transcript if row["event"] == "turn"]
    assert [t["kind"] for t in turns] == ["search", "stop"]
    assert turns[0]["sub_queries"] == 1
    assert turns[1]["sub_queries"] == 0
    # Each turn row carries its OWN token usage (drives the priced per-turn sub-node).
    assert turns[0]["input_tokens"] > 0 and turns[0]["output_tokens"] > 0


@pytest.mark.asyncio
async def test_per_step_usage_aggregates_on_parent_and_stamps_transcript(tmp_path) -> None:
    """per_step_usage=True (chat/trace): the parent memory_recall entry STILL gets the aggregate LLM
    cost (so the top recall row reflects the recall cost, like eval), AND each turn/answer transcript
    row is stamped with its own tokens + real duration (dur_ms) so the caller can flush per-turn
    sub-rows (as ``no_fold`` display rows). Exit-B path: 4 search turns + a forced answer row."""
    from hiro_memory.ledger import LedgerSink, current_entry

    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = ScriptedChatModel(
        responses=[
            _search_call(_q("q1"), call_id="c1"),
            _search_call(_q("q2"), call_id="c2"),
            _search_call(_q("q3"), call_id="c3"),
            _search_call(_q("q4"), call_id="c4"),
            ai_final("forced final"),
        ]
    )
    sink = LedgerSink(tmp_path)
    entry = sink.open_entry("memory_recall", {}, None, captures=frozenset({"usage", "decision"}))
    token = current_entry.set(entry)
    try:
        result = await run_retrieval(
            question="Q?",
            memory=_memory(graph=graph),
            limits=RetrievalAgentLimits(max_agent_turns=4),
            prompt_text=_PROMPT,
            model=model,
            user_id=1,
            character_id="aria",
            model_id="openai:gpt-5.4",
            per_step_usage=True,
        )
    finally:
        current_entry.reset(token)

    # Parent carries the aggregate LLM cost (top recall row shows it) — no longer blank.
    assert entry.model == "openai:gpt-5.4"
    assert entry.input_tokens > 0 and entry.output_tokens > 0
    turn_rows = [r for r in result.transcript if r["event"] == "turn"]
    answer_rows = [r for r in result.transcript if r["event"] == "answer"]
    assert len(turn_rows) == 4  # 4 search turns
    assert all(r.get("input_tokens", 0) > 0 and "dur_ms" in r for r in turn_rows)
    assert len(answer_rows) == 1  # the exit-B compose turn
    assert answer_rows[0]["input_tokens"] > 0 and "dur_ms" in answer_rows[0]


@pytest.mark.asyncio
async def test_one_failing_sub_query_does_not_abort() -> None:
    graph = _FailOnQueryGraph(fail_query="bad", hits=[_hit("e1", "ok")])
    model = ScriptedChatModel(responses=[_search_call(_q("bad"), _q("good")), ai_final("Recovered.")])
    result = await _run(model=model, memory=_memory(graph=graph))
    assert result.answer_text == "Recovered."
    sub_results = [row for row in result.transcript if row["event"] == "sub_result"]
    assert len(sub_results) == 2
    errored = [row for row in sub_results if row.get("error")]
    assert len(errored) == 1
    assert "simulated search failure" in errored[0]["error"]


# --- Phase 0 surface flags (history + allow_abstain) ------------------------------------------


class _RecordingChatModel(ScriptedChatModel):
    """``ScriptedChatModel`` that snapshots each turn's messages so history seeding is observable."""

    _seen: list = PrivateAttr(default_factory=list)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        self._seen.append(list(messages))
        return super()._generate(messages, stop, run_manager, **kwargs)


@pytest.mark.asyncio
async def test_allow_abstain_skips_fallback_when_model_never_searches() -> None:
    """Phase 0 chat flag: with allow_abstain=True a loop that recalled NOTHING returns an empty
    draft — no verbatim fallback, no forced answer turn (persona answers without memory). Contrast
    the default (allow_abstain=False) path in test_verbatim_fallback_when_model_never_searches."""
    graph = _SlowFakeGraph()  # no hits
    # A no-tool stop turn (acc stays empty). The 2nd response is scripted to prove a forced final
    # turn does NOT run under abstain — if it did, answer_text would become "should not run".
    model = ScriptedChatModel(responses=[ai_text("no recall needed"), ai_final("should not run")])
    result = await _run(model=model, memory=_memory(graph=graph), allow_abstain=True, question="hi")
    assert result.answer_text == ""
    assert result.accumulator.size() == 0
    assert graph.search_calls == []  # verbatim fallback did NOT run


@pytest.mark.asyncio
async def test_allow_abstain_after_fruitless_search_returns_empty() -> None:
    """Abstain also covers the realistic chat case: the model DID search but the graph returned
    nothing — still no verbatim fallback, still an empty draft."""
    graph = _SlowFakeGraph()  # search runs but yields no hits
    model = ScriptedChatModel(responses=[_search_call(_q("anything")), ai_text("nothing found")])
    result = await _run(model=model, memory=_memory(graph=graph), allow_abstain=True)
    assert result.answer_text == ""
    assert result.accumulator.size() == 0
    assert len(graph.search_calls) == 1  # only the model's own search — no extra verbatim fallback


@pytest.mark.asyncio
async def test_history_seeded_between_system_prompt_and_question() -> None:
    """Phase 0: history is inserted AFTER the system prompt and BEFORE the question, so turn 1 sees
    recent context (default history=None keeps the plain system+question pair — covered elsewhere)."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = _RecordingChatModel(responses=[_search_call(_q("q1")), ai_final("done")])
    history = [HumanMessage(content="my dog is Rex"), AIMessage(content="nice")]
    await _run(model=model, memory=_memory(graph=graph), history=history)

    first_call = model._seen[0]
    contents = [getattr(m, "content", None) for m in first_call]
    assert isinstance(first_call[0], SystemMessage)  # system prompt still leads
    assert first_call[-1].content == "Q?"  # question is last
    assert contents.index("my dog is Rex") < contents.index("nice") < contents.index("Q?")


@pytest.mark.asyncio
async def test_identities_substitute_into_prompt() -> None:
    """Identity threading: USER_NAME / AGENT_NAME fill the prompt so the loop phrases queries with the
    real names; blank falls back to generic wording (today's behavior)."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "x")])
    model = _RecordingChatModel(responses=[_search_call(_q("q1")), ai_final("done")])
    await run_retrieval(
        question="Q?",
        memory=_memory(graph=graph),
        limits=RetrievalAgentLimits(),
        prompt_text="user={USER_NAME} · agent={AGENT_NAME}",
        model=model,
        user_id=1,
        character_id="aria",
        user_name="Misho",
        agent_name="Aria",
    )
    assert model._seen[0][0].content == "user=Misho · agent=Aria"

    blank = _RecordingChatModel(responses=[_search_call(_q("q1")), ai_final("done")])
    await run_retrieval(
        question="Q?",
        memory=_memory(graph=graph),
        limits=RetrievalAgentLimits(),
        prompt_text="user={USER_NAME} · agent={AGENT_NAME}",
        model=blank,
        user_id=1,
        character_id="aria",
    )
    assert blank._seen[0][0].content == "user=the user · agent=the assistant"


@pytest.mark.asyncio
async def test_the_day_and_time_open_the_last_message_and_nothing_else() -> None:
    """A search told no day worked out a wrong one. The question is searched and kept as it is."""
    from langchain_core.messages import HumanMessage

    graph = _SlowFakeGraph(hits=[])
    model = _RecordingChatModel(responses=[ai_final("done")])
    result = await run_retrieval(
        question="What about tomorrow?", memory=_memory(graph=graph), limits=RetrievalAgentLimits(), prompt_text=_PROMPT,
        model=model, user_id=1, character_id="aria", history=[HumanMessage(content="hi")],
        now_line="Now (the house's time): Tuesday, December 22, 2026, 3:15 PM.")
    assert [m.content for m in model._seen[0][1:]] == [
        "hi", "Now (the house's time): Tuesday, December 22, 2026, 3:15 PM.\nWhat about tomorrow?"]
    assert "Now (the house's time)" not in model._seen[0][0].content
    # Nothing found by itself: the search made of the question holds no clock
    assert graph.search_calls and "house's time" not in str(graph.search_calls)
    assert "house's time" not in str(result.transcript)


async def _pick(responses: list, *, hits: list[dict] | None = None, turns: int = 3) -> tuple[object, _RecordingChatModel]:
    """A search that ends by picking the useful items, as the core's replies ask for it."""
    model = _RecordingChatModel(responses=responses)
    result = await run_retrieval(
        question="Q?",
        memory=_memory(graph=_SlowFakeGraph(hits=[_hit("e1", "Budget is $50"), _hit("e2", "Has a cat")]
                                            if hits is None else hits)),
        limits=RetrievalAgentLimits(max_agent_turns=turns),
        prompt_text=_PROMPT,
        model=model,
        user_id=1,
        character_id="aria",
        allow_abstain=True,
        pick_useful=True,
    )
    return result, model


def _useful_facts(result) -> list[str]:
    from hiro_memory.conversation.agent import present_accumulator

    return [item.payload["memory"] for item in result.useful_items(present_accumulator(result.accumulator))]


@pytest.mark.asyncio
async def test_pick_useful_shows_numbers_and_reads_the_picked_ones() -> None:
    result, model = await _pick([_search_call(_q("q1")), ai_text('{"useful": [2], "note": "They have a cat."}')])
    shown = model._seen[1][-1].content
    assert "- (1) Budget is $50" in shown and "- (2) Has a cat" in shown
    assert (result.useful, result.note) == (frozenset({2}), "They have a cat.")
    assert _useful_facts(result) == ["Has a cat"]
    assert result.accumulator.size() == 2  # what was found stays whole


@pytest.mark.asyncio
async def test_pick_useful_numbers_carry_on_across_searches() -> None:
    """The second search returns one item already shown: only the new one gets a line, with the next number."""
    graph = _SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])
    model = _RecordingChatModel(responses=[_search_call(_q("q1")), _search_call(_q("q2"), call_id="c2"),
                                           ai_text('{"useful": "1,2", "note": ""}')])
    original = graph.search_chunk_ids

    async def grows(query, **kwargs):
        out = await original(query, **kwargs)
        graph._hits.append(_hit("e2", "Has a cat"))
        return out

    graph.search_chunk_ids = grows
    result = await run_retrieval(
        question="Q?", memory=_memory(graph=graph), limits=RetrievalAgentLimits(), prompt_text=_PROMPT, model=model,
        user_id=1, character_id="aria", allow_abstain=True, pick_useful=True)
    second = model._seen[2][-1].content
    assert "- (2) Has a cat" in second and "Budget" not in second
    assert result.useful == frozenset({1, 2})


@pytest.mark.asyncio
async def test_pick_useful_out_of_searches_is_asked_for_its_form() -> None:
    result, model = await _pick([_search_call(_q("q1")), ai_final('{"useful": [], "note": ""}')], turns=1)
    assert model._seen[-1][-1].content == (
        "You have finished searching. Using ONLY what the searches above returned, give your final turn, in its form.")
    assert result.useful == frozenset() and _useful_facts(result) == []


@pytest.mark.asyncio
async def test_pick_useful_hands_over_everything_when_the_last_answer_cant_be_read(caplog) -> None:
    result, _ = await _pick([_search_call(_q("q1")), ai_text("The budget is $50.")])
    assert result.useful is None and result.note == ""
    assert _useful_facts(result) == ["Budget is $50", "Has a cat"]
    warned = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warned) == 1 and "last answer can't be read; all 2 item(s) handed over" in warned[0].getMessage()
    assert "budget is" not in warned[0].getMessage().lower()  # the reason, never the family's words


@pytest.mark.asyncio
async def test_pick_useful_warns_once_when_the_final_call_fails(caplog) -> None:
    class _FailsLast(_RecordingChatModel):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
            if self._seen:
                raise RuntimeError("provider down")
            return super()._generate(messages, stop, run_manager, **kwargs)

    result = await run_retrieval(
        question="Q?", memory=_memory(graph=_SlowFakeGraph(hits=[_hit("e1", "Budget is $50")])),
        limits=RetrievalAgentLimits(max_agent_turns=1), prompt_text=_PROMPT,
        model=_FailsLast(responses=[_search_call(_q("q1"))]), user_id=1, character_id="aria", allow_abstain=True,
        pick_useful=True)
    assert result.useful is None and _useful_facts(result) == ["Budget is $50"]
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1


@pytest.mark.asyncio
async def test_without_pick_useful_a_search_gives_everything_and_its_answer_as_written() -> None:
    """EvalHiro's runs: the question alone, no numbers shown, today's last message, and nothing read out of an answer in the form."""
    from hiro_memory.conversation.agent import MemoryRetriever

    form = '{"useful": [2], "note": "They have a cat."}'
    model = _RecordingChatModel(responses=[_search_call(_q("q1")), ai_final(form)])
    result = await MemoryRetriever.retrieve(
        "Q?", memory=_memory(graph=_SlowFakeGraph(hits=[_hit("e1", "Budget is $50"), _hit("e2", "Has a cat")])),
        limits=RetrievalAgentLimits(max_agent_turns=1), prompt_text=_PROMPT, model=model, user_id=1,
        character_id="aria")
    assert [m.content for m in model._seen[0][1:]] == ["Q?"]
    assert model._seen[1][3].content == (
        "## S1 -  (returned 2, new 2)\n#facts\n- Budget is $50\n- Has a cat\n\n(accumulated_total 2)")
    assert model._seen[1][-1].content == (
        "You have finished searching. Using ONLY what the searches above returned, give your final "
        "answer — concise, or 'No information available.' if the searches don't support one.")
    assert result.answer_text == form and result.useful is None and result.note == ""
    assert _useful_facts(result) == ["Budget is $50", "Has a cat"]
