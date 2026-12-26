"""Tests for AgentManager hot-reloading STT when the transcription profile Hiro listens with changes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio

from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from hirocli.runtime.agent_graph import ChatAgentGraph
from hirocli.runtime.agent_manager import AgentManager
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hirocli.runtime.preference_reactor import PreferenceReactor
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime


@pytest_asyncio.fixture(autouse=True)
async def _bus_attached_to_loop():
    bus = get_domain_event_bus()
    bus.reset()
    bus.attach_loop(asyncio.get_running_loop())
    yield
    bus.reset()


async def _until(done: Callable[[], bool], timeout: float = 5.0) -> None:
    """Wait until a reload has landed, polling. A fixed sleep (0.08 to 0.1 s) was sometimes too short with every core
    busy (tests in parallel); the asserts after this fail if it never lands."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not done():
        if loop.time() >= deadline:
            return
        await asyncio.sleep(0.01)


def _stt_double(tag: str):
    return SimpleNamespace(tag=tag, is_available=lambda: True)


def _memory_double(tag: str):
    return SimpleNamespace(tag=tag)


def _make_agent_manager(workspace_path: Path) -> AgentManager:
    """Construct an AgentManager wired against a real reactor + preferences runtime.

    Skips ``AgentManager.__init__``: it needs a CommunicationManager / loop that
    aren't relevant to the reload path under test. We assemble just enough state
    by hand: workspace path, preferences runtime, reactor, and a graph holder.
    """
    runtime = WorkspacePreferencesRuntime(workspace_path)
    reactor = PreferenceReactor(workspace_path)
    ctx = SimpleNamespace(
        workspace_path=workspace_path,
        preferences=runtime,
        preference_reactor=reactor,
    )
    mgr = AgentManager.__new__(AgentManager)
    mgr._ctx = ctx
    mgr._comm = None
    mgr._tool_registry = None
    mgr._lc_agent_tools = None
    mgr._stt = _stt_double("initial")
    mgr._memory = None
    mgr._retiring = set()
    mgr._stopped = asyncio.Event()
    mgr._vision = None
    mgr._credentials = None
    mgr._checkpointer = None
    mgr._compiled_cache = {}
    mgr._compiled_cache_max = 24
    mgr._providers_change_lock = asyncio.Lock()
    mgr._graph = ChatAgentGraph(
        make_agent_services(
            workspace_path,
            stt=mgr._stt,
            memory=mgr._memory,
            preferences=runtime,
        )
    )
    return mgr


@pytest.mark.asyncio
async def test_another_listening_model_swaps_stt_on_manager_and_graph(
    tmp_path: Path,
) -> None:
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor

    new_stt = _stt_double("rebuilt")
    rebuilds: list[Path] = []

    def fake_create_stt_service(workspace_path: Path, *, prefs=None):
        rebuilds.append(workspace_path)
        return new_stt

    try:
        reactor.on_change(
            "llm.listen_profile",
            mgr._reload_stt_on_change,
            key="agent.stt",
            debounce_ms=10,
        )
        reactor.on_change("listen.profiles", mgr._reload_stt_on_change, key="agent.listen-profiles", debounce_ms=10)

        with patch(
            "hirocli.services.stt.create_stt_service",
            side_effect=fake_create_stt_service,
        ):
            profile = {"label": "Listen", "model": "openai:gpt-4o-transcribe"}
            mgr._ctx.preferences.update_many({"listen.profiles.listen": profile, "llm.listen_profile": "listen"})
            # A pick and its new profile are two settings: each rebuilds
            await _until(lambda: len(rebuilds) == 2)
            built = len(rebuilds)
            # Read at each voice message: they rebuild nothing
            profile |= {"languages": ["en-US"], "max_cost_day": 2.0}
            mgr._ctx.preferences.update_many({"listen.profiles.listen": profile})
            await asyncio.sleep(0.05)
            assert len(rebuilds) == built
            profile |= {"model": "openai:gpt-4o-mini-transcribe"}
            mgr._ctx.preferences.update_many({"listen.profiles.listen": profile})
            await _until(lambda: len(rebuilds) == built + 1)

        assert mgr._stt is new_stt
        assert mgr._graph.services.stt is new_stt
    finally:
        reactor.close()


