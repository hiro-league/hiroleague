"""AI asks for extensions — the ``ai.ask``, ``ai.chat``, ``ai.profiles``, ``ai.usage`` and ``ai.plans`` requests (Phase 7a).

An extension (HomeHiro first) asks the core's AI instead of keeping its own keys, models and
limits: ``ai.ask`` names one of the extension's declared uses (``ExtensionInfo.uses``), and the
core asks the profile the admin picked for ``"<extension>:<use>"`` (or the profile the ask names:
a copy's own pick), walking its fallbacks (services/ai_ask). ``ai.profiles`` lists the profiles
and this extension's use → profile map for its pickers. ``ai.chat`` is ``ai.ask`` for a conversation
whose model may call the extension's tools (EvalHiro runs Hiro's recall agent through it): the same profile
walk, limits and AI usage. ``ai.usage`` reads that usage back, every asker's questions per hour (CodeHiro's Claude
usage page: the apps' asks on the plan). ``ai.plans`` says whether each plan tool's sign-in works and when it ends
(NetHiro's System health alerts on it). Extensions only: the app can't spend the home's AI budget by being connected.

Errors answer the contract's codes (``no_profile``, ``budget``, ``busy``, ``failed``, ``invalid``)
as the response's error code, through ``RequestRefused``.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from datetime import UTC, datetime, timedelta

from hiro_channel_sdk.constants import (
    AI_ERROR_BUSY,
    AI_ERROR_FAILED,
    AI_ERROR_INVALID,
    METHOD_AI_ASK,
    METHOD_AI_CHAT,
    METHOD_AI_PLANS,
    METHOD_AI_PROFILES,
    METHOD_AI_USAGE,
)
from hiro_commons.log import Logger

from ..domain.credential_store import CredentialStore
from ..domain.extensions import get_paired_extension
from ..domain.hiro_home import app_folder
from ..domain.installs import get_install
from ..domain.people import get_person
from ..domain.workspace import workspace_id_for_path
from ..services import fakes
from ..services.ai_ask import AskError, extension_use_map, get_ask_runner, profile_rows
from ..services.ai_ask.folders import check_folder
from ..services.ai_ask.params import ask_request_from_params, chat_request_from_params
from ..services.ai_ask.runner import AskAnswer, AskRequest
from ..services.ai_ask.gate import count_async
from ..services.ai_usage import BILLINGS, UsageCall, read_rows
from ..services.plans import ops as plan_ops
from .request_handler import EXTENSIONS_ONLY, RequestContext, RequestRefused, gate, long_work
from .running_work import AI_ASK

log = Logger.get("AI.ASK")

FAKE = "fake"  # the switchboard's mode a stand-in answers


async def _caller_name(ctx: RequestContext) -> str:
    """The calling extension's name (the first half of its use keys)."""
    extension_id = ctx.msg.routing.sender_id
    manager = ctx.server_ctx.extension_manager
    if manager is not None:
        live = manager.snapshot().get(extension_id)
        if live and live.get("name"):
            return str(live["name"])
    paired = await asyncio.to_thread(get_paired_extension, ctx.workspace_path, extension_id)
    if paired is None or not paired.name:
        raise RequestRefused(AI_ERROR_INVALID, "This extension isn't paired with the core.")
    return paired.name


async def refuse_undeclared(ctx: RequestContext, name: str, kind: str, use: str) -> None:
    """Permissions phase 8: an AI, voice or search ask that names a use names one the app declares (``kind``: uses,
    voice_uses, embed_uses, rerank_uses); else it is refused in words. Its profile is the owner's pick for it."""
    if not use:
        return
    paired = await asyncio.to_thread(get_paired_extension, ctx.workspace_path, ctx.msg.routing.sender_id)
    if paired is None:  # the request's check already refuses an app the core doesn't know (app_asks.py)
        return
    declared = {str(u.get("id")) for u in (paired.info.get(kind) or []) if isinstance(u, dict)}
    if use not in declared:
        raise RequestRefused(AI_ERROR_INVALID, f"{use!r} isn't one of the uses {name} declares.")


def own_folder(workspace_path: Path, name: str) -> list[str]:
    """An app the core installed may name its own data folder (Onboarding, phase 5): the core made that folder for it,
    so allowing it grants nothing beyond the app (CodeHiro's reviews read their checkouts there). An app the core
    didn't install has none: the admin allows its folders (ai.folders)."""
    install = get_install(workspace_path, name)
    return [str(app_folder(name, Path(install.home)).data)] if install is not None and install.home else []


