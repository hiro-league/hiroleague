"""The decision client (Hiro Row 1 - Body, phase 5), against a small fake provider on 127.0.0.1: nothing reaches one.

OpenAI's shape takes the conversation with its roles and answers in a list; the shared shape (Cloudflare's here, as
Google's, OpenRouter's and Ollama's) takes plain text and a map of questions, and names a score's levels back. Every
call is counted in AI usage as a decision under its profile; a provider's refusal is a DecisionError, counted as
failed and never sent again; a profile at its limit stops the call before it leaves.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.preferences import WorkspacePreferences
from hirocli.services.ai_ask import decisions, gate
from hirocli.services.ai_ask.decisions import (
    DEVELOPER,
    HIRO,
    PERSON,
    Ask,
    Choice,
    DecisionError,
    DecisionTimedOut,
    Score,
    _Where,
    decide,
)
from hirocli.services.ai_ask.gate import GateLimitReached, Payer
from hirocli.services.ai_usage.store import read_rows

PAYER = Payer("feelings", "decision", "picker", "Feeling picker")
ASK = Ask(
    turns=((DEVELOPER, "Decide the face."), (PERSON, "I passed!"), (HIRO, "Well done!")),
    questions=(Choice("feeling", "Which feeling?", {"happy": "glad", "sad": "down"}),
               Score("strength", "How strongly?", (("barely", "faint"), ("fully", "all of it")))),
    speakers={PERSON: "Joe", HIRO: "Hiro"},
)


class _Provider:
    """A fake decision provider: answers each POST with ``reply`` (status, JSON) and keeps the bodies it got."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.reply: tuple[int, dict[str, Any]] = (200, {})
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (http.server's name)
                length = int(self.headers.get("Content-Length") or 0)
                provider.bodies.append(json.loads(self.rfile.read(length)))
                status, data = provider.reply
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/decide"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Provider]:
    fake = _Provider()
    monkeypatch.setattr(decisions, "_where", lambda ws, model_id: _Where(fake.url, {}, model_id.partition(":")[2]))
    current = WorkspacePreferences.model_validate(
        {"decision": {"profiles": {"picker": {"label": "Feeling picker", "model": "openai:gpt-6-luna"}}}})
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.preferences_runtime_for",
                        lambda wp: type("R", (), {"current": current})())
    gate._REFUSING.clear()
    yield fake
    fake.server.shutdown()


def _calls(ws: Path) -> list[dict[str, Any]]:
    gate.flush()
    now = datetime.now(UTC)
    return [r for r in read_rows(ws, now - timedelta(hours=2), now + timedelta(hours=1)) if r["kind"] == "decision"]


def test_openai_reads_the_conversation_with_its_roles_and_its_answers_come_back_by_name(
        tmp_path: Path, provider: _Provider) -> None:
    provider.reply = (200, {"answers": [
        {"type": "choice", "name": "feeling", "choice": "happy", "confidence": 0.9,
         "probabilities": [{"value": "happy", "probability": 0.92}, {"value": "sad", "probability": 0.08}]},
        {"type": "score", "name": "strength", "score": 0.8, "confidence": 0.7,
         "probabilities": [{"value": 0, "label": "barely", "probability": 0.2},
                           {"value": 1, "label": "fully", "probability": 0.8}]}],
        "usage": {"input_tokens": 900, "output_tokens": 0}})
    decided = asyncio.run(decide(tmp_path, "openai:gpt-6-luna", PAYER, ASK, timeout_s=5))
    body = provider.bodies[0]
    assert body["model"] == "gpt-6-luna"
    assert [(m["role"], m["content"]) for m in body["input"]] == [
        ("developer", "Decide the face."), ("user", "I passed!"), ("assistant", "Well done!")]
    assert body["questions"][0]["choices"] == [{"value": "happy", "description": "glad"},
                                               {"value": "sad", "description": "down"}]
    assert decided.answers["feeling"].choice == "happy"
    assert decided.answers["feeling"].probabilities["happy"] == 0.92
    assert decided.answers["strength"].score == 0.8
    assert decided.answers["strength"].probabilities == {"barely": 0.2, "fully": 0.8}
    calls = _calls(tmp_path)
    assert len(calls) == 1
    assert (calls[0]["profile_id"], calls[0]["tokens_in"], calls[0]["result"]) == ("picker", 900, "ok")
    assert calls[0]["cost"] == pytest.approx(0.00009)  # 900 input tokens at the catalog's $0.10 a million


