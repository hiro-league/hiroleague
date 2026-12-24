"""Adapters that let ``graphiti-core`` drive Hiro's own model stack.

Graphiti ships its own LLM / embedder client families (OpenAI, Anthropic, …) and
does **not** speak LangChain. To keep the repo discipline — every model param
routed through a **tuning profile**, token usage flowing into the **ledger**, and
**no hardcoded model params** — we wrap Hiro's ``model_factory`` (LangChain
``BaseChatModel`` / ``Embeddings``) behind Graphiti's tiny ABCs instead of
configuring Graphiti's native clients.

Two adapters:

- :class:`GraphitiLLMClient` implements ``graphiti_core.llm_client.LLMClient``.
  Honors Graphiti's ``ModelSize`` (``medium`` → main extraction model, ``small``
  → cheap sub-step model), each backed by its own ``GraphitiModelSpec``
  (catalog model id + :class:`ModelTuning`). Structured output is produced with
  LangChain ``with_structured_output(..., include_raw=True)`` so we get both the
  validated Pydantic object (Graphiti's return contract is a plain ``dict``) and
  the raw message (for token usage → ledger).
- :class:`GraphitiEmbedderClient` implements ``graphiti_core.embedder.EmbedderClient``
  over a shared LangChain ``Embeddings`` (the same embedder the Qdrant knowledge
  layer uses — decision G8).

Both are engine-agnostic on construction: the owner hands in a ``model_builder`` (the core
builds models through its ``model_factory``; tests pass stubs) and an explicit ``Embeddings``.

See docs/knowledge-graphiti-pivot-design.md §5.1–5.2.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from graphiti_core.cross_encoder.client import CrossEncoderClient
from graphiti_core.embedder.client import EmbedderClient
from graphiti_core.llm_client.client import LLMClient
from graphiti_core.llm_client.config import DEFAULT_MAX_TOKENS, LLMConfig, ModelSize
from graphiti_core.prompts.models import Message
from hiro_commons.log import Logger
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from ..replies import answered_by
from .ingest_trace import current_ingest_capture, make_llm_stage

log = Logger.get("SVC.KNOWLEDGE.GRAPH.GRAPHITI")


# ---------------------------------------------------------------------------
# Value objects passed across the adapter boundary.
# ---------------------------------------------------------------------------


class ModelTuningLike(Protocol):
    """The tuning fields the adapter reads itself; the owner's model builder reads the rest."""

    temperature: float
    max_tokens: int


@dataclass(frozen=True)
class GraphitiModelSpec:
    """A catalog model id + its tuning profile params — one per ``ModelSize`` — and the owner's AI profile that runs
    it (``profile_id``, ``profile_name``: the one its calls are counted and limited under; empty when none is named).
    Two profiles may run one model: the spec, not the model, says which one pays."""

    model_id: str
    tuning: ModelTuningLike
    profile_id: str = ""
    profile_name: str = ""
    # What else the owner builds the model from (the core: the profiles its calls fall back to). Only compared: a kept
    # model is built again when it changes.
    chain: Hashable = ()


@dataclass(frozen=True)
class GraphitiLLMUsage:
    """One LLM call's token usage — handed to the optional ledger sink.

    Kept separate from any ledger import so this module stays engine-agnostic
    (same pattern as ``GraphEventSink`` in ``ingest.py``).

    ``operation`` is the Graphiti response-model name (e.g. ``ExtractedEntities``,
    ``EdgeDuplicate``) — the only signal the adapter has for *which* internal
    add_episode step made the call, so the ingest ledger can bucket per-call
    usage into per-operation nodes (the ingestion observability the ledger exists
    for). ``elapsed_ms`` is this single call's wall time.

    ``preview`` is a compact, human-readable summary of the *parsed result* (e.g.
    the entities extracted, the fact resolved/invalidated) — surfaced per-stage in the
    ``trace``-tier ingest sidecar (the ``ledger`` tier rolls all ops into one episode row).
    """

    model_id: str
    model_size: str
    input_tokens: int
    output_tokens: int
    operation: str = ""
    elapsed_ms: float = 0.0
    preview: str = ""