async def _checked_folder(folder: str, name: str, use: str, ctx: RequestContext) -> Path:
    """The folder an ask names, if this extension's use declares it and it lies in a folder allowed to it: one the
    admin allowed (ai.folders) or its own data folder when the core installed it (ai_ask/folders.py)."""
    paired = await asyncio.to_thread(get_paired_extension, ctx.workspace_path, ctx.msg.routing.sender_id)
    declared = {u["id"]: u for u in (paired.declared_uses() if paired else [])}
    allowed = [*ctx.server_ctx.preferences.current.ai.folders.get(name, []),
               *await asyncio.to_thread(own_folder, ctx.workspace_path, name)]
    return await asyncio.to_thread(
        check_folder, folder, allowed, extension=name, use=use, use_reads_folders=bool(declared.get(use, {}).get("folder"))
    )


async def _fake_answer(request: AskRequest, ctx: RequestContext) -> dict[str, Any]:
    """A test environment's stand-in for the AI (services/fakes.py): a canned text, or the smallest JSON of the shape
    asked for; a conversation gets it as the model's reply, with no tool calls. Counted in AI usage at no cost, under
    the provider "fake"."""
    words = json.dumps(fakes.from_schema(request.schema)) if request.schema else fakes.text()
    await count_async(ctx.workspace_path, UsageCall(
        kind="question", source=request.source, use=request.use_id, profile_id=fakes.PROVIDER,
        profile_name=fakes.PROFILE_NAME, provider=fakes.PROVIDER, model=fakes.MODEL, billing="local",
        person_id=request.person_id, label=request.label))
    log.info(f"✅ AI answered by the stand-in — {request.who} · {request.use}", schema=bool(request.schema))
    return AskAnswer(
        text=words, profile_id=fakes.PROVIDER, profile_name=fakes.PROFILE_NAME, provider=fakes.PROVIDER,
        model=fakes.MODEL, plan=False, ms=0, tokens=0, tokens_in=0, tokens_out=0, cost=0.0, estimate=None,
        notes=["AI is fake in this environment: the switchboard's stand-in answered."], tries=[],
        message={"content": words, "tool_calls": []} if request.messages is not None else None,
    ).to_dict()


async def handle_ai_ask(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    mode = gate("ai", AI_ERROR_FAILED, fakes=True)  # a test environment's switchboard: asked for every app, here
    name = await _caller_name(ctx)
    use = params.get("use")
    if not isinstance(use, str) or not use.strip():
        raise RequestRefused(AI_ERROR_INVALID, "use is required (one of the extension's declared uses).")
    await refuse_undeclared(ctx, name, "uses", use.strip())
    use_key = f"{name}:{use.strip()}"
    async with long_work(ctx, name, AI_ASK, f"AI ask for {use.strip()}", busy=AI_ERROR_BUSY, name=_about(params),
                         limit_s=_limit(params)):
        try:
            request = ask_request_from_params(params, use_key=use_key, who=name)
            if mode == FAKE:  # the stand-in answers: no profile, no provider, nothing paid
                return await _fake_answer(request, ctx)
            if request.folder:
                request = replace(request, folder=str(await _checked_folder(request.folder, name, use.strip(), ctx)))
            # Phase 7b: a person the core doesn't know would file the ask's usage under nobody.
            if request.person_id and await asyncio.to_thread(get_person, ctx.workspace_path, request.person_id) is None:
                raise AskError(AI_ERROR_INVALID, f"There's no person {request.person_id!r} in the family list.")
            answer = await get_ask_runner(ctx.workspace_path).ask(request, prefs=ctx.server_ctx.preferences.current)
        except AskError as exc:
            raise RequestRefused(exc.code, exc.message) from exc
        return answer.to_dict()


def _about(params: dict[str, Any]) -> str | None:
    """What the ask is about, as the stop shows it ("commit 3f2a1c"): the app's ``about``, else its usage label."""
    for key in ("about", "label"):
        value = params.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:120]
    return None


def _limit(params: dict[str, Any]) -> float | None:
    value = params.get("timeout")
    return float(value) if isinstance(value, int | float) and value > 0 else None