@pytest.mark.asyncio
async def test_providers_changed_event_reloads_stt_and_clears_compiled_cache(
    tmp_path: Path,
) -> None:
    """Domain ``PROVIDERS_CHANGED`` reloads STT + memory bindings + cache bust (no TTS service since
    Phase 7b step 5: voice replies resolve their voice profile per turn)."""
    secrets: dict[tuple[str, str], str] = {}
    mgr = _make_agent_manager(tmp_path)
    mgr._credentials = CredentialStore(tmp_path, "ws-test", _test_secrets=secrets)
    mgr._compiled_cache["dummy"] = object()
    new_stt = _stt_double("after-providers-stt")
    new_memory = _memory_double("after-providers-memory")
    stt_rebuilds: list[Path] = []
    memory_rebuilds: list[Path] = []

    def fake_create_stt_service(workspace_path: Path, *, prefs=None):
        stt_rebuilds.append(workspace_path)
        return new_stt

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        memory_rebuilds.append(workspace_path)
        return new_memory

    with (
        patch(
            "hirocli.services.stt.create_stt_service",
            side_effect=fake_create_stt_service,
        ),
        patch(
            "hirocli.services.memory.create_memory_service",
            side_effect=fake_create_memory_service,
        ),
    ):
        bus = get_domain_event_bus()
        bus.subscribe(DomainEventType.PROVIDERS_CHANGED, mgr._handle_providers_changed)
        try:
            bus.publish(
                DomainEvent(
                    type=DomainEventType.PROVIDERS_CHANGED,
                    workspace_path=tmp_path,
                    payload={"reason": "test"},
                ),
            )
            await _until(lambda: mgr._memory is new_memory)  # the handler's last step
        finally:
            bus.unsubscribe(DomainEventType.PROVIDERS_CHANGED, mgr._handle_providers_changed)

    assert mgr._compiled_cache == {}
    assert stt_rebuilds == [tmp_path]
    assert memory_rebuilds == [tmp_path]
    assert mgr._stt is new_stt
    assert mgr._graph.services.stt is new_stt
    assert mgr._memory is new_memory
    assert mgr._graph.services.memory is new_memory


@pytest.mark.asyncio
async def test_memory_model_preferences_swap_memory_on_manager_and_graph(
    tmp_path: Path,
) -> None:
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor

    new_memory = _memory_double("rebuilt-memory")
    rebuilds: list[tuple[Path, object | None]] = []

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        rebuilds.append((workspace_path, credential_store))
        return new_memory

    try:
        reactor.on_change(
            "memory",
            mgr._reload_memory_on_change,
            key="agent.memory",
            debounce_ms=10,
        )

        with patch(
            "hirocli.services.memory.create_memory_service",
            side_effect=fake_create_memory_service,
        ):
            # memory.enabled defaults to True — must flip for an effective change / reload.
            mgr._ctx.preferences.update_many({"memory.enabled": False})
            await _until(lambda: mgr._memory is new_memory)

        assert rebuilds == [(tmp_path, None)]
        assert mgr._memory is new_memory
        assert mgr._graph.services.memory is new_memory
    finally:
        reactor.close()


@pytest.mark.asyncio
async def test_graph_engine_change_reloads_memory(
    tmp_path: Path,
) -> None:
    # Memory rides the shared Graphiti engine, so a top-level ``graph.*`` change must rebuild
    # the memory service (mem0 → Graphiti, Phase 5) — the engine config is baked in at build.
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor

    new_memory = _memory_double("rebuilt-memory-tuning")
    rebuilds: list[Path] = []

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        rebuilds.append(workspace_path)
        return new_memory

    try:
        reactor.on_change(
            "graph",
            mgr._reload_memory_on_change,
            key="agent.graph-memory",
            debounce_ms=10,
        )

        with patch(
            "hirocli.services.memory.create_memory_service",
            side_effect=fake_create_memory_service,
        ):
            mgr._ctx.preferences.update(
                "graph.search_recipe",
                "mmr",
            )
            await _until(lambda: mgr._memory is new_memory)

        assert rebuilds == [tmp_path]
        assert mgr._memory is new_memory
        assert mgr._graph.services.memory is new_memory
    finally:
        reactor.close()


_PROFILE = {"label": "Chat", "model": "openai:gpt-6-luna"}


