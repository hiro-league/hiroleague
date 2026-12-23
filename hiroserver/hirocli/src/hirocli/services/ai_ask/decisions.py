"""The core's one client for decision models (Hiro Row 1 - Body, phase 5): every decision call goes through here.

A decision model answers typed questions about a text with a probability for every option, never free text. The
caller asks in one shape (:class:`Ask`: a conversation and its questions), names the decision profile that pays, and
gets one shape back (:class:`Decided`), whatever the provider. Every call is checked by the AI gate before it goes and
counted after it (``kind="decision"``), at the catalog's input price: no provider charges for a decision's output.

The providers speak two shapes (checked against each maker's docs, Dec 16, 2026):

- **OpenAI** (``POST /v1/decisions``, ``gpt-6-luna``): ``input`` may be the conversation itself (a developer message,
  the person's, Hiro's); ``questions`` is a list with ``choices`` / ``levels``; ``answers`` come back as a list.
- **The shared shape** (Google's ``v1beta/decisions``, OpenRouter's ``/api/v1/decisions``, Cloudflare's Workers AI
  Clef, Ollama's ``/v1/systemone``): the text goes in ``input`` (Google) or ``state`` (the rest), as plain text since
  none takes roles; ``questions`` is a map of id to ``{type, instructions, criteria}``, a choice's ``criteria`` an
  object of option to description, a score's a list of levels, lowest first; ``answers`` come back as a map, with
  ``probabilities`` an object. Cloudflare also wants ``model`` in the body and wraps its answer in ``result``.

A new provider is one entry in :data:`_SHAPES`. A paid POST is never sent twice: a failure is a :class:`DecisionError`
with words for a person, and the caller goes on without the answer.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from hiro_commons import switchboard
from hiro_commons.log import Logger

from .gate import Payer, billing_of, check, record, token_cost

log = Logger.get("AI.DECISIONS")

KIND = "decision"  # the catalog's kind, the profile kind and the calls' kind in AI usage

# Who said a turn of the conversation a decision reads
DEVELOPER = "developer"  # what the decision is for: the model's instructions
PERSON = "person"  # a person's message
HIRO = "hiro"  # what Hiro said


@dataclass(frozen=True)
class Choice:
    """A question with one answer among ``options`` (option id → what it means)."""

    name: str
    instructions: str
    options: Mapping[str, str]


@dataclass(frozen=True)
class Score:
    """A question answered on ``levels`` (label, what it means), lowest first."""

    name: str
    instructions: str
    levels: tuple[tuple[str, str], ...]


Question = Choice | Score


@dataclass(frozen=True)
class Ask:
    """What a decision reads: the conversation, in order, as (who, text), ``DEVELOPER`` first; and the questions.
    ``speakers`` names the people and Hiro in the plain-text form the shared shape sends."""

    turns: tuple[tuple[str, str], ...]
    questions: tuple[Question, ...]
    speakers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Answer:
    """One question's answer: the chosen option (a choice) or the level as a number from 0 (a score), how likely each
    option or level was, and how sure the model is. ``refused`` when the model gave no answer to it."""

    name: str
    choice: str = ""
    score: float | None = None
    probabilities: Mapping[str, float] = field(default_factory=dict)
    confidence: float | None = None
    refused: bool = False


@dataclass(frozen=True)
class Decided:
    """A decision: each question's answer by name, the input tokens it was charged for, and how long it took."""

    answers: Mapping[str, Answer]
    tokens_in: int
    elapsed_ms: int


class DecisionError(RuntimeError):
    """A decision that couldn't be had: the message is words for a person."""


class DecisionTimedOut(DecisionError):
    """No answer within the caller's time limit."""


@dataclass(frozen=True)
class _Where:
    url: str
    headers: Mapping[str, str]
    api_model: str


def _texts(ask: Ask) -> str:
    """The conversation as the shared shape's plain text: the instructions, then each message after its speaker."""
    parts: list[str] = []
    for who, text in ask.turns:
        if who == DEVELOPER:
            parts.append(text)
        else:
            parts.append(f"{ask.speakers.get(who, who)}: {text}")
    return "\n\n".join(parts)


# --------------------------------------------------------------------------------------------- the two shapes