async def handle_ai_chat(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    mode = gate("ai", AI_ERROR_FAILED, fakes=True)
    name = await _caller_name(ctx)
    use = params.get("use")
    if not isinstance(use, str) or not use.strip():
        raise RequestRefused(AI_ERROR_INVALID, "use is required (one of the extension's declared uses).")
    await refuse_undeclared(ctx, name, "uses", use.strip())
    async with long_work(ctx, name, AI_ASK, f"AI chat for {use.strip()}", busy=AI_ERROR_BUSY, name=_about(params),
                         limit_s=_limit(params)):
        try:
            request = chat_request_from_params(params, use_key=f"{name}:{use.strip()}", who=name)
            if mode == FAKE:
                return await _fake_answer(request, ctx)
            answer = await get_ask_runner(ctx.workspace_path).ask(request, prefs=ctx.server_ctx.preferences.current)
        except AskError as exc:
            raise RequestRefused(exc.code, exc.message) from exc
        return answer.to_dict()


async def handle_ai_profiles(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    del params
    name = await _caller_name(ctx)
    prefs = ctx.server_ctx.preferences.current
    rows = await asyncio.to_thread(_profile_rows, ctx)
    return {"profiles": rows, "uses": extension_use_map(prefs, name)}


def _profile_rows(ctx: RequestContext) -> list[dict[str, Any]]:
    wid = workspace_id_for_path(ctx.workspace_path)
    store = CredentialStore(ctx.workspace_path, wid) if wid is not None else None
    return profile_rows(ctx.workspace_path, ctx.server_ctx.preferences.current, store)


# The longest span one ai.usage reads: a quarter (the usage page reads a few weeks at a time)
USAGE_MAX_DAYS = 93
# What an ai.usage row adds up over (the person and the label stay in the core: they say who and what for)
_USAGE_KEY = ("hour", "source", "use_id", "provider", "model", "billing", "result")
_USAGE_SUMS = ("requests", "tokens_in", "tokens_out", "cost", "estimate", "unpriced")


def _usage_time(params: dict[str, Any], name: str) -> datetime:
    raw = params.get(name)
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError as exc:
        raise RequestRefused(AI_ERROR_INVALID, f"{name} must be an ISO time, not {raw!r}.") from exc
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


def usage_rows(rows: list[dict[str, Any]], billing: str | None) -> list[dict[str, Any]]:
    """The stored hours' questions, added up by hour, asker, use, model and result (one billing when named)."""
    out: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        if r.get("kind") != "question" or (billing and r.get("billing") != billing):
            continue
        key = tuple(r.get(k) or "" for k in _USAGE_KEY)
        row = out.setdefault(key, {**dict(zip(_USAGE_KEY, key, strict=True)), **dict.fromkeys(_USAGE_SUMS, 0)})
        for k in _USAGE_SUMS:
            row[k] += r.get(k) or 0
    return [{("use" if k == "use_id" else k): v for k, v in row.items()} for row in out.values()]


async def handle_ai_usage(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    start, end = _usage_time(params, "start"), _usage_time(params, "end")
    if not start < end <= start + timedelta(days=USAGE_MAX_DAYS):
        raise RequestRefused(AI_ERROR_INVALID, f"start must come before end, at most {USAGE_MAX_DAYS} days apart.")
    billing = params.get("billing")
    if billing is not None and billing not in BILLINGS:
        raise RequestRefused(AI_ERROR_INVALID, f"billing must be one of {', '.join(BILLINGS)}.")
    rows = await asyncio.to_thread(read_rows, ctx.workspace_path, start, end)
    return {"rows": usage_rows(rows, billing)}


async def handle_ai_plans(_params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    # Reading a tool's status may run it (at most every few minutes, plans/status.py): off the loop.
    return {"tools": await asyncio.to_thread(plan_ops.health, ctx.workspace_path)}


AI_REQUEST_HANDLERS: tuple[tuple[str, Any, frozenset[str]], ...] = (
    (METHOD_AI_ASK, handle_ai_ask, EXTENSIONS_ONLY),
    (METHOD_AI_CHAT, handle_ai_chat, EXTENSIONS_ONLY),
    (METHOD_AI_PROFILES, handle_ai_profiles, EXTENSIONS_ONLY),
    (METHOD_AI_USAGE, handle_ai_usage, EXTENSIONS_ONLY),
    (METHOD_AI_PLANS, handle_ai_plans, EXTENSIONS_ONLY),
)
