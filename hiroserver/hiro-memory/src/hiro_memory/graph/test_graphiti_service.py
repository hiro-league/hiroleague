"""Bootstrap tests for GraphitiMemoryService.

Exercises REAL Graphiti + Kuzu construction and ``build_indices_and_constraints``
against a temp DB (no network). The LLM/embedder are stubs that assert they are
never called during bootstrap/init — only the driver should be touched.
"""

from __future__ import annotations

import typing
from types import SimpleNamespace

import pytest
from graphiti_core.embedder.client import EmbedderClient
from graphiti_core.llm_client.client import LLMClient
from graphiti_core.llm_client.config import LLMConfig, ModelSize
from graphiti_core.prompts.models import Message
from pydantic import BaseModel

from hiro_memory.graph import kuzu_registry
from hiro_memory.graph.graphiti_service import (
    GraphitiMemoryService,
    _registry_key,
    graphiti_db_path,
    is_kuzu_lock_error,
    read_graph_snapshot,
)


class _StubLLM(LLMClient):
    def __init__(self) -> None:
        super().__init__(LLMConfig())

    async def _generate_response(
        self,
        messages: list[Message],
        response_model: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        model_size: ModelSize = ModelSize.medium,
    ) -> dict[str, typing.Any]:
        raise AssertionError("LLM must not be called during bootstrap/init")


class _StubEmbedder(EmbedderClient):
    async def create(self, input_data: typing.Any) -> list[float]:
        raise AssertionError("embedder must not be called during bootstrap/init")


@pytest.mark.asyncio
async def test_bootstrap_initializes_against_real_kuzu(tmp_path) -> None:
    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
        assert svc.graphiti is not None
        assert db.parent.exists()  # workspace/knowledge/graph/ created
        # initialize is idempotent
        await svc.initialize()
    finally:
        await svc.close()
    # close is idempotent
    await svc.close()


class _SavingLLM(_StubLLM):
    """Answers a save's calls with two people and one fact, and keeps every prompt it was sent."""

    def __init__(self) -> None:
        super().__init__()
        self.prompts: list[tuple[str, str]] = []

    async def _generate_response(self, messages, response_model=None, max_tokens=1024, model_size=ModelSize.medium):
        name = response_model.__name__ if response_model else ""
        self.prompts.append((name, "\n".join(m.content for m in messages)))
        return {
            "ExtractedEntities": {"extracted_entities": [{"name": "Maro", "entity_type_id": 0},
                                                         {"name": "Judo", "entity_type_id": 0}]},
            "NodeResolutions": {"entity_resolutions": []},
            "ExtractedEdges": {"edges": [{"source_entity_name": "Maro", "target_entity_name": "Judo",
                                          "relation_type": "PRACTISES", "fact": "Maro practises judo"}]},
            "SummarizedEntities": {"summaries": []},
            "EdgeDuplicate": {"duplicate_facts": [], "contradicted_facts": []},
        }.get(name, {})


class _FlatEmbedder(EmbedderClient):
    async def create(self, input_data: typing.Any) -> list[float]:
        return [1.0] * 1024

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        return [[1.0] * 1024 for _ in input_data_list]


def _turns(word: str, day: int, count: int) -> str:
    """A save's text as the chat writes it: ``count`` turns, each a message and its reply."""
    return "\n".join(f"[2026-01-{day:02d} 09:{n:02d}] Maro: {word}-{n}\n[2026-01-{day:02d} 09:{n:02d}] Hiro (AI): Noted."
                     for n in range(count))


