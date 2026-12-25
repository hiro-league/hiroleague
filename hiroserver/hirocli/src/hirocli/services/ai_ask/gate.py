"""The core's one AI gate: every AI call goes through it (the plan "Hiro Row 1 - Ground", phase 12).

Before a call, the gate checks its profile's limits (``usage.why_limited``, read from the in-memory ``UsageMeter``);
after it, it counts the call in the core's AI usage (``ai_usage``), priced from the catalog. Two doors:

- **An ask** (``AskRunner``, runner.py): an app's ``ai.ask`` / ``ai.chat`` and Try it. The runner picks the profile,
  walks its fallbacks and counts each ask itself, through ``count``.
- **A model for the core's own code** (here): ``chat_model`` hands back a LangChain chat model whose every call the
  gate sees (a callback, ``GateCallback``, which also covers tools and structured output); ``GatedEmbedder`` and
  ``GatedReranker`` are the embedding backend and the document compressor the memory library takes, each call checked
  and counted; ``check`` and ``record`` are what the core's own clients call around a call (voice, speech-to-text,
  images). The memory library (shared with EvalHiro) still takes its models from its caller: the caller hands it these.

``domain/model_factory.py`` builds the provider clients; only the gate's modules and the clients it lists may use it
(``tests/test_gate_only.py``).

**Who spends** is the call's context: ``Spender`` (``spending(...)``): Hiro (``hiro``, a person's turn and the core's
own work) or an app (its name), the use it is for when the spender names one (an app's use, ``notify``), the person
(``usage_person``, set by a chat turn) and a label. **What pays** is the model's ``Payer``: the profile whose limits
hold and under which the call is filed, and the use it was built for (``chat``, ``memory``, ``vision``…).

**Every call is checked before it runs** (a person's turn, an app's ask, the memory sweep, an ingest, a tool), and
refused with ``GateLimitReached`` at its profile's limit. A turn checks its profiles when it starts too (the job
resolvers with ``JobLimits``), and each round of its reply again: a turn that runs past the limit moves to a backup
under its limit, or stops with the limit's words (``agent_manager``).

**Keys.** A model the gate builds holds the key it was built with. ``GatedEmbedder`` and ``GatedReranker`` build their
client again when the credentials change (``credential_store.providers_generation``), so a saved key is used from the
next call without rebuilding what holds them.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from hiro_commons.log import Logger
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.documents import Document
from langchain_core.documents.compressor import BaseDocumentCompressor
from pydantic import ConfigDict, PrivateAttr

from ...domain.credential_store import providers_generation
from ..ai_usage import store
from ..ai_usage.store import HIRO_SOURCE, UsageCall
from . import limit_warning
from .usage import PROFILE_KINDS, meter_for, settle_counts_before_reads, why_limited

if TYPE_CHECKING:
    from langchain_core.outputs import LLMResult

    from ...domain.credential_store import CredentialStore
    from ...domain.preferences import ModelTuning, ResolvedModel

log = Logger.get("AI.GATE")

# The family member a chat turn is for (a person id), set by the agent manager for the turn: its calls (and the
# memory work it starts) are filed under them, and the core asks an app on their behalf
# (tools/extension_state.py: _for_person). Empty when the sender isn't known.
usage_person: ContextVar[str] = ContextVar("usage_person", default="")


@dataclass(frozen=True)
class Spender:
    """Who spends on the calls made in this context (module notes)."""

    source: str = HIRO_SOURCE  # "hiro", or the app's name
    use: str = ""  # the use the spender names (an app's use id, "notify"); "" = the model's own
    person_id: str | None = None  # None = the turn's person (usage_person)
    label: str = ""


_NOBODY_NAMED = Spender()  # no spender set: Hiro, for the model's own use
_SPENDER: ContextVar[Spender] = ContextVar("ai_spender")


def current_spender() -> Spender:
    return _SPENDER.get(_NOBODY_NAMED)


def begin_spending(**changes: Any) -> Token[Spender]:
    """From here, calls are spent as ``changes`` say (``source=``, ``use=``, ``person_id=``, ``label=``);
    ``end_spending`` with the token puts back what was before."""
    return _SPENDER.set(replace(current_spender(), **changes))


def end_spending(token: Token[Spender]) -> None:
    _SPENDER.reset(token)


@contextmanager
def spending(**changes: Any) -> Iterator[Spender]:
    """Calls made inside are spent as ``changes`` say (``begin_spending``)."""
    token = begin_spending(**changes)
    try:
        yield current_spender()
    finally:
        end_spending(token)


@dataclass(frozen=True)
class NotedCall:
    """One call the gate counted while someone was noting them (``noting_calls``): the Events page shows a part's AI
    call, its model, its tokens and what it cost."""

    model_id: str
    tokens_in: int
    tokens_out: int
    cost: float
    result: str


_NOTES: ContextVar[list[NotedCall] | None] = ContextVar("ai_notes", default=None)


@contextmanager
def noting_calls() -> Iterator[list[NotedCall]]:
    """Every call the gate counts inside (and in the tasks started inside) is added to the list it yields."""
    notes: list[NotedCall] = []
    token = _NOTES.set(notes)
    try:
        yield notes
    finally:
        _NOTES.reset(token)


@dataclass(frozen=True)
class Payer:
    """What a model or client was built for: the use, and the profile whose limits hold and that it is filed under.
    ``profile_kind`` is one of ``usage.PROFILE_KINDS`` (``listen``: speech to text's one limit, ``LISTEN_PAYER``)."""

    use: str
    profile_kind: str = "ai"
    profile_id: str = ""
    profile_name: str = ""


def profile_payer(prefs: Any, profile_kind: str, profile_id: str | None, use: str) -> Payer:
    """The payer for the ``profile_kind`` profile ``profile_id`` names in ``prefs`` (its name kept with each call)."""
    pid = (profile_id or "").strip()
    profiles: dict[str, Any] = {
        "ai": prefs.ai.profiles,
        "voice": prefs.voice.profiles,
        "embedding": prefs.embedding.profiles,
        "rerank": prefs.rerank.profiles,
        "decision": prefs.decision.profiles,
        "image": prefs.image_profiles,
    }[profile_kind]
    profile = profiles.get(pid)
    return Payer(use, profile_kind, pid if profile is not None else "", getattr(profile, "label", "") or "")


class GateLimitReached(RuntimeError):
    """A call refused because its profile's limit is used. The message is words for a person; ``why`` is the
    profile's own words ("Chat: its $1 for today is used (again after midnight)"), for a reply that names it."""

    def __init__(self, message: str, why: str = "") -> None:
        super().__init__(message)
        self.why = why or message


# ------------------------------------------------------------------------------------------------- limits


@dataclass(frozen=True)
class _ListenLimit:
    """Speech to text's limit, read like a profile's (it has one model, ``llm.default_stt``, and no profile)."""

    max_cost_day: float
    label: str = "Speech to text"


def _live_profile(workspace_path: Path, payer: Payer) -> tuple[Any, float]:
    """The payer's profile as the live preferences hold it now (a changed limit holds from the next call), and what
    a dollar at API prices costs on its plan (1.0 off a plan)."""
    from ...runtime.preferences_runtime import preferences_runtime_for

    prefs = preferences_runtime_for(workspace_path).current
    if payer.profile_kind == "listen":
        return _ListenLimit(prefs.llm.stt_max_cost_day), 1.0
    profiles: dict[str, Any] = {
        "ai": prefs.ai.profiles,
        "voice": prefs.voice.profiles,
        "embedding": prefs.embedding.profiles,
        "rerank": prefs.rerank.profiles,
        "decision": prefs.decision.profiles,
        "image": prefs.image_profiles,
    }.get(payer.profile_kind, {})
    profile = profiles.get(payer.profile_id)
    ratio = prefs.ai.plan_ratio(profile.model) if payer.profile_kind == "ai" and profile is not None else 1.0
    return profile, ratio


# The payers refused now, by (workspace, profile kind, profile id): said once when the refusals start and once when
# the profile is within its limit again, not on every call.
_REFUSING: set[tuple[str, str, str]] = set()
_REFUSING_LOCK = threading.Lock()


def stop_reason(workspace_path: Path, payer: Payer, billing: str) -> str | None:
    """Why a call for ``payer`` can't run now, in words; None when it can."""
    if not payer.profile_id or payer.profile_kind not in PROFILE_KINDS:
        return None
    try:
        profile, plan_ratio = _live_profile(workspace_path, payer)
        if profile is None:
            return None
        seen = meter_for(workspace_path).seen(payer.profile_kind, payer.profile_id)
    except Exception as exc:  # a limit we can't read must not stop the call (as an app's ask); it's logged
        log.error(f"❌ AI usage unreadable — {payer.profile_name or payer.profile_id}", error=str(exc), exc_info=True)
        return None
    why = why_limited(profile, billing, seen, plan_ratio=plan_ratio)
    key = (str(workspace_path), payer.profile_kind, payer.profile_id)
    label = getattr(profile, "label", "") or payer.profile_id
    with _REFUSING_LOCK:
        if why and key not in _REFUSING:
            _REFUSING.add(key)
            log.warning(
                f"⚠️ AI profile at its limit — {label}'s calls are refused: {why}",
                profile=payer.profile_id,
                profile_kind=payer.profile_kind,
                use=payer.use,
                spent_today=round(seen.spent_today(plan_ratio), 4),
            )
        elif not why and key in _REFUSING:
            _REFUSING.discard(key)
            log.info(f"✅ AI profile within its limit again — {label}", profile=payer.profile_id, use=payer.use)
    return f"{label}: {why}" if why else None


def check(workspace_path: Path, payer: Payer, billing: str) -> None:
    """Raise ``GateLimitReached`` when the payer's profile is at its limit."""
    why = stop_reason(workspace_path, payer, billing)
    if why:
        raise GateLimitReached(f"The AI limit is used — {why}", why)


# ------------------------------------------------------------------------------------------------- counting


def billing_of(model_id: str) -> str:
    """Who pays a model's calls: ``local`` for a home server's (free), else ``api`` (a provider's key)."""
    from ...domain.discovered_models import DISCOVERABLE_LOCAL_PROVIDERS

    return "local" if model_id.partition(":")[0] in DISCOVERABLE_LOCAL_PROVIDERS else "api"


# One writer for ai_calls in this process (a table written all day has one writer): the calls are written in order,
# off the event loop, and the caller never waits. Python waits for it at exit, so a CLI command's counts land.
_WRITER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-usage")
_WRITES: set[Future[None]] = set()
_WRITES_LOCK = threading.Lock()


def count(workspace_path: Path, call: UsageCall, profile_kind: str = "ai") -> Future[None]:
    """Count ``call`` in AI usage and in its profile's meter. Never raises (``store.record`` logs a failure)."""
    meter_for(workspace_path).add(profile_kind, call)
    limit_warning.after_call(workspace_path, call, profile_kind)
    future = _WRITER.submit(store.record, workspace_path, call)
    with _WRITES_LOCK:
        _WRITES.add(future)
    future.add_done_callback(_written)
    return future


def _written(future: Future[None]) -> None:
    with _WRITES_LOCK:
        _WRITES.discard(future)


async def count_async(workspace_path: Path, call: UsageCall, profile_kind: str = "ai") -> None:
    """``count``, awaited until the row is written (an ask answers once its usage is kept)."""
    await asyncio.wrap_future(count(workspace_path, call, profile_kind))


def flush(timeout: float = 10.0) -> None:
    """Wait for every count written so far (tests read ai_calls after a call)."""
    with _WRITES_LOCK:
        pending = list(_WRITES)
    futures_wait(pending, timeout=timeout)


# The meter reads ai_calls only after the counts already queued are written (short SQLite writes).
settle_counts_before_reads(lambda: flush(timeout=2.0))


def record(
    workspace_path: Path,
    payer: Payer,
    *,
    kind: str,
    model_id: str,
    billing: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    ms: int = 0,
    cost: float | None = 0.0,
    result: str = "ok",
) -> None:
    """Count one call made for ``payer`` by the spender of this context. ``cost`` None = priced at $0 for want of a
    price (``unpriced``); a home server's call is free. ``model_id`` is the catalog id (``provider:model``)."""
    spender = current_spender()
    provider, _, model = model_id.partition(":")
    billing = billing or billing_of(model_id)
    failed = result == "failed"
    notes = _NOTES.get()
    if notes is not None:
        notes.append(NotedCall(model_id, int(tokens_in or 0), int(tokens_out or 0), float(cost or 0.0), result))
    count(
        workspace_path,
        UsageCall(
            kind=kind,
            source=spender.source,
            use=spender.use or payer.use,
            profile_id=payer.profile_id,
            profile_name=payer.profile_name,
            provider=provider if model else "",
            model=model or provider,
            billing=billing,
            person_id=spender.person_id if spender.person_id is not None else usage_person.get(),
            label=spender.label,
            result=result,
            tokens_in=int(tokens_in or 0),
            tokens_out=int(tokens_out or 0),
            ms=int(ms or 0),
            cost=float(cost or 0.0),
            unpriced=int(billing == "api" and not failed and cost is None),
        ),
        payer.profile_kind,
    )


def token_cost(model_id: str, tokens_in: int, tokens_out: int, cached: int = 0, *, wrote_5m: int = 0,
               wrote_1h: int = 0) -> float | None:
    """A token-priced call's dollars from the catalog; None when the catalog has no price for it. ``cached``: the
    input tokens read from what the provider kept; ``wrote_5m`` and ``wrote_1h``: those it was asked to keep."""
    from ...domain.model_catalog import get_model_catalog

    estimate = get_model_catalog().estimate_token_usage_cost(
        model_id=model_id, input_tokens=tokens_in, output_tokens=tokens_out, cached_input_tokens=cached,
        cache_write_5m_tokens=wrote_5m, cache_write_1h_tokens=wrote_1h,
    )
    return estimate.estimated_total if estimate.pricing_available else None


def rerank_cost(model_id: str, processed_tokens: int) -> float | None:
    from ...domain.model_catalog import get_model_catalog

    estimate = get_model_catalog().estimate_rerank_cost(
        model_id=model_id, processed_tokens=processed_tokens, search_units=1
    )
    return estimate.estimated_total if estimate.pricing_available else None


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


# ------------------------------------------------------------------------------------------------- chat models


def _reply_usage(response: "LLMResult") -> dict[str, int]:
    """The tokens of one call's reply, by kind (``hiro_memory.replies.usage_from_metadata``)."""
    from hiro_memory.replies import usage_from_metadata

    for generations in response.generations:
        for generation in generations:
            meta = getattr(getattr(generation, "message", None), "usage_metadata", None)
            if meta:
                return usage_from_metadata(dict(meta))
    token_usage = (response.llm_output or {}).get("token_usage") or {}
    return {"input_tokens": int(token_usage.get("prompt_tokens") or 0),
            "output_tokens": int(token_usage.get("completion_tokens") or 0)}


class GateCallback(BaseCallbackHandler):
    """The gate on one chat model: each call is checked before it starts and counted when it ends (or fails).

    Inline and raising: a refusal (``GateLimitReached``) stops the call before it reaches the provider, and is
    raised to the code that asked."""

    raise_error = True
    run_inline = True

    def __init__(self, workspace_path: Path, payer: Payer, model_id: str) -> None:
        self._workspace_path = workspace_path
        self._payer = payer
        self._model_id = model_id
        self._billing = billing_of(model_id)
        self._started: dict[UUID, float] = {}

    def _start(self, run_id: UUID) -> None:
        check(self._workspace_path, self._payer, self._billing)
        self._started[run_id] = time.monotonic()

    def on_chat_model_start(self, serialized: dict[str, Any], messages: Any, *, run_id: UUID, **kwargs: Any) -> None:
        self._start(run_id)

    def on_llm_start(self, serialized: dict[str, Any], prompts: list[str], *, run_id: UUID, **kwargs: Any) -> None:
        self._start(run_id)

    def on_llm_end(self, response: "LLMResult", *, run_id: UUID, **kwargs: Any) -> None:
        started = self._started.pop(run_id, None)
        usage = _reply_usage(response)
        tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        cost = token_cost(self._model_id, tokens_in, tokens_out, usage.get("cached_input_tokens", 0),
                          wrote_5m=usage.get("cache_write_5m_tokens", 0),
                          wrote_1h=usage.get("cache_write_1h_tokens", 0)) if self._billing == "api" else 0.0
        record(
            self._workspace_path, self._payer, kind="question", model_id=self._model_id, billing=self._billing,
            tokens_in=tokens_in, tokens_out=tokens_out, ms=_elapsed_ms(started) if started else 0, cost=cost,
        )

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        started = self._started.pop(run_id, None)
        if started is None:
            return  # refused before it started: nothing was asked
        record(
            self._workspace_path, self._payer, kind="question", model_id=self._model_id, billing=self._billing,
            ms=_elapsed_ms(started), result="failed",
        )


def chat_model(
    workspace_path: Path,
    model_id: str,
    payer: Payer,
    *,
    tuning: "ModelTuning | None" = None,
    workspace_id: str | None = None,
    credential_store: "CredentialStore | None" = None,
) -> Any:
    """A LangChain chat model whose every call goes through the gate. ValueError as ``model_factory`` raises it (an
    unknown model, a provider not set up)."""
    from ...domain.model_factory import build_chat_model_from_tuning

    return build_chat_model_from_tuning(
        model_id,
        workspace_path=workspace_path,
        workspace_id=workspace_id,
        tuning=tuning,
        credential_store=credential_store,
        callbacks=[GateCallback(workspace_path, payer, model_id)],
    )


def chat_model_for(
    workspace_path: Path,
    resolved: "ResolvedModel",
    use: str,
    *,
    workspace_id: str | None = None,
    credential_store: "CredentialStore | None" = None,
) -> Any:
    """``chat_model`` for one of Hiro's jobs as its resolver gave it (its model, tuning and AI profile)."""
    from ...domain.preferences import ModelTuning

    return chat_model(
        workspace_path,
        resolved.model_id,
        Payer(use, "ai", resolved.profile_id or "", resolved.profile_name or ""),
        tuning=ModelTuning(
            temperature=resolved.temperature,
            max_tokens=resolved.max_tokens,
            thinking=resolved.thinking,
            num_ctx=resolved.num_ctx,
        ),
        workspace_id=workspace_id,
        credential_store=credential_store,
    )


# ------------------------------------------------------------------------------------------------- embeddings, reranking


class _Rebuilt:
    """A client built on first use and again after the credentials change; a build that fails says why at each use
    until one works."""

    def __init__(self, build: Callable[[], Any], what: str) -> None:
        self._build = build
        self._what = what
        self._lock = threading.Lock()
        self._client: Any = None
        self._generation = -1
        self._why_not = ""

    def prime(self) -> None:
        """Build now, raising the builder's ValueError (an unknown model, a provider not set up) to the caller."""
        generation = providers_generation()
        with self._lock:
            self._client, self._why_not, self._generation = self._build(), "", generation

    def get(self) -> Any:
        generation = providers_generation()
        with self._lock:
            if self._generation != generation:
                self._generation = generation
                try:
                    self._client, self._why_not = self._build(), ""
                except ValueError as exc:  # the provider isn't set up here (a fresh workspace, AI off): said at use
                    self._client, self._why_not = None, f"{self._what} can't be used: {exc}"
                    log.warning(f"⚠️ {self._what} not available — its calls fail until its provider is set up", reason=str(exc))
            if self._client is None:
                raise RuntimeError(self._why_not)
            return self._client


class GatedEmbedder:
    """A catalog embedding model as the memory library's ``EmbeddingBackend``, through the gate (module notes).
    ``build`` makes the provider's backend (``embed_texts``); the tokens are estimated from the text, as the
    knowledge ledger's rows are."""

    def __init__(self, workspace_path: Path, payer: Payer, model_id: str, dimension: int, build: Callable[[], Any]) -> None:
        self.model_id = model_id
        self.model_name = model_id
        self.dimension = dimension
        self._workspace_path = workspace_path
        self._payer = payer
        self._billing = billing_of(model_id)
        self._client = _Rebuilt(build, f"The embedder {model_id}")

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        from hiro_memory.replies import estimate_text_tokens

        check(self._workspace_path, self._payer, self._billing)
        client = self._client.get()
        started = time.monotonic()
        try:
            vectors = client.embed_texts(texts)
        except Exception:
            record(self._workspace_path, self._payer, kind="embedding", model_id=self.model_id, billing=self._billing,
                   ms=_elapsed_ms(started), result="failed")
            raise
        tokens = sum(estimate_text_tokens(t) for t in texts)
        record(
            self._workspace_path, self._payer, kind="embedding", model_id=self.model_id, billing=self._billing,
            tokens_in=tokens, ms=_elapsed_ms(started),
            cost=token_cost(self.model_id, tokens, 0) if self._billing == "api" else 0.0,
        )
        return vectors


class GatedReranker(BaseDocumentCompressor):
    """A catalog reranker as a LangChain document compressor, through the gate (module notes). The processed tokens
    are counted as the provider bills them: the query once per document, plus the documents."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    _workspace_path: Path = PrivateAttr()
    _payer: Payer = PrivateAttr()
    _model_id: str = PrivateAttr()
    _client: _Rebuilt = PrivateAttr()

    def __init__(self, workspace_path: Path, payer: Payer, model_id: str, build: Callable[[], Any]) -> None:
        super().__init__()
        self._workspace_path = workspace_path
        self._payer = payer
        self._model_id = model_id
        self._client = _Rebuilt(build, f"The reranker {model_id}")

    def prime(self) -> None:
        """Build the client now (``resolve_reranker`` raises an unusable model at once, as before the gate)."""
        self._client.prime()

    def compress_documents(self, documents: Sequence[Document], query: str, callbacks: Any = None) -> Sequence[Document]:
        if not documents:
            return []
        from hiro_memory.replies import estimate_text_tokens

        billing = billing_of(self._model_id)
        check(self._workspace_path, self._payer, billing)
        client = self._client.get()
        started = time.monotonic()
        try:
            ranked = client.compress_documents(documents, query, callbacks=callbacks)
        except Exception:
            record(self._workspace_path, self._payer, kind="rerank", model_id=self._model_id, billing=billing,
                   ms=_elapsed_ms(started), result="failed")
            raise
        processed = estimate_text_tokens(query) * len(documents) + sum(
            estimate_text_tokens(d.page_content or "") for d in documents
        )
        record(
            self._workspace_path, self._payer, kind="rerank", model_id=self._model_id, billing=billing,
            tokens_in=processed, ms=_elapsed_ms(started),
            cost=rerank_cost(self._model_id, processed) if billing == "api" else 0.0,
        )
        return ranked