# ``on_usage`` sink: called once per LLM call with its token usage. None = no-op.
UsageSink = Callable[[GraphitiLLMUsage], None]
# ``on_embed`` sink: called once per embedder call with (vector_count, elapsed_ms).
# None = no-op. Lets the ingest ledger surface an ``embed`` node per episode.
EmbedSink = Callable[[int, float], None]
# ``on_rank`` sink: called once per cross-encoder rerank with
# (model_id, processed_tokens, elapsed_ms). None = no-op. Lets the retrieval ledger price the
# ``rerank`` node (cloud Cohere/Voyage); local rerankers miss the catalog → $0, correctly free.
RankSink = Callable[[str, int, float], None]
# Builds a LangChain chat model from a spec. Injectable so tests skip the network.
ChatModelBuilder = Callable[[GraphitiModelSpec], BaseChatModel]
# The spec one call runs with, asked before each call (in a thread: the owner's may read its database). The owner's
# may move to another model (a fallback) or raise to refuse the call (the core: an AI profile at its limit).
SpecSource = Callable[[ModelSize], GraphitiModelSpec]
# Binds a response schema to a model (``with_structured_output(schema, include_raw=True)`` shape).
# The owner may hand in one that works around provider quirks (the core's
# ``with_structured_output_compat``); the default is LangChain's own.
StructuredOutput = Callable[[BaseChatModel, Any], Any]


def _default_structured_output(model: BaseChatModel, schema: Any) -> Any:
    return model.with_structured_output(schema, include_raw=True)


# Cap on candidates/ranked items recorded in a rerank LangSmith span (keep the payload bounded).
_RERANK_TRACE_CAP = 20
# graphiti search span middle-segment → friendly rerank lane label.
_RERANK_LANE_BY_SEGMENT = {
    "edge_search": "facts",
    "node_search": "entities",
    "episode_search": "episodes",
    "community_search": "communities",
}


def _rerank_lane(span_name: str | None) -> str:
    """Friendly lane for a rerank, parsed from graphiti's active tracer span
    (e.g. ``search.node_search.cross_encoder_rank`` → ``entities``). Empty when the span is absent
    or unrecognized (tracer not attached / graphiti rename) — caller falls back to a bare label."""
    if not span_name:
        return ""
    parts = span_name.split(".")
    segment = parts[1] if len(parts) >= 2 else ""
    return _RERANK_LANE_BY_SEGMENT.get(segment, "")