@pytest.mark.asyncio
async def test_chat_profile_change_evicts_compiled_cache(
    tmp_path: Path,
) -> None:
    # Phase 7b step 5: the chat job's AI profile pick replaced llm.default_tuning_profile.
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor
    mgr._compiled_cache["cached"] = object()

    try:
        reactor.on_change(
            "llm.chat_profile",
            mgr._evict_compiled_cache_on_llm_tuning_change,
            key="agent.chat-cache",
            debounce_ms=10,
        )

        mgr._ctx.preferences.update_many({"ai.profiles.p1": _PROFILE, "llm.chat_profile": "p1"})
        await _until(lambda: not mgr._compiled_cache)

        assert mgr._compiled_cache == {}
    finally:
        reactor.close()


@pytest.mark.asyncio
async def test_ai_profile_edit_rebuilds_memory_only_for_a_job_profile(
    tmp_path: Path,
) -> None:
    # An edited AI profile must take effect like a tuning-profile edit did: chat graphs dropped, and
    # the memory service rebuilt when one of Hiro's jobs uses the profile (not for an unused one).
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor
    mgr._ctx.preferences.update_many(
        {"ai.profiles.job": _PROFILE, "ai.profiles.other": _PROFILE, "graph.extraction_profile": "job"}
    )
    rebuilds: list[Path] = []

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        rebuilds.append(workspace_path)
        return _memory_double("rebuilt")

    try:
        reactor.on_change("ai.profiles", mgr._reload_ai_profiles_on_change, key="agent.ai-profiles", debounce_ms=10)
        with (
            patch("hirocli.services.memory.create_memory_service", side_effect=fake_create_memory_service),
            patch.object(mgr, "_build_knowledge_subgraph", return_value=None),
        ):
            mgr._compiled_cache["cached"] = object()
            # The admin writes a whole profile by path (ai.profiles.<id>).
            mgr._ctx.preferences.update("ai.profiles.other", {**_PROFILE, "temperature": 0.1})
            await _until(lambda: not mgr._compiled_cache)  # the handler decides on a rebuild right after
            assert rebuilds == []
            assert mgr._compiled_cache == {}

            mgr._ctx.preferences.update("ai.profiles.job", {**_PROFILE, "temperature": 0.1})
            await _until(lambda: rebuilds == [tmp_path])
            assert rebuilds == [tmp_path]
    finally:
        reactor.close()


@pytest.mark.asyncio
async def test_a_default_profile_change_rebuilds_what_the_background_jobs_feed(tmp_path: Path) -> None:
    # The background jobs with no profile of their own run on the default profile: memory and the knowledge subgraph
    # build their models once, so a new pick (and an edit of the profile it names) rebuilds them, as a chat pick did.
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor
    mgr._ctx.preferences.update_many({"ai.profiles.bg": _PROFILE, "ai.profiles.other": _PROFILE})
    rebuilds: list[Path] = []
    subgraphs: list[object] = []

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        rebuilds.append(workspace_path)
        return _memory_double("rebuilt")

    def fake_subgraph():
        subgraphs.append(object())
        return subgraphs[-1]

    try:
        reactor.on_change("llm.background_profile", mgr._reload_background_profile_on_change,
                          key="agent.background-profile", debounce_ms=10)
        reactor.on_change("ai.profiles", mgr._reload_ai_profiles_on_change, key="agent.ai-profiles", debounce_ms=10)
        with (
            patch("hirocli.services.memory.create_memory_service", side_effect=fake_create_memory_service),
            patch.object(mgr, "_build_knowledge_subgraph", side_effect=fake_subgraph),
        ):
            mgr._compiled_cache["cached"] = object()
            mgr._ctx.preferences.update("llm.background_profile", "bg")
            await _until(lambda: rebuilds == [tmp_path] and len(subgraphs) == 1)
            assert mgr._compiled_cache == {}
            assert mgr._graph.services.knowledge_subgraph is subgraphs[0]

            # The profile it names is one a job uses now: editing it rebuilds them too.
            mgr._ctx.preferences.update("ai.profiles.bg", {**_PROFILE, "temperature": 0.1})
            await _until(lambda: len(rebuilds) == 2)
            assert len(rebuilds) == 2
    finally:
        reactor.close()


