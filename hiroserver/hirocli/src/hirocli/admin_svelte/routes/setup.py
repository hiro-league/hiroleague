"""The welcome wizard's and the dashboard's setup routes (Onboarding, phase 4), the owner's: every setup item (the
Getting started list), the AI providers (the keys the install found, then the picks kept once each passes its check) and
the model for each thing Hiro does. Each route calls its tool (tools/setup_items.py), the same as ``hiro setup``.

The setup link's own routes, which work before anyone can sign in, are with the sign-in's (routes/auth.py).
"""

from __future__ import annotations

from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.result_payload import api_failure
from hirocli.services.setup.core_items import SetupError
from hirocli.services.setup.models import ModelsError
from hirocli.domain.release_notes import Release
from hirocli.tools.setup_items import (SetupFillTool, SetupListTool, SetupModelsSaveTool, SetupModelsTool,
                                       SetupProvidersTool, SetupFoundTool, SetupWhatsNewSeenTool, SetupWhatsNewTool)

setup_router = APIRouter()


class SetupChoiceOut(BaseModel):
    value: str
    label: str
    when: str
    recommended: bool


class SetupFieldOut(BaseModel):
    key: str
    label: str
    kind: str
    required: bool
    value: str | None
    options: list[SetupChoiceOut]
    depends_on: str
    confirm: bool
    placeholder: str
    hint: str
    use: str  # an app's AI pick: the use it picks the profile of (the core lists and keeps it)


class PageLinkOut(BaseModel):
    app: str | None
    path: str


class SetupNextOut(BaseModel):
    words: str
    link: PageLinkOut


class SetupItemOut(BaseModel):
    id: str
    title: str
    level: str
    group: str
    done: bool
    fields: list[SetupFieldOut]
    link: PageLinkOut
    next: SetupNextOut | None


class SetupSourceOut(BaseModel):
    name: str
    title: str
    items: list[SetupItemOut]
    error: str


class SetupListOut(BaseModel):
    sources: list[SetupSourceOut]
    needed_left: int
    note: str


class ChangeOut(BaseModel):
    kind: str  # Added, Changed, Fixed...
    items: list[str]


class ReleaseOut(BaseModel):
    """One release's notes, as its changelog says them (an upgrade's What's new, Onboarding phase 6)."""

    version: str
    when: str  # as the changelog says it, for people
    changes: list[ChangeOut]


def releases_out(releases: list[Release]) -> list[ReleaseOut]:
    return [ReleaseOut(version=r.version, when=r.when,
                       changes=[ChangeOut(kind=c.kind, items=list(c.items)) for c in r.changes]) for r in releases]


class WhatsNewOut(BaseModel):
    version: str
    notes: list[ReleaseOut]


class SeenIn(BaseModel):
    version: str


@setup_router.get("/setup/whats-new", response_model=WhatsNewOut)
async def whats_new(request: Request) -> Any:
    """What's new in the core since the owner last saw it (the dashboard shows it once, or the wizard before a new
    needed item)."""
    out = await run_in_threadpool(partial(SetupWhatsNewTool().execute, workspace=request.app.state.ctx.workspace_name))
    return {"version": out.version, "notes": out.notes}


@setup_router.post("/setup/whats-new/seen", response_model=SeenIn)
async def whats_new_seen(body: SeenIn, request: Request) -> Any:
    return await run_in_threadpool(partial(SetupWhatsNewSeenTool().execute, version=body.version,
                                           workspace=request.app.state.ctx.workspace_name))


@setup_router.get("/setup", response_model=SetupListOut)
async def list_setup(request: Request) -> Any:
    """Every setup item of the core and its connected apps (the dashboard's Getting started list)."""
    tool = SetupListTool()
    tool.attach_runtime(request.app.state.ctx)
    return asdict(await tool.execute_async(workspace=request.app.state.ctx.workspace_name))


class FillIn(BaseModel):
    item: str
    values: dict[str, str]
    app: str = ""  # the app the item is in (its name); "" = the core's


class FillOut(BaseModel):
    saved: bool
    done: bool
    field: str
    fix: str
    said: str


@setup_router.post("/setup/fill", response_model=FillOut)
async def fill_item(body: FillIn, request: Request) -> Any:
    """Fill one item of the core or a connected app (an app's setup sheet, Onboarding phase 5): checked, and saved
    only when every check passes; else the field at fault and what to fix. Never answers a value back."""
    tool = SetupFillTool()
    tool.attach_runtime(request.app.state.ctx)
    try:
        out = await tool.execute_async(item=body.item, values=body.values, app=body.app or None,
                                       workspace=request.app.state.ctx.workspace_name)
    except SetupError as exc:
        return api_failure(str(exc), 400)
    return {"saved": out.saved, "done": out.done, "field": out.field, "fix": out.fix, "said": out.said}


class FoundOut(BaseModel):
    provider_id: str
    name: str
    env: str


class FoundListOut(BaseModel):
    found: list[FoundOut]
    kept: list[str]


@setup_router.get("/setup/found", response_model=FoundListOut)
async def found_providers(request: Request) -> Any:
    """The providers whose key the install found and the core holds for the wizard to pick (never the key)."""
    result = await run_in_threadpool(SetupFoundTool().execute, workspace=request.app.state.ctx.workspace_name)
    return asdict(result)


class AddedIn(BaseModel):
    provider_id: str
    api_key: str = ""
    account_id: str = ""
    base_url: str = ""


class ProvidersIn(BaseModel):
    found: list[str] = Field(default_factory=list)
    added: list[AddedIn] = Field(default_factory=list)


class ProvidersOut(BaseModel):
    saved: bool
    refused: dict[str, str]
    kept: list[str]


@setup_router.post("/setup/providers", response_model=ProvidersOut)
async def save_providers(body: ProvidersIn, request: Request) -> Any:
    """Keep the providers picked once each passed its check; else what is wrong with each, and nothing kept."""
    result = await run_in_threadpool(
        partial(SetupProvidersTool().execute, found=body.found, added=[a.model_dump() for a in body.added],
                workspace=request.app.state.ctx.workspace_name)
    )
    return asdict(result)


class VoiceOut(BaseModel):
    value: str
    label: str


class ModelsOut(BaseModel):
    chat: str | None
    memory: str | None
    listen: str | None
    memory_locked: bool
    voice: str | None
    voices: list[VoiceOut]


@setup_router.get("/setup/models", response_model=ModelsOut)
async def suggested_models(request: Request) -> Any:
    result = await run_in_threadpool(SetupModelsTool().execute, workspace=request.app.state.ctx.workspace_name)
    return asdict(result)


class ModelsIn(BaseModel):
    chat: str
    memory: str | None = None
    listen: str | None = None
    voice: str | None = None


class ModelsSavedOut(BaseModel):
    said: str


@setup_router.post("/setup/models", response_model=ModelsSavedOut)
async def save_models(body: ModelsIn, request: Request) -> Any:
    try:
        result = await run_in_threadpool(
            partial(SetupModelsSaveTool().execute, chat=body.chat, memory=body.memory, listen=body.listen,
                    voice=body.voice,
                    workspace=request.app.state.ctx.workspace_name)
        )
    except ModelsError as exc:  # its words are for people
        return api_failure(str(exc), 400)
    return asdict(result)