@pytest.mark.asyncio
async def test_a_memory_save_sends_its_own_turns_once_and_the_turns_just_before_them(tmp_path) -> None:
    """Fixed: Graphiti added the ten latest saves to a save's big prompts, the one being saved among them, so a save
    sent its own turns twice and up to nine older saves beside them. With no earlier turn at all, "he" lost who he is.
    The real Graphiti and Kuzu, a scripted LLM."""
    from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory

    llm = _SavingLLM()
    svc = GraphitiMemoryService(db_path=graphiti_db_path(tmp_path), llm_client=llm, embedder=_FlatEmbedder())
    memory = GraphitiConversationMemory(svc)

    async def save(word: str, day: int, count: int, character_id: str = "hiro") -> dict[str, str]:
        llm.prompts.clear()
        await memory.add(_turns(word, day, count), user_id=1, run_id="7", character_id=character_id, metadata={
            "message_id": word, "prerendered": True, "timestamp": f"2026-01-{day:02d}T09:30:00+00:00"})
        return {name: text for name, text in llm.prompts if name in ("ExtractedEntities", "ExtractedEdges")}

    try:
        first = await save("judo", 1, 8)
        await save("chess", 2, 8)
        await save("rowing", 3, 15)
        await save("piano", 4, 1)  # a pause closed this one after a single turn
        await save("aria", 5, 8, character_id="aria")
        last = await save("swim", 6, 8)
        again = await save("swim", 6, 8)  # a save tried again finds what its first try wrote
        for day in range(7, 19):
            await save(f"day{day}", day, 1)
        short = await save("late", 19, 1)
    finally:
        await svc.close()

    assert set(first) == set(last) == {"ExtractedEntities", "ExtractedEdges"}
    for text in first.values():
        assert text.count("judo-0") == 1
    for text in (*last.values(), *again.values()):
        before, own = text.split("MESSAGES>", 2)[1], text.split("MESSAGES>", 2)[2]
        assert (own.count("swim-0"), before.count("swim-0")) == (1, 0)
        # 8 + 15 + 1 turns, the oldest first
        assert 0 < before.index("chess-0") < before.index("rowing-0") < before.index("piano-0")
        assert "judo-0" not in text and "aria-0" not in text  # older turns, and another character's
    for text in short.values():  # single turns: never more than Graphiti's own ten saves
        assert [day for day in range(7, 19) if f"day{day}-0" in text] == list(range(9, 19))


@pytest.mark.asyncio
async def test_snapshot_empty_when_no_db(tmp_path) -> None:
    # No graph built → empty, and no DB file created (read must not have side effects).
    db = graphiti_db_path(tmp_path)
    # read_graph_snapshot returns a 4-tuple (the 4th is the entity→episode MENTIONS map).
    nodes, edges, chunk_to_document, _episode_mentions = await read_graph_snapshot(db)
    assert nodes == []
    assert edges == []
    assert chunk_to_document == {}
    assert not db.exists()


@pytest.mark.asyncio
async def test_snapshot_empty_graph_against_real_kuzu(tmp_path) -> None:
    # Build an empty graph (schema only), then snapshot → empty lists. Validates the
    # EntityNode/EntityEdge.get_by_group_ids read path against real Kuzu.
    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
    finally:
        await svc.close()
    nodes, edges, _chunk_to_document, _episode_mentions = await read_graph_snapshot(db)
    assert nodes == []
    assert edges == []


# --- Shared-Database registry: the kuzu_issue.md regression + sharing/refcount ---


@pytest.mark.asyncio
async def test_snapshot_while_service_open_shares_driver(tmp_path) -> None:
    """Regression for docs/kuzu_issue.md: reading the Graph snapshot WHILE a service
    holds the graph open used to throw "Could not set lock on file" (a 2nd Database).
    Now every consumer shares ONE driver, so the snapshot succeeds mid-hold and the
    registry refcount returns to 1 after it."""
    db = graphiti_db_path(tmp_path)
    key = _registry_key(db)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
        assert kuzu_registry._refcount(key) == 1
        # Service still open (driver held) → snapshot must NOT raise a lock error.
        nodes, edges, _, _ = await read_graph_snapshot(db)
        assert nodes == [] and edges == []
        # Snapshot reused the shared driver and released it → back to just the service.
        assert kuzu_registry._refcount(key) == 1
    finally:
        await svc.close()
    assert kuzu_registry._active_keys() == []  # last release freed the file lock


