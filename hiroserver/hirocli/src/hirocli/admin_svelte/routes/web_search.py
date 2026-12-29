"""The owner's own web search: its key (Settings → Skills and tools), optional (Hiro Harness, "The web").

Without one, Hiro searches with the free services. The key is kept with the AI providers' (``CredentialStore``); an
answer says whether there is one, never the key.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from hiro_commons.log import Logger
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.service_keys import KeyNotKept
from hirocli.domain.workspace import resolve_workspace
from hirocli.services.web.tavily import PROVIDER_ID
from hirocli.tools.provider import ProviderAddApiKeyTool, ProviderRemoveTool

log = Logger.get("ADMIN.WEB")

web_search_router = APIRouter()


class WebSearchKeyOut(BaseModel):
    kept: bool  # the owner gave a key


class WebSearchKeyBody(BaseModel):
    api_key: str = Field(min_length=1, max_length=400)


def _now(workspace_id: str | None) -> WebSearchKeyOut:
    entry, _ = resolve_workspace(workspace_id)
    return WebSearchKeyOut(kept=CredentialStore(Path(entry.path), entry.id).is_configured(PROVIDER_ID))


@web_search_router.get("/web-search")
async def get_web_search_key(workspace_id: WorkspaceIdDep) -> WebSearchKeyOut:
    return await run_in_threadpool(_now, workspace_id)


@web_search_router.post("/web-search")
async def set_web_search_key(body: WebSearchKeyBody, workspace_id: WorkspaceIdDep) -> WebSearchKeyOut:
    key = body.api_key.strip()
    if not key:
        raise HTTPException(400, "Type the key first.")
    try:
        await run_in_threadpool(ProviderAddApiKeyTool().execute, provider_id=PROVIDER_ID, api_key=key,
                                workspace=workspace_id)
    except KeyNotKept as exc:  # logged where it failed; its words are for people
        raise HTTPException(503, str(exc)) from exc
    log.info("🔑 The web search's key was saved")
    return await run_in_threadpool(_now, workspace_id)


@web_search_router.delete("/web-search")
async def remove_web_search_key(workspace_id: WorkspaceIdDep) -> WebSearchKeyOut:
    try:
        await run_in_threadpool(ProviderRemoveTool().execute, provider_id=PROVIDER_ID, workspace=workspace_id)
    except KeyNotKept as exc:
        raise HTTPException(503, str(exc)) from exc
    log.info("🔑 The web search's key was removed")
    return await run_in_threadpool(_now, workspace_id)