@pytest.mark.asyncio
async def test_providers_changed_event_ignored_for_other_workspace(
    tmp_path: Path,
) -> None:
    secrets: dict[tuple[str, str], str] = {}
    mgr = _make_agent_manager(tmp_path)
    mgr._credentials = CredentialStore(tmp_path, "ws-test", _test_secrets=secrets)
    mgr._compiled_cache["keep"] = object()
    initial_stt = mgr._stt
    initial_memory = mgr._memory

    with (
        patch(
            "hirocli.services.stt.create_stt_service",
            side_effect=lambda *a, **k: _stt_double("should-not-run"),
        ),
        patch(
            "hirocli.services.memory.create_memory_service",
            side_effect=lambda *a, **k: _memory_double("should-not-run"),
        ),
    ):
        bus = get_domain_event_bus()
        bus.subscribe(DomainEventType.PROVIDERS_CHANGED, mgr._handle_providers_changed)
        try:
            other = tmp_path / "other_ws"
            other.mkdir()
            bus.publish(
                DomainEvent(
                    type=DomainEventType.PROVIDERS_CHANGED,
                    workspace_path=other,
                    payload={},
                ),
            )
            await asyncio.sleep(0.06)
        finally:
            bus.unsubscribe(DomainEventType.PROVIDERS_CHANGED, mgr._handle_providers_changed)

    assert "keep" in mgr._compiled_cache
    assert mgr._stt is initial_stt
    assert mgr._memory is initial_memory


@pytest.mark.asyncio
async def test_unrelated_preference_change_does_not_reload_stt_or_memory(
    tmp_path: Path,
) -> None:
    mgr = _make_agent_manager(tmp_path)
    reactor: PreferenceReactor = mgr._ctx.preference_reactor
    initial_stt = mgr._stt
    initial_memory = mgr._memory

    stt_rebuilds: list[Path] = []
    memory_rebuilds: list[Path] = []

    def fake_create_stt_service(workspace_path: Path, *, prefs=None):
        stt_rebuilds.append(workspace_path)
        return _stt_double("rebuilt")

    def fake_create_memory_service(workspace_path: Path, prefs, *, credential_store=None):
        memory_rebuilds.append(workspace_path)
        return _memory_double("rebuilt")

    try:
        reactor.on_change(
            "llm.listen_profile",
            mgr._reload_stt_on_change,
            key="agent.stt",
            debounce_ms=10,
        )
        reactor.on_change("listen.profiles", mgr._reload_stt_on_change, key="agent.listen-profiles", debounce_ms=10)
        reactor.on_change(
            "memory",
            mgr._reload_memory_on_change,
            key="agent.memory",
            debounce_ms=10,
        )

        with (
            patch(
                "hirocli.services.stt.create_stt_service",
                side_effect=fake_create_stt_service,
            ),
            patch(
                "hirocli.services.memory.create_memory_service",
                side_effect=fake_create_memory_service,
            ),
        ):
            mgr._ctx.preferences.update("chat.max_messages", 9)
            await asyncio.sleep(0.05)

        assert stt_rebuilds == []
        assert memory_rebuilds == []
        assert mgr._stt is initial_stt
        assert mgr._memory is initial_memory
    finally:
        reactor.close()


# -- memory through a settings change and a stop (Ground B) ----------------------------------------------------------


class _ClosingMemory:
    """A memory double that records its close and the limit it was given; ``hold`` keeps a save running."""

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.closed_with: list[float | None] = []
        self.hold: asyncio.Event | None = None
        self.saves_in_progress = 0

    async def close(self, *, wait_s: float | None = None) -> int:
        if self.hold is not None:
            await self.hold.wait()
        self.closed_with.append(wait_s)
        return 0


@pytest.mark.asyncio
async def test_a_memory_change_builds_the_new_memory_before_the_old_one_closes(tmp_path: Path) -> None:
    mgr = _make_agent_manager(tmp_path)
    old, new = _ClosingMemory("old"), _ClosingMemory("new")
    old.hold = asyncio.Event()  # a save still running in the old memory
    mgr._memory = old
    with patch("hirocli.services.memory.create_memory_service", return_value=new):
        assert await mgr._attach_new_memory_service(context="test")
    # New turns already save to the new memory; the old one closes only once its save is done
    assert mgr._memory is new and mgr._graph.services.memory is new
    assert old in mgr._retiring and old.closed_with == []
    old.hold.set()
    await _until(lambda: old not in mgr._retiring)
    assert old.closed_with == [None]  # as long as its saves take


