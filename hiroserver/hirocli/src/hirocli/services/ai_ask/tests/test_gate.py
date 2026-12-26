"""The core's AI gate (the plan "Hiro Row 1 - Ground", phase 12), with fakes only: no call reaches a provider.

Every call is counted in AI usage under the profile that pays and the spender of its context; a call whose profile is
at its limit is refused before it reaches the provider, except inside a person's turn, which was checked when it
started; a saved key reaches what memory holds from its next call, and memory is never closed for it.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult, LLMResult

from hirocli.domain.preferences import WorkspacePreferences
from hirocli.services.ai_ask import gate, usage
from hirocli.services.ai_ask.gate import (
    GateCallback,
    GatedEmbedder,
    GatedReranker,
    GateLimitReached,
    Payer,
    spending,
)
from hirocli.services.ai_usage.store import read_rows

MAIN = Payer("memory", "ai", "main", "Main")
TOKEN_COST = gate.token_cost  # the real one: the other tests' calls cost $0.25


class _Chat(BaseChatModel):
    """A chat model that answers (100 tokens in, 20 out) or fails; ``calls`` counts what reached it."""

    fail: bool = False
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider down")
        reply = AIMessage(content="ok", usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120})
        return ChatResult(generations=[ChatGeneration(message=reply)])


def _model(ws: Path, payer: Payer = MAIN, *, fail: bool = False) -> _Chat:
    return _Chat(fail=fail, callbacks=[GateCallback(ws, payer, "openai:gpt-test")])


def _live(monkeypatch: pytest.MonkeyPatch, prefs: dict[str, Any]) -> None:
    """The live preferences the gate reads a profile's limit from."""
    current = WorkspacePreferences.model_validate(prefs)
    monkeypatch.setattr(
        "hirocli.runtime.preferences_runtime.preferences_runtime_for", lambda wp: type("R", (), {"current": current})()
    )


def _rows(ws: Path) -> list[dict[str, Any]]:
    gate.flush()
    now = datetime.now(UTC)
    return read_rows(ws, now - timedelta(hours=2), now + timedelta(hours=1))


@pytest.fixture(autouse=True)
def _priced(monkeypatch: pytest.MonkeyPatch) -> None:
    # The catalog's prices aren't what's tested: a token-priced call costs $0.25 here.
    monkeypatch.setattr(gate, "token_cost", lambda model_id, tokens_in, tokens_out, cached=0, **_wrote: 0.25)
    monkeypatch.setattr(gate, "rerank_cost", lambda model_id, processed: 0.01)
    gate._REFUSING.clear()


# ── Chat models ──────────────────────────────────────────────────────────────────────────────────


def test_a_call_is_counted_under_its_profile_and_the_spender_of_its_context(tmp_path: Path) -> None:
    with spending(source="home", use="notify", person_id="cp-kid", label="Door"):
        assert _model(tmp_path).invoke("hi").content == "ok"
    (row,) = _rows(tmp_path)
    assert (row["kind"], row["source"], row["use_id"], row["profile_id"], row["person_id"], row["label"]) == (
        "question", "home", "notify", "main", "cp-kid", "Door",
    )
    assert (row["provider"], row["model"], row["tokens_in"], row["tokens_out"], row["requests"]) == (
        "openai", "gpt-test", 100, 20, 1,
    )
    assert row["cost"] == pytest.approx(0.25)


def test_a_claude_call_costs_what_it_read_and_kept_at_their_own_prices(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(gate, "token_cost", TOKEN_COST)
    reply = AIMessage(content="ok", usage_metadata={
        "input_tokens": 10_000, "output_tokens": 100, "total_tokens": 10_100,
        "input_token_details": {"cache_read": 6_000, "cache_creation": 0, "ephemeral_5m_input_tokens": 2_000,
                                "ephemeral_1h_input_tokens": 1_000}})
    callback = GateCallback(tmp_path, MAIN, "anthropic:claude-sonnet-5-6")
    run_id = uuid4()
    callback.on_chat_model_start({}, [], run_id=run_id)
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=reply)]]), run_id=run_id)
    (row,) = _rows(tmp_path)
    # $2 plain, $0.10 read, $2.50 kept 5 minutes, $4 kept an hour, $10 written, a million
    assert row["cost"] == pytest.approx((1_000 * 2 + 6_000 * 0.10 + 2_000 * 2.50 + 1_000 * 4 + 100 * 10) / 1_000_000)
    assert (row["tokens_in"], row["tokens_out"]) == (10_000, 100)