class _OpenAIShape:
    """``POST /v1/decisions`` (module notes)."""

    def body(self, ask: Ask, api_model: str) -> dict[str, Any]:
        roles = {DEVELOPER: "developer", PERSON: "user", HIRO: "assistant"}
        questions: list[dict[str, Any]] = []
        for q in ask.questions:
            if isinstance(q, Choice):
                questions.append({"type": "choice", "name": q.name, "instructions": q.instructions,
                                  "choices": [{"value": k, "description": v} for k, v in q.options.items()]})
            else:
                questions.append({"type": "score", "name": q.name, "instructions": q.instructions,
                                  "levels": [{"label": label, "description": d} for label, d in q.levels]})
        return {"model": api_model, "questions": questions,
                "input": [{"type": "message", "role": roles[who], "content": text} for who, text in ask.turns]}

    def answers(self, data: Mapping[str, Any], ask: Ask) -> tuple[dict[str, Answer], int]:
        found: dict[str, Answer] = {}
        for item in data.get("answers") or []:
            name = str(item.get("name") or "")
            kind = item.get("type")
            if kind == "refusal":
                found[name] = Answer(name, refused=True)
            elif kind == "choice":
                found[name] = Answer(name, choice=str(item.get("choice") or ""), confidence=item.get("confidence"),
                                     probabilities={str(p["value"]): float(p["probability"])
                                                    for p in item.get("probabilities") or []})
            elif kind == "score":
                found[name] = Answer(name, score=float(item["score"]), confidence=item.get("confidence"),
                                     probabilities={str(p.get("label") or p.get("value")): float(p["probability"])
                                                    for p in item.get("probabilities") or []})
        return found, int((data.get("usage") or {}).get("input_tokens") or 0)


class _SharedShape:
    """Google's, OpenRouter's, Cloudflare's and Ollama's shape (module notes). ``input_key`` is ``input`` (Google)
    or ``state``; ``wrapped`` when the answer comes inside ``result`` (Cloudflare)."""

    def __init__(self, input_key: str = "state", *, wrapped: bool = False) -> None:
        self._input_key = input_key
        self._wrapped = wrapped

    def body(self, ask: Ask, api_model: str) -> dict[str, Any]:
        questions: dict[str, Any] = {}
        for q in ask.questions:
            if isinstance(q, Choice):
                questions[q.name] = {"type": "choice", "instructions": q.instructions, "criteria": dict(q.options)}
            else:
                questions[q.name] = {"type": "score", "instructions": q.instructions,
                                     "criteria": [f"{label}: {d}" if d else label for label, d in q.levels]}
        return {"model": api_model, self._input_key: _texts(ask), "questions": questions}

    def answers(self, data: Mapping[str, Any], ask: Ask) -> tuple[dict[str, Answer], int]:
        if self._wrapped:
            data = data.get("result") or {}
        levels = {q.name: [label for label, _ in q.levels] for q in ask.questions if isinstance(q, Score)}
        found: dict[str, Answer] = {}
        for name, item in (data.get("answers") or {}).items():
            kind = item.get("type")
            probabilities = {str(k): float(v) for k, v in (item.get("probabilities") or {}).items()}
            if kind == "refusal":
                found[name] = Answer(name, refused=True)
            elif kind == "choice":
                found[name] = Answer(name, choice=str(item.get("choice") or ""), confidence=item.get("confidence"),
                                     probabilities=probabilities)
            elif kind == "score":
                # A level comes back by its index ("0", "1"…): named by the label it was asked with
                labels = levels.get(name, [])
                named = {labels[int(k)] if k.isdigit() and int(k) < len(labels) else k: v
                         for k, v in probabilities.items()}
                found[name] = Answer(name, score=float(item["score"]), confidence=item.get("confidence"),
                                     probabilities=named)
        usage = data.get("usage") or {}
        return found, int(usage.get("input_tokens") or usage.get("total_input_tokens") or 0)


_OPENAI = _OpenAIShape()
_SHAPES: dict[str, Any] = {
    "openai": _OPENAI,
    "google": _SharedShape("input"),
    "openrouter": _SharedShape(),
    "cloudflare": _SharedShape(wrapped=True),
    "ollama": _SharedShape(),
}


def providers() -> tuple[str, ...]:
    """The providers the core can ask a decision of."""
    return tuple(_SHAPES)