@pytest.mark.asyncio
async def test_snapshot_reads_on_dedicated_connection(tmp_path) -> None:
    """3b (docs/kuzu-shared-database-design.md §8, option b): the snapshot reads on its
    OWN AsyncConnection over the shared Database, so it must NOT touch the shared writer
    driver's ``client``. Guards against regressing to a shared-client swap (which would
    re-introduce read/write head-of-line blocking on the writer's pool=1 connection)."""
    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
        writer_client = svc.graphiti.driver.client  # the pinned pool=1 writer connection
        nodes, edges, _, _ = await read_graph_snapshot(db)
        assert nodes == [] and edges == []
        # The writer's connection object is untouched — the snapshot used its own.
        assert svc.graphiti.driver.client is writer_client
    finally:
        await svc.close()
    assert kuzu_registry._active_keys() == []


@pytest.mark.asyncio
async def test_two_services_same_path_share_one_driver(tmp_path) -> None:
    db = graphiti_db_path(tmp_path)
    key = _registry_key(db)
    a = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    b = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        # ONE shared kuzu.Database → the exact same driver object behind both services.
        assert a.graphiti.driver is b.graphiti.driver
        assert kuzu_registry._refcount(key) == 2
    finally:
        await a.close()
        assert kuzu_registry._refcount(key) == 1  # b still holds it → driver alive
        await b.close()
    assert kuzu_registry._active_keys() == []


def test_is_kuzu_lock_error_predicate() -> None:
    assert is_kuzu_lock_error(RuntimeError("IO exception: Could not set lock on file X"))
    assert not is_kuzu_lock_error(RuntimeError("some unrelated failure"))


@pytest.mark.asyncio
async def test_remove_episodes_skips_missing_ids(tmp_path) -> None:
    """The eval-reset primitive: removing ids absent from the graph (first run /
    partial prior run) is a no-op, not an error — ``remove_episode``'s
    NodeNotFoundError is swallowed and the returned count reflects only real
    deletions. Runs against an empty real Kuzu graph (no LLM/embedder needed)."""
    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        removed = await svc.remove_episodes(["does-not-exist-1", "does-not-exist-2"])
    finally:
        await svc.close()
    assert removed == 0


@pytest.mark.asyncio
async def test_remove_episodes_by_document_scopes_by_source_description(
    tmp_path, monkeypatch
) -> None:
    """Scope-based wipe: filters the group's episodes by ``source_description ==
    document_id`` (the field ingest stamps), pages through them, and delegates ONLY
    the matched uuids to ``remove_episodes`` — independent of any corpus file. Guards
    the eval-reset bug where the graph wipe was keyed off the current file's ids and
    stranded a prior, larger run's episodes.

    The graph read/delete primitives are stubbed so the filtering/paging/delegation
    logic is tested without Kuzu writes (raw ``node.save`` in-test segfaults Kuzu's
    native teardown on Windows; the real read/delete paths run constantly in ingest)."""
    from types import SimpleNamespace

    from graphiti_core.nodes import EpisodicNode

    from hiro_memory.graph import graphiti_service as gsvc_mod

    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())

    # Two pages of 2: forces the uuid_cursor paging loop, with docA/docB interleaved
    # across the page boundary so a single-page read would miss "a3".
    pages = [
        [
            SimpleNamespace(uuid="a1", source_description="docA"),
            SimpleNamespace(uuid="b1", source_description="docB"),
        ],
        [
            SimpleNamespace(uuid="a3", source_description="docA"),
        ],
    ]

    async def _fake_get(cls, driver, group_ids, limit=None, uuid_cursor=None):
        # First call (no cursor) → full page 0 (len == page → loop continues);
        # second call (cursor at page-0 tail) → page 1; then empty.
        if uuid_cursor is None:
            return list(pages[0])
        if uuid_cursor == "b1":
            return list(pages[1])
        return []

    # Shrink the page to 2 so page-0 fills exactly and the uuid_cursor loop fires.
    monkeypatch.setattr(gsvc_mod, "_EPISODE_WIPE_PAGE", 2)
    monkeypatch.setattr(EpisodicNode, "get_by_group_ids", classmethod(_fake_get))

    captured: list[str] = []

    async def _fake_remove(uuids):
        captured.extend(uuids)
        return len(uuids)

    monkeypatch.setattr(svc, "remove_episodes", _fake_remove)

    try:
        removed = await svc.remove_episodes_by_document("docA")
    finally:
        await svc.close()

    # Only docA across BOTH pages; docB skipped; cursor paging reached a3.
    assert captured == ["a1", "a3"]
    assert removed == 2