@pytest.mark.asyncio
async def test_a_memory_that_cant_be_built_leaves_the_one_in_use(tmp_path: Path) -> None:
    mgr = _make_agent_manager(tmp_path)
    old = _ClosingMemory("old")
    mgr._memory = old
    mgr._graph.services.memory = old
    with patch("hirocli.services.memory.create_memory_service", side_effect=ValueError("no embedding key")):
        assert not await mgr._attach_new_memory_service(context="test")
    assert mgr._memory is old and mgr._graph.services.memory is old and old.closed_with == []


@pytest.mark.asyncio
async def test_a_stop_closes_every_memory_within_its_limit(tmp_path: Path) -> None:
    from hirocli.runtime.agent_manager import MEMORY_STOP_WAIT_S

    mgr = _make_agent_manager(tmp_path)
    current, retiring = _ClosingMemory("current"), _ClosingMemory("retiring")
    mgr._memory = current
    mgr._retiring.add(retiring)
    mgr._ctx.memory_service = current
    await mgr._close_memories_at_stop()
    assert current.closed_with == [MEMORY_STOP_WAIT_S] and retiring.closed_with == [MEMORY_STOP_WAIT_S]
    assert mgr._memory is None and mgr._ctx.memory_service is None


class _GraphSavingSlowly:
    """A graph whose saves take a moment; it says whether it was closed with a save still running."""

    observability = "ledger"

    def __init__(self) -> None:
        self.saving = 0
        self.saved = 0
        self.closed = False
        self.closed_under_a_save = False

    async def ingest_chunks(self, episodes: Any, *, source_role: str, group_id: str, **kwargs: Any) -> Any:
        self.saving += 1
        try:
            await asyncio.sleep(0.03)
            self.saved += 1
            return SimpleNamespace(edges_total=1, entities_total=0, tokens_input=0, tokens_output=0)
        finally:
            self.saving -= 1

    async def close(self) -> None:
        self.closed_under_a_save = self.saving > 0
        self.closed = True


async def _turn_saves(mgr: AgentManager, i: int) -> None:
    """What a turn's memory step does: save to the memory in use now."""
    memory = mgr._graph.services.memory
    assert memory is not None  # memory is never off while it changes
    await memory.add(f"turn {i}", user_id=1, run_id=f"r{i}", character_id="hiro", metadata={"message_id": f"m{i}"})


@pytest.mark.asyncio
async def test_a_memory_setting_changed_again_and_again_while_saves_run_fails_no_save(tmp_path: Path) -> None:
    from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory

    mgr = _make_agent_manager(tmp_path)
    graphs = [_GraphSavingSlowly() for _ in range(15)]
    memories = [GraphitiConversationMemory(g) for g in graphs]
    mgr._memory = memories[0]
    mgr._graph.services.memory = memories[0]

    async def changes() -> None:
        for memory in memories[1:]:
            with patch("hirocli.services.memory.create_memory_service", return_value=memory):
                assert await mgr._attach_new_memory_service(context="test")
            await asyncio.sleep(0.01)

    async def turns() -> None:
        saves = []
        for i in range(150):
            saves.append(asyncio.create_task(_turn_saves(mgr, i)))
            await asyncio.sleep(0.001)
        await asyncio.gather(*saves)  # one save refused on a closing memory would raise here

    await asyncio.gather(changes(), turns())
    await _until(lambda: not mgr._retiring)
    assert sum(g.saved for g in graphs) == 150
    assert all(g.closed and not g.closed_under_a_save for g in graphs[:-1])  # each closed once its saves were done
    assert not graphs[-1].closed and mgr._memory is memories[-1]


@pytest.mark.asyncio
async def test_a_stop_during_saves_lets_each_save_finish_before_its_memory_closes(tmp_path: Path) -> None:
    from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory

    mgr = _make_agent_manager(tmp_path)
    graph = _GraphSavingSlowly()
    memory = GraphitiConversationMemory(graph)
    mgr._memory = memory
    mgr._graph.services.memory = memory
    mgr._ctx.memory_service = memory
    saves = [asyncio.create_task(_turn_saves(mgr, i)) for i in range(20)]
    await asyncio.sleep(0)
    await mgr._close_memories_at_stop()
    assert graph.saved == 20 and graph.closed and not graph.closed_under_a_save  # each saved once, before the stop
    await asyncio.gather(*saves)