def _where(workspace_path: Path, model_id: str) -> _Where:
    """The provider's address, its credentials and the model's own name (blocking: the keyring). DecisionError when
    the provider isn't set up here."""
    from ...domain.credential_store import CredentialStore
    from ...domain.model_catalog import get_model_catalog
    from ...domain.workspace import workspace_id_for_path

    provider, _, api_model = model_id.partition(":")
    if provider not in _SHAPES:
        raise DecisionError(f"{model_id} can't be asked for a decision: the core has no client for {provider}")
    wid = workspace_id_for_path(workspace_path)
    store = CredentialStore(workspace_path, wid) if wid is not None else None
    if store is None or not store.is_configured(provider):
        raise DecisionError(f"{provider.capitalize()} isn't set up: add it on the AI Models & Profiles page")
    if provider == "ollama":
        cred = store.get("ollama")
        prov = get_model_catalog().get_provider("ollama")
        base = (cred.base_url if cred and cred.base_url else None) or (prov.default_base_url if prov else None)
        if not base:
            raise DecisionError("Ollama has no address: set it on the AI Models & Profiles page")
        return _Where(f"{base.rstrip('/')}/v1/systemone", {}, api_model)
    key = store.get_api_key(provider)
    if not key:
        raise DecisionError(f"{provider.capitalize()} has no key: add it on the AI Models & Profiles page")
    if provider == "openai":
        return _Where("https://api.openai.com/v1/decisions", {"Authorization": f"Bearer {key}"}, api_model)
    if provider == "google":
        return _Where("https://generativelanguage.googleapis.com/v1beta/decisions", {"x-goog-api-key": key},
                      api_model)
    if provider == "openrouter":
        return _Where("https://openrouter.ai/api/v1/decisions", {"Authorization": f"Bearer {key}"}, api_model)
    account = store.get_account_id("cloudflare")
    if not account:
        raise DecisionError("Cloudflare has no account id: add it on the AI Models & Profiles page")
    return _Where(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/cloudflare/{api_model}",
                  {"Authorization": f"Bearer {key}"}, api_model)


def _error_words(response: httpx.Response) -> str:
    """The provider's own words for a failed call, kept short (every provider's error body has a message)."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error)[:200]
    if isinstance(error, str):
        return error[:200]
    errors = data.get("errors") if isinstance(data, dict) else None  # Cloudflare's envelope
    if isinstance(errors, list) and errors:
        return str(errors[0].get("message") if isinstance(errors[0], dict) else errors[0])[:200]
    return response.text[:200]


async def decide(workspace_path: Path, model_id: str, payer: Payer, ask: Ask, *, timeout_s: float) -> Decided:
    """One decision from ``model_id`` (a catalog id, ``provider:model``), checked and counted by the AI gate under
    ``payer``. ``GateLimitReached`` at the profile's limit; :class:`DecisionError` for anything else that kept the
    answer away (no key, the provider's refusal, a time out, an answer that can't be read)."""
    import asyncio

    provider = model_id.partition(":")[0]
    shape = _SHAPES.get(provider)
    if shape is None:
        raise DecisionError(f"{model_id} can't be asked for a decision: the core has no client for {provider}")
    if switchboard.mode("ai") != switchboard.REAL:
        # A test environment whose AI is a stand-in (or off) reaches no provider (the environment's switchboard)
        raise DecisionError(f"AI is {switchboard.mode('ai')} here, so no decision model is asked")
    billing = billing_of(model_id)
    check(workspace_path, payer, billing)
    where = await asyncio.to_thread(_where, workspace_path, model_id)
    body = shape.body(ask, where.api_model)
    started = time.monotonic()

    def failed(words: str, error: type[DecisionError] = DecisionError, **fields: Any) -> DecisionError:
        ms = int((time.monotonic() - started) * 1000)
        record(workspace_path, payer, kind=KIND, model_id=model_id, billing=billing, ms=ms, result="failed")
        log.warning(f"⚠️ Decision: {model_id} gave no answer — {words}", model=model_id, elapsed_ms=ms, **fields)
        return error(f"{model_id} gave no answer: {words}")

    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            response = await client.post(where.url, json=body, headers=dict(where.headers))
    except httpx.TimeoutException as exc:
        raise failed(f"no answer within {timeout_s:g} s", DecisionTimedOut) from exc
    except httpx.HTTPError as exc:  # not reached, or the connection dropped: never sent again (it may have run)
        raise failed(f"the call failed ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        raise failed(f"{response.status_code}, {_error_words(response)}", status=response.status_code)
    try:
        answers, tokens_in = shape.answers(response.json(), ask)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise failed(f"its answer couldn't be read ({type(exc).__name__})") from exc
    ms = int((time.monotonic() - started) * 1000)
    cost = token_cost(model_id, tokens_in, 0) if billing == "api" else 0.0
    record(workspace_path, payer, kind=KIND, model_id=model_id, billing=billing, tokens_in=tokens_in, ms=ms,
           cost=cost)
    log.info(f"🎯 Decision: {model_id} answered {len(answers)} question(s)", model=model_id, tokens_in=tokens_in,
             elapsed_ms=ms, cost=cost)
    return Decided(answers, tokens_in, ms)


__all__ = ["DEVELOPER", "HIRO", "KIND", "PERSON", "Answer", "Ask", "Choice", "Decided", "DecisionError", "DecisionTimedOut",
           "Question", "Score", "decide", "providers"]