def test_without_a_spender_the_call_is_hiros_for_the_models_own_use(tmp_path: Path) -> None:
    asyncio.run(_model(tmp_path).ainvoke("hi"))
    (row,) = _rows(tmp_path)
    assert (row["source"], row["use_id"]) == ("hiro", "memory")


def test_a_failed_call_is_counted_failed_at_no_cost(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="provider down"):
        _model(tmp_path, fail=True).invoke("hi")
    (row,) = _rows(tmp_path)
    assert (row["result"], row["cost"]) == ("failed", 0)


def test_a_call_past_its_profiles_limit_is_refused_before_the_provider(tmp_path: Path, monkeypatch) -> None:
    _live(monkeypatch, {"ai": {"profiles": {"main": {"label": "Main", "model": "google:gemini-3.8-flash", "max_cost_day": 0.4}}}})
    model = _model(tmp_path)
    model.invoke("one")
    model.invoke("two")  # $0.50 now, past its $0.40
    with pytest.raises(GateLimitReached, match=r"Main: its \$0.4 for today is used"):
        model.invoke("three")
    assert model.calls == 2 and len(_rows(tmp_path)) == 1 and _rows(tmp_path)[0]["requests"] == 2
    # A profile with no limit, or no profile, isn't held by Main's.
    _model(tmp_path, Payer("vision")).invoke("four")


def test_a_persons_turn_is_checked_before_every_round(tmp_path: Path, monkeypatch) -> None:
    _live(monkeypatch, {"ai": {"profiles": {"main": {"label": "Main", "model": "google:gemini-3.8-flash", "max_cost_day": 0.2}}}})
    model = _model(tmp_path)
    with spending(source="hiro", person_id="maro"):
        model.invoke("one")  # $0.25: past its $0.20 once it ran
        with pytest.raises(GateLimitReached) as raised:
            model.invoke("the next round of the same reply")
    assert model.calls == 1
    assert raised.value.why == "Main: its $0.2 for today is used (again after midnight)"


