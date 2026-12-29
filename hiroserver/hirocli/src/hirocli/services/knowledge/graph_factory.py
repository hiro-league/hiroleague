"""Build the memory engine's graph service from the core's workspace preferences.

The engine (``hiro_memory.graph``) reads no preferences and builds no models: this factory resolves
the model tiers from their AI profiles, the shared knowledge embedder and the graph reranker, and
hands them in. Each is made by the AI gate (``services/ai_ask/gate.py``), which checks and counts every call;
the engine's own usage hooks only trace (the ledger's Graph Runs rows).
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_memory.graph import GraphitiMemoryService, graphiti_db_path
from hiro_memory.graph.graphiti_adapters import (
    GraphitiEmbedderClient,
    GraphitiLLMClient,
    GraphitiLLMUsage,
    GraphitiModelSpec,
    HiroRerankerCrossEncoder,
    UsageSink,
)
from hiro_memory.graph.ingest_ledger import (
    current_ingest_episode,
    record_episode_embed,
    record_episode_llm_usage,
)
from hiro_memory.graph.ledger_tracer import record_rerank_usage
from graphiti_core.llm_client.config import ModelSize

from hirocli.domain.preferences import (
    ModelTuning,
    ResolvedModel,
    WorkspacePreferences,
    resolve_graph_reranker_profile,
    resolve_graphiti_embedder_model,
    resolve_graphiti_extraction_model,
    resolve_graphiti_small_model,
)
from hirocli.services.ai_ask import backups
from hirocli.services.ai_ask.gate import GateLimitReached, profile_payer
from hirocli.services.ai_ask.structured import in_form
from hirocli.services.ai_ask.usage import JobLimits

if TYPE_CHECKING:
    from graphiti_core.cross_encoder.client import CrossEncoderClient

    from hirocli.domain.credential_store import CredentialStore

log = Logger.get("SVC.KNOWLEDGE.GRAPH.GRAPHITI")

# Reranker ``top_n`` for the cross-encoder: rank ALL candidate facts Graphiti hands it
# (the final cut is Graphiti's ``SearchConfig.limit``). Generous so we never pre-trim.
_RERANK_CANDIDATE_CAP = 512


class GraphLimitReached(GateLimitReached):
    """Every AI profile the graph's job could run on is at its limit: the call is refused, and the work that
    asked it stops. A memory window isn't marked as stored, so a later turn or the idle sweep tries it again."""


class NoGraphEmbedder(ValueError):
    """No embedding profile is picked for the graph, so it can't be built or searched.

    A ``ValueError``: a caller that shows a build's words to a person (the knowledge graph's actions) keeps
    doing so. Memory's factory catches this one and leaves memory off, so the server starts."""


def _spec(resolved: ResolvedModel, prefs: WorkspacePreferences) -> GraphitiModelSpec:
    """ResolvedModel (id + profile params) → adapter spec. ``chain``: the profiles behind it, so a model kept for the
    spec is built again when one of its backups changes."""
    return GraphitiModelSpec(
        model_id=resolved.model_id,
        tuning=ModelTuning(
            temperature=resolved.temperature,
            max_tokens=resolved.max_tokens,
            thinking=resolved.thinking,
            num_ctx=resolved.num_ctx,
        ),
        profile_id=resolved.profile_id or "",
        profile_name=resolved.profile_name or "",
        chain=backups.chain_key(prefs, resolved),
    )


def _resolved(spec: GraphitiModelSpec) -> ResolvedModel:
    """Adapter spec → the ResolvedModel it was made from (what ``backups`` builds a job's model from)."""
    tuning = ModelTuning.model_validate(spec.tuning)
    return ResolvedModel(
        model_id=spec.model_id,
        temperature=tuning.temperature,
        max_tokens=tuning.max_tokens,
        thinking=tuning.thinking,
        num_ctx=tuning.num_ctx,
        profile_id=spec.profile_id,
        profile_name=spec.profile_name,
    )


def _limited_spec_source(
    workspace_path: Path,
    workspace_id: str | None,
    credential_store: "CredentialStore | None",
    built: dict[ModelSize, GraphitiModelSpec],
) -> Any:
    """The graph client's spec for each call: its job resolved again with the live preferences and the AI profile's
    limits, as an app's ask is. A profile at its limit is passed over for its fallback; with every profile at its limit
    the call is refused (``GraphLimitReached``). When the job resolves to nothing for another reason, the call runs
    with the model the service was built with, as before (a rebuild follows a preferences or providers change)."""
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    def spec_for(size: ModelSize) -> GraphitiModelSpec:
        job = "graph_small" if size == ModelSize.small else "graph_extraction"
        resolve = resolve_graphiti_small_model if size == ModelSize.small else resolve_graphiti_extraction_model
        limits = JobLimits(workspace_path, job)
        prefs = preferences_runtime_for(workspace_path).current
        resolved = resolve(
            prefs,
            workspace_path,
            workspace_id=workspace_id,
            credential_store=credential_store,
            limits=limits,
        )
        if resolved is not None:
            return _spec(resolved, prefs)
        if limits.stopped:
            raise GraphLimitReached(f"The graph's AI limit is used: {limits.words()}", limits.words())
        return built[size]

    return spec_for