def _estimate_processed_tokens(query: str, passages: Sequence[str]) -> int:
    """Voyage-style billed token estimate: ``query_tokens × doc_count + Σ doc_tokens``.

    Char/4 ceil heuristic (same shape as the ledger's text-token estimate). Rerankers don't
    return usage metadata, so this is an estimate; it only needs to be order-of-magnitude right
    for cost display. Cohere-style per-search-unit pricing ignores tokens entirely.
    """
    n = len(passages)
    if n == 0:
        return 0

    def _toks(text: str) -> int:
        return max(1, (len(str(text or "").strip()) + 3) // 4)

    return _toks(query) * n + sum(_toks(p) for p in passages)


def _to_langchain(messages: list[Message]) -> list[Any]:
    """Map Graphiti ``Message`` (role/content) → LangChain message objects.

    Graphiti only emits ``system`` and ``user`` roles today; ``assistant`` is
    mapped defensively, and any unknown role falls back to a human turn."""
    out: list[Any] = []
    for m in messages:
        if m.role == "system":
            out.append(SystemMessage(content=m.content))
        elif m.role == "assistant":
            out.append(AIMessage(content=m.content))
        else:  # 'user' + defensive fallback
            out.append(HumanMessage(content=m.content))
    return out


def _usage_from_raw(raw: Any) -> tuple[int, int]:
    """Pull ``(input_tokens, output_tokens)`` off a LangChain AIMessage.

    Primary source is ``usage_metadata`` (the provider-neutral shape LangChain
    normalizes to). Some providers/streaming responses leave it empty but still
    report counts under ``response_metadata`` (OpenAI ``token_usage`` / others
    ``usage``) — fall back to those before giving up, so token accounting doesn't
    silently read 0 on those backends. Returns ``(0, 0)`` only when no source
    carries counts; never raises."""
    meta = getattr(raw, "usage_metadata", None)
    if isinstance(meta, dict):
        in_tok = int(meta.get("input_tokens", 0) or 0)
        out_tok = int(meta.get("output_tokens", 0) or 0)
        if in_tok or out_tok:
            return in_tok, out_tok
    # Fallback: provider-native usage block on response_metadata.
    resp_meta = getattr(raw, "response_metadata", None)
    if isinstance(resp_meta, dict):
        block = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(block, dict):
            in_tok = int(block.get("input_tokens") or block.get("prompt_tokens") or 0)
            out_tok = int(block.get("output_tokens") or block.get("completion_tokens") or 0)
            if in_tok or out_tok:
                return in_tok, out_tok
    return 0, 0


# Models already warned about (zero token usage). We warn ONCE per model so an
# operator notices token accounting is off for a backend, without per-call log spam.
_warned_zero_usage: set[str] = set()


def _warn_zero_usage_once(model_id: str, operation: str) -> None:
    """Surface the silent-zero case: a model that reports no usable token counts."""
    if model_id in _warned_zero_usage:
        return
    _warned_zero_usage.add(model_id)
    log.warning(
        "⚠️ graphiti.llm — no token usage reported · model=%s · op=%s · "
        "ledger tokens read 0 for this backend (usage_metadata + response_metadata empty)",
        model_id,
        operation,
    )


# Keys whose value, in a Graphiti response model, is the "payload list" worth
# previewing (entities extracted, edges, resolutions). First match wins.
_PREVIEW_LIST_KEYS = (
    "extracted_entities",
    "edges",
    "extracted_edges",
    "entity_resolutions",
    "duplicate_facts",
    "contradicted_facts",
    "extracted_nodes",
    "nodes",
    "entities",
)
# Per-item label keys, in preference order (an item is a dict; pick the first present).
_PREVIEW_ITEM_KEYS = ("name", "fact", "relation_type", "summary", "id")


def _result_preview(data: Any, *, limit: int = 4) -> str:
    """Compact, human-readable summary of a parsed Graphiti result.

    Generic on purpose — graphiti's response-model shapes vary by op/version, so we
    find the first list payload and label its items, else show a few scalar fields.
    Drives the Graph-Runs per-node content preview (docs §12.2.1). Never raises."""
    if not isinstance(data, dict):
        return ""
    try:
        for key in _PREVIEW_LIST_KEYS:
            items = data.get(key)
            if isinstance(items, list) and items:
                labels: list[str] = []
                for item in items[:limit]:
                    if isinstance(item, dict):
                        label = next(
                            (str(item[k]) for k in _PREVIEW_ITEM_KEYS if item.get(k) not in (None, "")),
                            "",
                        )
                        labels.append(label or "?")
                    else:
                        labels.append(str(item))
                more = f" (+{len(items) - limit})" if len(items) > limit else ""
                return f"{key}[{len(items)}]: " + ", ".join(labels) + more
        # No list payload — show a couple of salient scalar fields (e.g. timestamps).
        scalars = [
            f"{k}={v}" for k, v in data.items() if isinstance(v, (str, int, float, bool)) and v not in (None, "")
        ]
        return " · ".join(scalars[:limit])[:160]
    except Exception as exc:
        log.debug("Could not build a result preview for the Graph Runs row; it stays blank", error=str(exc))
        return ""


def _as_int(value: Any, default: int = -1) -> int:
    """Best-effort int coercion for LLM-supplied fields; never raises."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Operation names whose result is an entity-dedup decision (docs §12.2.1, #2). Both
# map to the ``resolve_entities`` ledger node (see ingest_ledger._NODE_FOR_OPERATION).
_ENTITY_RESOLUTION_OPS = frozenset({"NodeResolutions", "NodeDuplicate"})


def _resolution_preview(operation: str, data: Any) -> str:
    """Decision-oriented preview for the dedup steps (#2 — explain *what was decided*).

    The generic ``_result_preview`` only lists names; for resolution we instead want
    new-vs-merged (entities) and new/duplicate/supersede (facts) so the
    ``resolve_entities`` / ``resolve_facts`` Graph-Runs rows say what happened to the
    freshly-extracted ("unresolved") items. Returns "" for non-dedup ops so the caller
    falls back to the generic preview. Never raises."""
    if not isinstance(data, dict):
        return ""
    try:
        if operation in _ENTITY_RESOLUTION_OPS:
            return _entity_resolution_preview(data)
        if operation == "EdgeDuplicate":
            return _edge_resolution_preview(data)
    except Exception as exc:
        log.debug("Could not build a resolution preview; the generic preview is used", operation=operation, error=str(exc))
        return ""
    return ""


def _entity_resolution_preview(data: dict[str, Any], *, limit: int = 4) -> str:
    """``NodeResolutions`` → "resolved N: X new, Y merged · merged: …".

    ``duplicate_candidate_id >= 0`` means the extracted entity was MERGED into an
    existing node; ``-1`` means it became a NEW node. The single-node ``NodeDuplicate``
    shape (no ``entity_resolutions`` wrapper) is handled defensively."""
    resolutions = data.get("entity_resolutions")
    if not isinstance(resolutions, list):
        resolutions = [data] if "duplicate_candidate_id" in data else []
    merged_names: list[str] = []
    new_count = 0
    merged_count = 0
    for item in resolutions:
        if not isinstance(item, dict):
            continue
        if _as_int(item.get("duplicate_candidate_id", -1), -1) >= 0:
            merged_count += 1
            name = str(item.get("name") or "").strip()
            if name:
                merged_names.append(name)
        else:
            new_count += 1
    total = new_count + merged_count
    if not total:
        return ""
    head = f"resolved {total}: {new_count} new, {merged_count} merged"
    if merged_names:
        shown = ", ".join(merged_names[:limit])
        if len(merged_names) > limit:
            shown += f" (+{len(merged_names) - limit})"
        head += f" · merged: {shown}"
    return head


def _edge_resolution_preview(data: dict[str, Any]) -> str:
    """``EdgeDuplicate`` (one fact) → new / duplicate / supersede decision.

    ``duplicate_facts`` = idxs of existing facts this one duplicates; ``contradicted_facts``
    = idxs it supersedes (invalidates). Both empty ⇒ a brand-new fact."""
    dup = data.get("duplicate_facts")
    con = data.get("contradicted_facts")
    dup_n = len(dup) if isinstance(dup, list) else 0
    con_n = len(con) if isinstance(con, list) else 0
    if dup_n and con_n:
        return f"duplicate · supersedes {con_n}"
    if dup_n:
        return "duplicate of existing fact"
    if con_n:
        return f"new · supersedes {con_n}"
    return "new fact"


# ---------------------------------------------------------------------------
# LLM client adapter
# ---------------------------------------------------------------------------


class GraphitiLLMClient(LLMClient):
    """Drive Graphiti extraction/resolution through Hiro's ``model_factory``.

    Construct with one :class:`GraphitiModelSpec` per size. ``medium`` is the
    extraction-quality model (structured-output capable — Graphiti fails on weak
    models per its README); ``small`` is the cheaper sub-step model. When ``small``
    is omitted it falls back to ``medium``.

    ``model_builder`` turns a spec into a LangChain chat model: the core's builds it through its
    ``model_factory``, tests pass a stub so no provider/network is required.

    ``spec_source`` (optional) gives the spec each call runs with, asked before the call; without it every call runs
    with ``medium`` / ``small``. A model is built once per spec and kept.
    """

    def __init__(
        self,
        *,
        medium: GraphitiModelSpec,
        small: GraphitiModelSpec | None = None,
        model_builder: ChatModelBuilder,
        on_usage: UsageSink | None = None,
        structured_output: StructuredOutput | None = None,
        spec_source: SpecSource | None = None,
    ) -> None:
        self._spec_source = spec_source
        self._medium_spec = medium
        self._small_spec = small or medium
        # The base class stores model names + tuning for tracing/cache-key use; the
        # actual call routing is ours. Disable Graphiti's file cache (we have the ledger).
        super().__init__(
            LLMConfig(
                model=medium.model_id,
                small_model=self._small_spec.model_id,
                temperature=medium.tuning.temperature,
                max_tokens=medium.tuning.max_tokens,
            ),
            cache=False,
        )
        self._on_usage = on_usage
        self._cache: dict[Hashable, BaseChatModel] = {}

        self._builder: ChatModelBuilder = model_builder
        self._structured_output = structured_output or _default_structured_output

    def _spec_for(self, model_size: ModelSize) -> GraphitiModelSpec:
        return self._small_spec if model_size == ModelSize.small else self._medium_spec

    async def _call_spec(self, model_size: ModelSize) -> GraphitiModelSpec:
        """The spec this call runs with (``spec_source`` when given; it may raise to refuse the call)."""
        if self._spec_source is None:
            return self._spec_for(model_size)
        return await asyncio.to_thread(self._spec_source, model_size)

    def forget_models(self) -> None:
        """Drop the models built so far: the next call builds each again (its caller's key changed, say)."""
        self._cache.clear()

    def _model_for(self, spec: GraphitiModelSpec) -> BaseChatModel:
        # Keyed by the spec's values: a spec source hands a new spec object on every call. The profile is part of
        # the key: a model built for one profile counts its calls under that profile.
        key = (spec.model_id, spec.profile_id, repr(spec.tuning), spec.chain)
        cached = self._cache.get(key)
        if cached is None:
            cached = self._builder(spec)
            self._cache[key] = cached
        return cached

    def _report_usage(
        self,
        raw: Any,
        model_size: ModelSize,
        *,
        model_id: str,
        operation: str,
        elapsed_ms: float,
        preview: str = "",
    ) -> None:
        if self._on_usage is None:
            return
        in_tok, out_tok = _usage_from_raw(raw)
        if not in_tok and not out_tok:
            _warn_zero_usage_once(model_id, operation)
        try:
            self._on_usage(
                GraphitiLLMUsage(
                    model_id=model_id,
                    model_size=model_size.value,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    operation=operation,
                    elapsed_ms=elapsed_ms,
                    preview=preview,
                )
            )
        except Exception:
            # A ledger hiccup must never abort a graph build.
            log.warning("⚠️ graphiti.llm — usage sink failed", exc_info=True)

    def _record_ingest_stage(
        self,
        *,
        operation: str,
        messages: list[Message],
        output: Any,
        raw: Any,
        model_id: str,
        elapsed_ms: float,
    ) -> None:
        """Record this LLM call's full in/out into the active ingest trace (best-effort).

        No-op unless an :class:`IngestCapture` is engaged on ``current_ingest_capture``
        (only the ingest loop sets it — search/memory paths never do), so the default
        production add_episode path is untouched. We OBSERVE here, we don't reimplement:
        graphiti still drives the real write; this only mirrors the prompt (input) and
        the parsed structured result (output) so eval can inspect every stage. A trace
        hiccup must never break ingestion."""
        capture = current_ingest_capture.get()
        if capture is None:
            return
        try:
            in_tok, out_tok = _usage_from_raw(raw)
            capture.add_stage(
                make_llm_stage(
                    operation=operation,
                    messages=[{"role": m.role, "content": m.content} for m in messages],
                    output=output,
                    model_id=model_id,
                    elapsed_ms=elapsed_ms,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                )
            )
        except Exception:
            log.warning("⚠️ graphiti.llm — ingest trace capture failed", exc_info=True)

    async def _generate_response(
        self,
        messages: list[Message],
        response_model: type[BaseModel] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        model_size: ModelSize = ModelSize.medium,
    ) -> dict[str, Any]:
        # NOTE: per-call ``max_tokens`` from Graphiti is intentionally ignored —
        # the tuning profile (admin-controlled) is the single source of truth for
        # model params (repo rule: no hardcoded/ad-hoc model params).
        spec = await self._call_spec(model_size)
        model = self._model_for(spec)
        lc_messages = _to_langchain(messages)
        # The response-model name is the only handle on *which* internal add_episode
        # step this call serves (extract/dedupe/dates/…); the ingest ledger buckets by it.
        operation = response_model.__name__ if response_model is not None else "completion"
        started = time.perf_counter()

        try:
            if response_model is not None:
                # Use the compat wrapper so DeepSeek thinking mode doesn't 400 on the forced
                # tool_choice (it falls back to json_mode). json_mode needs the JSON shape in
                # the prompt, which graphiti_core's base generate_response already injects via
                # model_json_schema() before this override runs — so no prompt change is needed.
                structured = self._structured_output(model, response_model)
                result = await structured.ainvoke(lc_messages)
                raw = result.get("raw") if isinstance(result, dict) else None
                parsed = result.get("parsed") if isinstance(result, dict) else None
                parsing_error = result.get("parsing_error") if isinstance(result, dict) else None
                parsed_dump = parsed.model_dump(mode="json") if parsed is not None else None
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                model_id = answered_by(raw, spec.model_id)  # a backup's, when one answered
                self._report_usage(
                    raw,
                    model_size,
                    model_id=model_id,
                    operation=operation,
                    elapsed_ms=elapsed_ms,
                    # What this step produced — for the Graph-Runs node preview. Dedup
                    # ops get a decision-oriented preview (new/merged/supersede, #2);
                    # everything else falls back to the generic name-list preview.
                    preview=_resolution_preview(operation, parsed_dump)
                    or _result_preview(parsed_dump),
                )
                # Full per-stage in/out for the (opt-in) ingest trace — eval source of truth.
                self._record_ingest_stage(
                    operation=operation,
                    messages=messages,
                    output=parsed_dump,
                    raw=raw,
                    model_id=model_id,
                    elapsed_ms=elapsed_ms,
                )
                if parsed is None:
                    # Fail loud so the caller (Graphiti node op) surfaces the bad
                    # structured output rather than silently writing nothing.
                    raise ValueError(
                        f"structured output produced no parsed model "
                        f"(error={parsing_error!r}, model={model_id})"
                    )
                return parsed_dump

            raw = await model.ainvoke(lc_messages)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            model_id = answered_by(raw, spec.model_id)
            self._report_usage(
                raw,
                model_size,
                model_id=model_id,
                operation=operation,
                elapsed_ms=elapsed_ms,
            )
            content = getattr(raw, "content", None)
            content_str = content if isinstance(content, str) else str(content)
            self._record_ingest_stage(
                operation=operation,
                messages=messages,
                output={"content": content_str},
                raw=raw,
                model_id=model_id,
                elapsed_ms=elapsed_ms,
            )
            return {"content": content_str}
        except Exception:
            # External model call — log + raise (general-coding-rule). Graphiti's
            # outer retry handles transient server errors; others fail loud.
            log.warning(
                "❌ graphiti.llm — generate failed · model=%s size=%s",
                spec.model_id,
                model_size.value,
                exc_info=True,
            )
            raise


# ---------------------------------------------------------------------------
# Embedder adapter
# ---------------------------------------------------------------------------


@runtime_checkable
class KnowledgeEmbeddingBackend(Protocol):
    """The shape of the knowledge layer's embedder (``services/knowledge/embedder.py``).

    Sync ``embed_texts`` (FastEmbed / sentence-transformers / catalog-wrapped) +
    a ``dimension``. Wrapping *this* — the exact backend Qdrant uses — is what makes
    the graph embeddings the *same* as the knowledge embeddings (decision G8)."""

    dimension: int

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...


class GraphitiEmbedderClient(EmbedderClient):
    """Wrap the shared knowledge ``EmbeddingBackend`` for Graphiti node/fact embeddings.

    The backend is sync (FastEmbed/sentence-transformers); calls run in a worker
    thread so Graphiti's async pipeline never blocks the loop. ``embedding_dim``
    truncates vectors to a stable width (Graphiti stores them in Kuzu and casts
    query vectors to ``FLOAT[dim]`` — the width must match the data); it defaults to
    the backend's own ``dimension`` (G8)."""

    def __init__(
        self,
        backend: KnowledgeEmbeddingBackend,
        *,
        embedding_dim: int | None = None,
        on_embed: "EmbedSink | None" = None,
    ) -> None:
        dim = embedding_dim if embedding_dim is not None else getattr(backend, "dimension", 0)
        if not dim or dim <= 0:
            raise ValueError(f"embedding_dim must be positive, got {dim!r}")
        self._backend = backend
        self._dim = int(dim)
        # Reports (vector_count, elapsed_ms) per call so the ingest ledger can show
        # an ``embed`` node per episode. Fired on the event loop (after the worker
        # thread returns), so the ledger collector is only touched on one thread.
        self._on_embed = on_embed

    @property
    def width(self) -> int:
        """The width of the vectors it hands Graphiti (the graph stores them so)."""
        return self._dim

    def _report_embed(self, count: int, elapsed_ms: float) -> None:
        if self._on_embed is None:
            return
        try:
            self._on_embed(count, elapsed_ms)
        except Exception:
            # A ledger hiccup must never abort a graph build.
            log.warning("⚠️ graphiti.embed — embed sink failed", exc_info=True)

    async def create(
        self, input_data: str | list[str] | Iterable[int] | Iterable[Iterable[int]]
    ) -> list[float]:
        # Graphiti calls ``create`` with a single string (one node name / fact). We
        # mirror the OpenAI adapter's contract: for list input, return the FIRST
        # embedding. Token-iterable inputs are not used by Graphiti.
        if isinstance(input_data, str):
            texts: list[str] = [input_data]
        elif isinstance(input_data, list) and input_data and isinstance(input_data[0], str):
            texts = input_data
        else:
            raise TypeError(
                f"GraphitiEmbedderClient.create: unsupported input type {type(input_data)!r}"
            )
        started = time.perf_counter()
        try:
            vecs = await asyncio.to_thread(self._backend.embed_texts, texts)
        except Exception:
            log.warning("❌ graphiti.embed — create failed", exc_info=True)
            raise
        self._report_embed(len(vecs), (time.perf_counter() - started) * 1000.0)
        return list(vecs[0][: self._dim]) if vecs else []

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        started = time.perf_counter()
        try:
            vecs = await asyncio.to_thread(self._backend.embed_texts, list(input_data_list))
        except Exception:
            log.warning("❌ graphiti.embed — create_batch failed", exc_info=True)
            raise
        self._report_embed(len(vecs), (time.perf_counter() - started) * 1000.0)
        return [list(v[: self._dim]) for v in vecs]


# ---------------------------------------------------------------------------
# Cross-encoder (reranker) adapter
# ---------------------------------------------------------------------------


class HiroRerankerCrossEncoder(CrossEncoderClient):
    """Wrap Hiro's knowledge reranker as Graphiti's ``CrossEncoderClient``.

    Graphiti's default ``cross_encoder`` is ``OpenAIRerankerClient`` (forces an OpenAI
    key). We instead wrap the SAME ``BaseDocumentCompressor`` the flat Qdrant path uses
    (cloud Cohere/Voyage OR local FlashRank/FastEmbed/sentence-transformers, resolved by
    ``resolve_reranker``) so the ``cross_encoder`` search recipe reranks fact edges with
    a real model — no extra provider, one model to manage (decision G8).

    ``compress_documents`` is synchronous (model inference / network), so we run it in a
    worker thread to keep Graphiti's async search off the event loop. The compressor is
    built with a large ``top_n`` (it scores ALL candidate facts; Graphiti then applies
    its own ``SearchConfig.limit``), so we must NOT pre-trim here. Graphiti only sorts by
    the returned score, so raw ``relevance_score`` is passed through (no normalization).
    """

    def __init__(
        self,
        compressor: Any,
        *,
        model_id: str = "",
        on_rank: "RankSink | None" = None,
    ) -> None:
        self._compressor = compressor
        # Prefixed catalog id (e.g. ``voyage:rerank-2``) — stamped on the priced ``rerank`` ledger
        # node so ``_with_cost`` can resolve it. Reports through ``on_rank`` (mirrors ``on_embed``);
        # None sink → no ledger reporting (tests / non-ledgered callers).
        self._model_id = model_id
        self._on_rank = on_rank

    def _report_rank(self, query: str, passages: list[str], elapsed_ms: float) -> None:
        if self._on_rank is None:
            return
        try:
            processed = _estimate_processed_tokens(query, passages)
            self._on_rank(self._model_id, processed, elapsed_ms)
        except Exception:
            # A ledger hiccup must never abort a search.
            log.warning("⚠️ graphiti.rerank — usage sink failed", exc_info=True)

    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        if not passages:
            return []
        from langchain_core.documents import Document

        docs = [Document(page_content=p, metadata={"_i": i}) for i, p in enumerate(passages)]
        started = time.perf_counter()
        # LangSmith span for the cross-encoder: it's NOT a LangChain Runnable (a sync compressor
        # run in a worker thread), so LangSmith never auto-traces it — this makes the rerank step
        # visible in the recall subtree. No-op when tracing is off.
        from hiro_memory.tracing import traced_run

        from .ledger_tracer import current_graphiti_span

        # graphiti reranks each lane separately (edge/node/episode), all via this lane-blind
        # rank() — so name the span by the lane read off graphiti's active tracer span, so two
        # reranks in one search read ``rerank · facts`` vs ``rerank · entities`` not both "rerank".
        lane = _rerank_lane(current_graphiti_span.get())
        span_name = f"rerank · {lane}" if lane else "rerank"
        try:
            with traced_run(
                span_name,
                run_type="tool",
                tags=["graph", "rerank"] + ([f"lane:{lane}"] if lane else []),
                metadata={"model": self._model_id, "lane": lane or "unknown",
                          "candidates": len(passages)},
                # Inputs = the candidates being ranked (capped); outputs = the scored results. The
                # old wrapper recorded only the query (input) and nothing out — useless.
                inputs={"query": query, "candidates": list(passages[:_RERANK_TRACE_CAP])},
            ) as _rt:
                ranked = await asyncio.to_thread(self._compressor.compress_documents, docs, query)
                out: list[tuple[str, float]] = []
                for doc in ranked:
                    score = doc.metadata.get("relevance_score")
                    out.append((doc.page_content, float(score) if score is not None else 0.0))
                if _rt is not None:
                    _rt.outputs = {
                        "ranked": [
                            {"text": text, "score": round(score, 4)}
                            for text, score in out[:_RERANK_TRACE_CAP]
                        ],
                        "count": len(out),
                    }
        except Exception:
            # A reranker failure must not abort the search — fall back to input order
            # (the same defensive behavior as the no-op passthrough).
            log.warning("⚠️ graphiti.rerank — cross-encoder failed; using input order", exc_info=True)
            n = len(passages)
            return [(p, float(n - i)) for i, p in enumerate(passages)]
        # Report usage only on success — a fall-back to input order isn't a billed rerank call.
        self._report_rank(query, passages, (time.perf_counter() - started) * 1000.0)
        return out


__all__ = [
    "ChatModelBuilder",
    "GraphitiEmbedderClient",
    "GraphitiLLMClient",
    "GraphitiLLMUsage",
    "GraphitiModelSpec",
    "HiroRerankerCrossEncoder",
    "RankSink",
    "UsageSink",
]