def test_the_meter_adds_each_count_without_reading_the_usage_again(tmp_path: Path, monkeypatch) -> None:
    meter = usage.meter_for(tmp_path)
    assert meter.seen("ai", "main").cost_today == 0

    def unread(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("read ai_calls again")

    monkeypatch.setattr(usage, "profile_usage", unread)
    _model(tmp_path).invoke("hi")
    seen = meter.seen("ai", "main")
    assert (seen.cost_today, seen.asks_this_hour) == (pytest.approx(0.25), 1)


# ── Embeddings and reranking ─────────────────────────────────────────────────────────────────────


class _Embeddings:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.texts += texts
        return [[0.1, 0.2, 0.3] for _ in texts]


def test_an_embedding_is_counted_and_its_client_is_built_again_after_a_key_change(tmp_path: Path, monkeypatch) -> None:
    built: list[_Embeddings] = []
    generation = {"n": 1}
    monkeypatch.setattr(gate, "providers_generation", lambda: generation["n"])

    def build() -> _Embeddings:
        built.append(_Embeddings())
        return built[-1]

    embedder = GatedEmbedder(tmp_path, Payer("knowledge", "embedding", "emb", "Emb"), "openai:emb-test", 3, build)
    assert built == []  # built at first use, never at start
    embedder.embed_texts(["hello there"])
    embedder.embed_texts(["again"])
    assert len(built) == 1
    generation["n"] = 2  # a key was saved
    embedder.embed_texts(["with the new key"])
    assert len(built) == 2 and built[1].texts == ["with the new key"]
    (row,) = _rows(tmp_path)
    assert (row["kind"], row["use_id"], row["profile_id"], row["requests"]) == ("embedding", "knowledge", "emb", 3)
    assert row["tokens_in"] > 0


def test_an_embedding_profile_past_its_limit_is_refused(tmp_path: Path, monkeypatch) -> None:
    _live(monkeypatch, {"embedding": {"profiles": {"emb": {"label": "Emb", "model": "openai:emb-test", "max_cost_day": 0.3}}}})
    client = _Embeddings()
    embedder = GatedEmbedder(tmp_path, Payer("knowledge", "embedding", "emb", "Emb"), "openai:emb-test", 3, lambda: client)
    embedder.embed_texts(["one"])
    embedder.embed_texts(["two"])
    with pytest.raises(GateLimitReached, match="Emb: its"):
        embedder.embed_texts(["three"])
    assert client.texts == ["one", "two"]


def test_a_provider_not_set_up_says_why_at_use(tmp_path: Path) -> None:
    def build() -> Any:
        raise ValueError("Provider 'openai' is not configured")

    embedder = GatedEmbedder(tmp_path, Payer("knowledge"), "openai:emb-test", 3, build)
    with pytest.raises(RuntimeError, match="'openai' is not configured"):
        embedder.embed_texts(["hi"])


def test_a_rerank_is_counted_with_the_tokens_it_processed(tmp_path: Path) -> None:
    class _Ranker:
        def compress_documents(self, documents: Any, query: str, callbacks: Any = None) -> list[Document]:
            return list(reversed(documents))

    reranker = GatedReranker(tmp_path, Payer("graph", "rerank", "rr", "Ranker"), "cohere:rerank-test", _Ranker)
    docs = [Document(page_content="a fact"), Document(page_content="another fact")]
    assert [d.page_content for d in reranker.compress_documents(docs, "which fact")] == ["another fact", "a fact"]
    (row,) = _rows(tmp_path)
    assert (row["kind"], row["use_id"], row["profile_id"], row["provider"]) == ("rerank", "graph", "rr", "cohere")
    assert row["tokens_in"] > 0 and row["cost"] == pytest.approx(0.01)


# ── Speech to text ───────────────────────────────────────────────────────────────────────────────


def _gemini_stt() -> Any:
    """A speech-to-text provider that hears "hello", counting its calls."""
    from hirocli.services.stt.provider import ModelInfo, STTProvider, TranscriptionResult

    class _Gemini(STTProvider):
        calls = 0

        @property
        def name(self) -> str:
            return "gemini"

        def is_available(self) -> bool:
            return True

        def supported_models(self) -> list[ModelInfo]:
            return [ModelInfo(model_id="gemini-stt-test", provider="gemini", display_name="Test")]

        async def transcribe(self, audio_bytes: bytes, *, model: str | None = None, **kwargs: object) -> TranscriptionResult:
            self.calls += 1
            return TranscriptionResult(text="hello", usage_metadata={"audio_tokens": 50, "output_tokens": 5})

    return _Gemini()


def test_a_voice_note_is_counted_as_a_transcription_under_the_catalogs_provider(tmp_path: Path, monkeypatch) -> None:
    from hirocli.services.stt.service import STTService

    _live(monkeypatch, {})
    stt = STTService([_gemini_stt()], workspace_path=tmp_path, catalog_providers={"gemini": "google"},
                     payer=Payer("voice_notes", "listen", "listen", "Transcription"))
    with spending(person_id="cp-mom"):
        assert asyncio.run(stt.transcribe("aGVsbG8=", audio_seconds=2.0)).text == "hello"
    (row,) = _rows(tmp_path)
    assert (row["kind"], row["source"], row["use_id"], row["provider"], row["model"], row["person_id"]) == (
        "transcription", "hiro", "voice_notes", "google", "gemini-stt-test", "cp-mom",
    )
    assert (row["tokens_in"], row["tokens_out"], row["profile_id"]) == (50, 5, "listen")


def test_a_voice_note_past_its_profiles_daily_limit_is_refused_before_the_provider(tmp_path: Path, monkeypatch) -> None:
    from hirocli.services.stt.service import STTService

    _live(monkeypatch, {"listen": {"profiles": {"listen": {
        "label": "Voice notes", "model": "google:gemini-stt-test", "max_cost_day": 0.4}}}})
    payer = Payer("voice_notes", "listen", "listen", "Voice notes")
    provider = _gemini_stt()
    stt = STTService([provider], workspace_path=tmp_path, catalog_providers={"gemini": "google"}, payer=payer)
    for _ in range(2):  # $0.50 today, past its $0.40
        gate.record(tmp_path, payer, kind="transcription", model_id="google:gemini-stt-test", cost=0.25)
    with pytest.raises(GateLimitReached) as raised:
        asyncio.run(stt.transcribe("aGVsbG8="))
    assert raised.value.why == "Voice notes: its $0.4 for today is used (again after midnight)"
    assert provider.calls == 0


# ── A saved key and memory ───────────────────────────────────────────────────────────────────────


class _Memory:
    """Memory with a save in progress: it must finish on the service it started on."""

    def __init__(self) -> None:
        self.forgot = 0
        self.closed = False
        self.saved = asyncio.Event()

    def forget_models(self) -> None:
        self.forgot += 1

    async def save(self) -> str:
        await self.saved.wait()
        if self.closed:
            raise RuntimeError("closed mid-write")
        return "saved"

    async def close(self) -> None:
        self.closed = True


def _manager(memory: _Memory | None) -> SimpleNamespace:
    cleared: list[bool] = []
    attach_calls: list[str] = []

    async def attach(*, context: str) -> bool:
        attach_calls.append(context)
        return True

    return SimpleNamespace(
        _memory=memory,
        _graph=SimpleNamespace(services=SimpleNamespace(memory_retrieval_models=SimpleNamespace(clear=lambda: cleared.append(True)))),
        _attach_new_memory_service=attach,
        cleared=cleared,
        attach_calls=attach_calls,
    )


def test_a_memory_save_running_while_a_key_is_saved_finishes_and_the_next_call_builds_with_the_new_key() -> None:
    from hirocli.runtime.agent_manager import AgentManager

    async def scenario() -> None:
        memory = _Memory()
        manager = _manager(memory)
        save = asyncio.create_task(memory.save())
        await asyncio.sleep(0)
        assert await AgentManager._memory_after_key_change(manager) is True  # type: ignore[arg-type]
        memory.saved.set()
        assert await save == "saved"
        assert manager._memory is memory and not memory.closed  # the same service, still open
        assert memory.forgot == 1 and manager.cleared == [True]  # its models are built again at the next call
        assert manager.attach_calls == []

    asyncio.run(scenario())


def test_with_no_memory_yet_a_saved_key_builds_it() -> None:
    from hirocli.runtime.agent_manager import AgentManager

    manager = _manager(None)
    assert asyncio.run(AgentManager._memory_after_key_change(manager)) is True  # type: ignore[arg-type]
    assert manager.attach_calls == ["providers change"]


# ── Images ───────────────────────────────────────────────────────────────────────────────────────


def test_an_image_profile_past_its_dollars_for_the_day_is_refused(tmp_path: Path, monkeypatch) -> None:
    _live(monkeypatch, {"image_profiles": {"portrait": {"label": "Portrait", "max_cost_day": 0.05}}})
    portrait = Payer("image_generation", "image", "portrait", "Portrait")
    gate.check(tmp_path, portrait, "api")
    gate.record(tmp_path, portrait, kind="image", model_id="cloudflare:flux-test", cost=0.06)
    with pytest.raises(GateLimitReached, match="Portrait: its"):
        gate.check(tmp_path, portrait, "api")