def graph_limit_words(workspace_path: Path) -> str | None:
    """Why the graph can't run now, when every AI profile its extraction could run on is at its limit; else None.
    Reads AI usage: call it off the event loop."""
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    limits = JobLimits(workspace_path, "graph_extraction")
    resolved = resolve_graphiti_extraction_model(
        preferences_runtime_for(workspace_path).current, workspace_path, limits=limits
    )
    return limits.words() if resolved is None and limits.stopped else None


def _graph_usage_sink(observe: bool) -> UsageSink | None:
    """The graph LLM client's usage hook: inside an ingest episode with observability on, the episode's ledger row
    traces the call. Counting is the gate's (``_model_builder``), so the observability tier never hides a cost."""
    return partial(_on_graph_usage) if observe else None


def _on_graph_usage(usage: GraphitiLLMUsage) -> None:
    if current_ingest_episode.get() is not None:
        record_episode_llm_usage(usage)


def _model_builder(
    workspace_path: Path, workspace_id: str | None, credential_store: "CredentialStore | None"
) -> Any:
    """The graph's chat models, made by the AI gate: each call counted, and limited, under the AI profile that runs it
    (the one its spec names, which the graph's job resolved to, or a backup of it)."""
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    def build(spec: GraphitiModelSpec) -> Any:
        return backups.for_job(
            workspace_path,
            _resolved(spec),
            "graph",
            prefs=preferences_runtime_for(workspace_path).current,
            what="the memory graph",
            workspace_id=workspace_id,
            credential_store=credential_store,
        )

    return build


# The widths the core cut a catalog model's vectors to before the catalog said each model's size. A graph indexed
# then has a marker holding no width, and keeps this one; its next ingest writes it in the marker. Every other model's
# width was already its own (OpenAI's 1536, the local ones').
_WIDTH_BEFORE_SIZES = {"google:gemini-embedding-001": 768, "ollama:nomic-embed-text": 512}


def kept_graph_width(workspace_path: Path, embedder_model_id: str) -> int | None:
    """The width an indexed graph's vectors are stored with, which it keeps; None for a graph not indexed yet (its
    embedder's own width)."""
    from hiro_memory.graph.graph_index_marker import indexed_width, is_graph_indexed

    if not is_graph_indexed(workspace_path):
        return None
    return indexed_width(workspace_path) or _WIDTH_BEFORE_SIZES.get(embedder_model_id)