# --- memory Phase 2: group-scoped read/write primitives ---


@pytest.mark.asyncio
async def test_list_facts_and_group_ids_empty_graph(tmp_path) -> None:
    """On a freshly-built (schema-only) graph the memory read primitives return empty,
    not raise: ``list_facts`` (no edges → GroupsEdgesNotFoundError → []) and
    ``list_group_ids`` (DISTINCT over an empty Episodic table → []). Validates the real
    Kuzu read path on a dedicated connection."""
    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
        assert await svc.list_facts(["mem_1_aria"]) == []
        assert await svc.list_group_ids("mem_1_") == []
    finally:
        await svc.close()


@pytest.mark.asyncio
async def test_list_facts_no_db_file_is_empty(tmp_path) -> None:
    """No graph built → ``list_facts`` returns [] without creating the DB (read must have
    no side effects, like the snapshot)."""
    db = graphiti_db_path(tmp_path)
    svc = object.__new__(GraphitiMemoryService)
    svc._db_path = db  # type: ignore[attr-defined]
    svc._query_timeout_s = 60  # type: ignore[attr-defined]
    assert await svc.list_facts(["mem_1_aria"]) == []
    assert await svc.list_group_ids("mem_1_") == []
    assert not db.exists()


@pytest.mark.asyncio
async def test_clear_group_uses_group_scoped_clear_data(tmp_path, monkeypatch) -> None:
    """``clear_group`` counts the group's episodes (for the metric) then delegates the wipe to
    graphiti's group-scoped Kuzu op ``driver.graph_ops.clear_data(group_ids=[...])`` — which
    deletes RelatesToNode_ + Entity + Episodic + Community for the group (no orphan fact nodes
    left). Critically it must be GROUP-SCOPED, not a whole-DB wipe. clear_data stubbed (no real
    Kuzu deletes)."""
    from graphiti_core.nodes import EpisodicNode

    from hiro_memory.graph import graphiti_service as gsvc_mod

    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())

    pages = [
        [SimpleNamespace(uuid="m1"), SimpleNamespace(uuid="m2")],
        [SimpleNamespace(uuid="m3")],
    ]

    async def _fake_get(cls, driver, group_ids, limit=None, uuid_cursor=None):
        if uuid_cursor is None:
            return list(pages[0])
        if uuid_cursor == "m2":
            return list(pages[1])
        return []

    monkeypatch.setattr(gsvc_mod, "_EPISODE_WIPE_PAGE", 2)
    monkeypatch.setattr(EpisodicNode, "get_by_group_ids", classmethod(_fake_get))

    await svc.initialize()  # so the real driver (and driver.graph_ops) exists to patch
    captured: dict[str, object] = {}

    async def _fake_clear(executor, group_ids=None):
        captured["group_ids"] = group_ids

    monkeypatch.setattr(svc._graphiti.driver.graph_ops, "clear_data", _fake_clear)

    try:
        removed = await svc.clear_group("mem_42_aria")
    finally:
        await svc.close()

    # GROUP-SCOPED wipe (never a whole-DB delete that would erase other groups).
    assert captured["group_ids"] == ["mem_42_aria"]
    assert removed == 3  # episode count reported for the caller's metric


@pytest.mark.asyncio
async def test_delete_facts_filters_blanks_and_delegates(tmp_path, monkeypatch) -> None:
    """``delete_facts`` drops blank ids and delegates the rest to
    ``EntityEdge.delete_by_uuids`` under the write lock. Empty input is a no-op."""
    from graphiti_core.edges import EntityEdge

    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())

    captured: dict[str, list[str]] = {}

    async def _fake_delete(cls, driver, uuids):
        captured["uuids"] = list(uuids)

    monkeypatch.setattr(EntityEdge, "delete_by_uuids", classmethod(_fake_delete))

    try:
        assert await svc.delete_facts([]) == 0  # no-op
        n = await svc.delete_facts(["e1", "e2", ""])
    finally:
        await svc.close()

    assert captured["uuids"] == ["e1", "e2"]  # blank filtered out
    assert n == 2