def test_cloudflare_reads_plain_text_and_names_a_scores_levels_back(tmp_path: Path, provider: _Provider) -> None:
    provider.reply = (200, {"success": True, "result": {"model": "clef-flash", "answers": {
        "feeling": {"type": "choice", "choice": "happy", "probabilities": {"happy": 0.7, "sad": 0.3},
                    "confidence": 0.5},
        "strength": {"type": "score", "score": 1.0, "legend": {"0": "barely", "1": "fully"},
                     "probabilities": {"0": 0.0, "1": 1.0}, "confidence": 0.9}},
        "usage": {"input_tokens": 300, "output_tokens": 2}}})
    decided = asyncio.run(decide(tmp_path, "cloudflare:clef-flash", PAYER, ASK, timeout_s=5))
    body = provider.bodies[0]
    assert body["model"] == "clef-flash"
    assert body["state"] == "Decide the face.\n\nJoe: I passed!\n\nHiro: Well done!"
    assert body["questions"]["feeling"] == {"type": "choice", "instructions": "Which feeling?",
                                            "criteria": {"happy": "glad", "sad": "down"}}
    assert body["questions"]["strength"]["criteria"] == ["barely: faint", "fully: all of it"]
    assert decided.answers["feeling"].choice == "happy"
    assert decided.answers["strength"].probabilities == {"barely": 0.0, "fully": 1.0}
    assert _calls(tmp_path)[0]["tokens_in"] == 300


def test_google_sends_the_text_as_its_input(tmp_path: Path, provider: _Provider) -> None:
    provider.reply = (200, {"answers": {"feeling": {"type": "choice", "choice": "sad",
                                                    "probabilities": {"happy": 0.1, "sad": 0.9}}},
                            "usage": {"total_input_tokens": 120, "total_output_tokens": 0}})
    decided = asyncio.run(decide(tmp_path, "google:gemini-decision-2", PAYER, ASK, timeout_s=5))
    assert "input" in provider.bodies[0] and "state" not in provider.bodies[0]
    assert decided.answers["feeling"].choice == "sad" and decided.tokens_in == 120


def test_a_providers_refusal_is_words_for_a_person_and_counted_as_failed(tmp_path: Path,
                                                                        provider: _Provider) -> None:
    provider.reply = (400, {"error": {"code": "safety", "message": "The input was blocked"}})
    with pytest.raises(DecisionError, match="400, The input was blocked"):
        asyncio.run(decide(tmp_path, "google:gemini-decision-2", PAYER, ASK, timeout_s=5))
    assert len(provider.bodies) == 1  # a paid call is never sent twice
    assert [c["result"] for c in _calls(tmp_path)] == ["failed"]


def test_no_answer_in_time_is_told_from_another_failure(tmp_path: Path, provider: _Provider,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*_: Any, **__: Any) -> None:
        raise decisions.httpx.ReadTimeout("slow")

    monkeypatch.setattr(decisions.httpx.AsyncClient, "post", slow)
    with pytest.raises(DecisionTimedOut, match="no answer within 5 s"):
        asyncio.run(decide(tmp_path, "openai:gpt-6-luna", PAYER, ASK, timeout_s=5))
    assert [c["result"] for c in _calls(tmp_path)] == ["failed"]


def test_a_profile_at_its_limit_stops_the_call_before_it_leaves(tmp_path: Path, provider: _Provider,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "stop_reason", lambda ws, payer, billing: "Feeling picker: its $1 for today is used")
    with pytest.raises(GateLimitReached):
        asyncio.run(decide(tmp_path, "openai:gpt-6-luna", PAYER, ASK, timeout_s=5))
    assert provider.bodies == []


def test_a_provider_the_core_has_no_client_for_is_refused_in_words(tmp_path: Path) -> None:
    with pytest.raises(DecisionError, match="no client for anthropic"):
        asyncio.run(decide(tmp_path, "anthropic:claude-haiku-5-5", PAYER, ASK, timeout_s=5))


def test_an_environment_whose_ai_is_a_stand_in_asks_no_provider(tmp_path: Path, provider: _Provider,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decisions.switchboard, "mode", lambda system: "fake")
    with pytest.raises(DecisionError, match="AI is fake here"):
        asyncio.run(decide(tmp_path, "openai:gpt-6-luna", PAYER, ASK, timeout_s=5))
    assert provider.bodies == [] and _calls(tmp_path) == []
