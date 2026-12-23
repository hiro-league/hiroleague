"""Memory service factory."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from hiro_commons.log import Logger

from hirocli.domain.memory import MemoryService

if TYPE_CHECKING:
    from hirocli.domain.credential_store import CredentialStore
    from hirocli.domain.preferences import WorkspacePreferences

log = Logger.get("SVC.MEMORY")


def create_memory_service(
    workspace_path: Path,
    prefs: "WorkspacePreferences",
    *,
    credential_store: "CredentialStore | None" = None,
) -> MemoryService | None:
    """Build the long-term conversation-memory service when enabled.

    Memory now rides the shared **Graphiti** graph brain (mem0 → Graphiti, Phase 3): a
    :class:`GraphitiConversationMemory` over a per-workspace :class:`GraphitiMemoryService`,
    isolated per ``(user, character)`` group. Gated by ``memory.enabled``; the engine is
    configured by the shared graph preferences (extraction model + embedder), NOT the
    knowledge-graph *retrieval* backend toggle — so memory builds even when graph retrieval
    is off (``require_backend=False``). Returns ``None`` (with one line that says why) when
    memory is off or the engine can't be built yet: no model to extract with (INFO: a new install
    before its AI key), or no embedding profile picked (WARNING). Neither is a failure: memory is on as shipped, before any AI key is added, and
    a key gives a chat model before an embedding model is picked. The server starts, Hiro answers
    without remembering, and a later settings change builds memory (``AgentManager``'s reactors).
    """
    memory_prefs = getattr(prefs, "memory", None)
    if not getattr(memory_prefs, "enabled", False):
        log.info("Memory service disabled by preferences")
        return None

    try:
        from hirocli.services.knowledge.graph_factory import NoGraphEmbedder, build_graph_service
    except ImportError as exc:
        log.warning(
            "Memory service unavailable - graphiti-core / kuzu not installed",
            error=str(exc),
        )
        return None

    try:
        graph_service = build_graph_service(
            prefs,
            workspace_path,
            credential_store=credential_store,
            require_backend=False,
            # No on_usage override: the client uses graphiti's default
            # ``record_episode_llm_usage`` sink, so the memory write's extraction tokens are
            # priced on the per-operation Graph-Runs sub-rows nested under ``memory_out``
            # (not lumped onto the parent row — avoids double-counting in the turn total).
        )
    except NoGraphEmbedder:
        # Fix: this raised out of AgentManager.serve() at start (only ImportError was caught), so a workspace with
        # a chat model and no embedding profile came up with no agent at all: Hiro never answered. Memory is on
        # as shipped, so that is every fresh install between its AI key and its memory model.
        log.warning(
            "⚠️ Memory is off — no embedding profile is picked for it: Hiro answers, and remembers nothing "
            "until one is picked (AI Models & Profiles → Profiles → Uses)",
            reason="no_embedding_profile",
        )
        return None

    if graph_service is None:
        # Every fresh install is here until its AI key is added (memory is on as shipped): nothing went wrong, so it
        # is said at INFO. Fix: as a warning it was a problem in the logs of every new install (`hiro logs problems`).
        log.info(
            "Memory is off — no AI model can run it yet: add an AI key, or pick the default profile "
            "(AI Models & Profiles → Profiles → Uses)",
            reason="no_extraction_model",
        )
        return None

    from hirocli.services.knowledge.graph_events import graph_event_bus_sink

    from hiro_memory.conversation.graphiti_conversation import GraphitiConversationMemory

    # Snapshot the temporal lens at construction (replaces the former D8 hardcoded "current"):
    # memory recall now follows ``graph.temporal_default`` like every other leg. The
    # agent_manager reactor rebuilds this service on any ``graph.*`` change, so flipping
    # Settings → Graph → Temporal lens (default) re-snapshots automatically.
    temporal_default = prefs.graph.temporal_default
    # Live viz: stream each remembered turn's new facts to the admin Graph tab (same
    # DomainEventBus the knowledge-graph ingest uses). Cheap when no Graph tab is watching.
    event_sink = graph_event_bus_sink(workspace_path)
    log.info(
        "✅ memory — Graphiti conversation memory ready · temporal=%s",
        temporal_default,
    )
    return GraphitiConversationMemory(
        graph_service,
        temporal_default=temporal_default,
        event_sink=event_sink,
        # Chat ingests windowed two-speaker episodes → append the memory extraction clause
        # (memory.extraction.instructions; default = attribute facts to the user only, agent lines as
        # context).
        extraction_instructions=str(
            getattr(getattr(memory_prefs, "extraction", None), "instructions", "") or ""
        ),
    )