def test_apply_query_timeout_sets_ms_and_is_best_effort() -> None:
    """graph.query_timeout_s → Kuzu's per-query ceiling (the checkpoint-freeze bound).

    Seconds are converted to ms; 0/negative = unlimited (skip); a client failure is
    swallowed with a warning (hardening must never block opening the graph)."""
    from hiro_memory.graph.graphiti_service import _apply_query_timeout

    class _Client:
        def __init__(self, fail: bool = False) -> None:
            self.calls: list[int] = []
            self._fail = fail

        def set_query_timeout(self, ms: int) -> None:
            if self._fail:
                raise RuntimeError("boom")
            self.calls.append(ms)

    c = _Client()
    _apply_query_timeout(c, 60)
    assert c.calls == [60_000]

    c2 = _Client()
    _apply_query_timeout(c2, 0)  # 0 = unlimited → no call
    _apply_query_timeout(None, 60)  # missing client → no crash
    assert c2.calls == []

    _apply_query_timeout(_Client(fail=True), 30)  # raises inside → swallowed


_ALL_FTS = [
    ("Episodic", "episode_content"),
    ("Entity", "node_name_and_summary"),
    ("Community", "community_name"),
    ("RelatesToNode_", "edge_name_and_fact"),
]


@pytest.mark.asyncio
async def test_search_before_any_ingest_creates_fts_indices(tmp_path, monkeypatch) -> None:
    """Regression (Simone, Nov 7, 2026): memory recall ran before the first ingest, when
    ``initialize()`` had never created the Kuzu FTS indices, so every search failed with
    "Table RelatesToNode_ doesn't have an index with name edge_name_and_fact". The search
    path must create the missing indices BEFORE the graphiti query runs."""
    from hiro_memory.graph import graphiti_service
    from hiro_memory.graph.graphiti_ingest import missing_fts_indices

    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    seen_missing: list[list[tuple[str, str]]] = []

    async def _fake_search(graphiti, query, **kwargs):
        # Runs where graphiti's QUERY_FTS_INDEX would — record what is missing right then.
        seen_missing.append(await missing_fts_indices(graphiti.driver))
        return "expansion"

    monkeypatch.setattr(graphiti_service, "_search_chunk_ids", _fake_search)
    try:
        driver = svc.graphiti.driver
        assert await missing_fts_indices(driver) == _ALL_FTS  # fresh DB, never initialized
        assert await svc.search_chunk_ids("Maro", group_id="mem_1_hiro") == "expansion"
        assert seen_missing == [[]]
        # Second search: indices already there → nothing to create, still searches.
        assert await svc.search_chunk_ids("Maro", group_id="mem_1_hiro") == "expansion"
        assert seen_missing == [[], []]
    finally:
        await svc.close()


@pytest.mark.asyncio
async def test_ensure_fts_indices_recreates_only_the_missing_one(tmp_path) -> None:
    """A rebuild that DROPs an index and then fails its CREATE leaves that one index gone;
    ``ensure_fts_indices`` re-creates just it and leaves the others alone."""
    from hiro_memory.graph.graphiti_ingest import (
        ensure_fts_indices,
        missing_fts_indices,
    )

    db = graphiti_db_path(tmp_path)
    svc = GraphitiMemoryService(db_path=db, llm_client=_StubLLM(), embedder=_StubEmbedder())
    try:
        await svc.initialize()
        driver = svc.graphiti.driver
        assert await missing_fts_indices(driver) == []
        await driver.execute_query("CALL DROP_FTS_INDEX('RelatesToNode_', 'edge_name_and_fact');")
        assert await missing_fts_indices(driver) == [("RelatesToNode_", "edge_name_and_fact")]
        assert await ensure_fts_indices(driver) == [("RelatesToNode_", "edge_name_and_fact")]
        assert await missing_fts_indices(driver) == []
        assert await ensure_fts_indices(driver) == []  # idempotent
    finally:
        await svc.close()