def build_graph_service(
    prefs: WorkspacePreferences,
    workspace_path: Path,
    *,
    workspace_id: str | None = None,
    credential_store: "CredentialStore | None" = None,
    on_usage: UsageSink | None = None,
    require_backend: bool = True,
) -> GraphitiMemoryService | None:
    """Build the graph service from workspace preferences, or ``None`` when unavailable.

    Returns ``None`` (no error) when ``knowledge.graph.backend`` is ``off``
    (unless ``require_backend=False`` — explicit build-graph/ingest actions still
    run with the backend toggle off) or no extraction model is configured. Same
    enable-gating shape as the prior mem0 service. Resolves both model tiers from
    their AI profiles (Phase 7b step 5) and the shared knowledge embedder (G8).
    """
    if require_backend and prefs.graph.backend == "off":
        log.info("⬇️ graphiti — backend=off · service not created")
        return None

    extraction = resolve_graphiti_extraction_model(
        prefs, workspace_path, workspace_id=workspace_id, credential_store=credential_store
    )
    if extraction is None:
        log.warning(
            "⚠️ graphiti — no extraction model available (pick an AI profile for "
            "graph.extraction_profile or the default profile, llm.background_profile) · service not created"
        )
        return None
    small = (
        resolve_graphiti_small_model(
            prefs, workspace_path, workspace_id=workspace_id, credential_store=credential_store
        )
        or extraction
    )

    # Shared embedder (G8): build the SAME knowledge backend (same model id ⇒
    # identical vectors). Lazy import keeps the heavy embedder deps off this
    # module's import path.
    from hirocli.services.knowledge.embedder import resolve_knowledge_embedder

    # No forced default: the graph needs a real embedder to build its vector index. Gate here
    # rather than silently picking a model (would orphan vectors on a later change).
    embedder_model_id = resolve_graphiti_embedder_model(prefs)
    if not embedder_model_id:
        raise NoGraphEmbedder(
            "No embedding profile picked for conversation memory. Pick one in AI Models & Profiles → "
            "Profiles → Uses before building the graph."
        )
    backend = resolve_knowledge_embedder(
        workspace_path,
        embedder_model_id,
        payer=profile_payer(prefs, "embedding", prefs.graph.embedder_profile, "graph"),
        credential_store=credential_store,
    )

    # Observability tier gates every usage sink: at ``off`` we wire NONE of them, so the
    # adapters skip the per-call hook entirely (the choke point that spares CPU). ``ledger``
    # and ``trace`` both capture usage — the difference is detail rendering, handled downstream.
    observability = prefs.graph.observability
    observe = observability != "off"

    medium_spec, small_spec = _spec(extraction, prefs), _spec(small, prefs)
    llm_client = GraphitiLLMClient(
        medium=medium_spec,
        small=small_spec,
        model_builder=_model_builder(workspace_path, workspace_id, credential_store),
        # Each call checks its AI profile's limits (memory and knowledge ingests run long, past a limit).
        spec_source=_limited_spec_source(
            workspace_path,
            workspace_id,
            credential_store,
            {ModelSize.medium: medium_spec, ModelSize.small: small_spec},
        ),
        structured_output=in_form,
        # Route per-call usage into the active ingest episode (no-op outside
        # ingest, so retrieval/memory paths are unaffected). An explicit
        # ``on_usage`` still overrides for callers that want their own sink.
        on_usage=on_usage or _graph_usage_sink(observe),
    )
    embedder = GraphitiEmbedderClient(
        backend,
        # An indexed graph keeps the width its vectors were stored with (Kuzu casts a query's vector to it)
        embedding_dim=kept_graph_width(workspace_path, embedder_model_id),
        on_embed=record_episode_embed if observe else None,
    )

    # Cross-encoder reranker for the fact-search leg (only when the recipe asks for
    # it). Resolve the SAME reranker the flat path uses (cloud or local) and wrap it
    # as Graphiti's CrossEncoderClient. If it can't resolve (unconfigured / local
    # model not downloaded), degrade the recipe to RRF rather than ship a no-op that
    # masquerades as reranking.
    graph = prefs.graph
    recipe = graph.search_recipe
    cross_encoder: "CrossEncoderClient | None" = None
    reranker_min_score = 0.0
    if recipe == "cross_encoder":
        # The graph's reranker profile (graph.reranker.profile): its model and device.
        reranker_profile = resolve_graph_reranker_profile(prefs)
        reranker_model_id = reranker_profile.model if reranker_profile is not None else None
        if reranker_model_id:
            try:
                from hirocli.services.knowledge.reranker import resolve_reranker

                compressor, _calibrated = resolve_reranker(
                    reranker_model_id,
                    workspace_path=workspace_path,
                    workspace_id=workspace_id,
                    top_n=_RERANK_CANDIDATE_CAP,  # rank ALL candidates; SearchConfig.limit cuts
                    device=reranker_profile.device if reranker_profile is not None else None,
                    credential_store=credential_store,
                    payer=profile_payer(prefs, "rerank", graph.reranker.profile, "graph"),
                )
                # Report rerank usage into the active recall accumulator so the ``rerank``
                # ledger node carries model + processed tokens and prices via the catalog
                # (no-op outside a ledgered search; cross_encoder never runs during ingest).
                cross_encoder = HiroRerankerCrossEncoder(
                    compressor,
                    model_id=reranker_model_id,
                    on_rank=record_rerank_usage if observe else None,
                )
                reranker_min_score = graph.reranker.min_relevance
                log.info("⬇️ graphiti — cross-encoder reranker · model=%s", reranker_model_id)
            except Exception:
                log.warning(
                    "⚠️ graphiti — cross-encoder reranker %r unavailable; falling back to "
                    "RRF (configure/download the reranker model)",
                    reranker_model_id,
                    exc_info=True,
                )
                recipe = "rrf"
        else:
            log.info(
                "⬇️ graphiti — search_recipe=cross_encoder but no reranker profile picked "
                "(graph.reranker.profile) · using RRF"
            )
            recipe = "rrf"

    return GraphitiMemoryService(
        db_path=graphiti_db_path(workspace_path),
        llm_client=llm_client,
        embedder=embedder,
        cross_encoder=cross_encoder,
        observability=observability,
        search_recipe=recipe,
        # Which graph elements participate in recall. Validated against ``search_recipe``
        # at pref load (mmr × episodes is rejected up-front), so any value reaching here
        # is a legal combo.
        search_scope=graph.search_scope,
        k_hop=graph.k_hop,
        reranker_min_score=reranker_min_score,
        sim_min_score=graph.sim_min_score,
        query_timeout_s=graph.query_timeout_s,
        entity_ontology=graph.entity_ontology,
        custom_extraction_instructions=graph.custom_extraction_instructions,
    )


def graph_query_timeout(workspace_path: Path) -> int:
    """The workspace's ``graph.query_timeout_s`` for the engine's snapshot reads; best effort.

    Every read takes the timeout from its caller (the engine reads no preferences). A preferences file
    that can't be read falls back to the setting's default, as the reads did before.
    """
    try:
        from hirocli.domain.preferences import load_preferences

        return int(load_preferences(workspace_path).graph.query_timeout_s)
    except Exception:
        log.warning("⚠️ graphiti — query-timeout pref read failed; using default", exc_info=True)
        return 60
