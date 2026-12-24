"""Settings → General → Logs: each AI call's trace sent to the owner's own LangSmith account. The switch is a
preference (``logs.langsmith``); the key is kept with the AI providers' (``CredentialStore``). An answer says whether
there is a key, never the key. The running server follows both at once (runtime/ai_traces.py).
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
from hirocli.runtime.preferences_runtime import preferences_runtime_for
from hirocli.services import langsmith
from hirocli.tools.provider import ProviderAddApiKeyTool, ProviderRemoveTool

log = Logger.get("ADMIN.LANGSMITH")

langsmith_router = APIRouter()


class LangSmithOut(BaseModel):
    on: bool  # the traces are sent: the switch is on and there is a key
    kept: bool  # there is a key


class LangSmithSwitchBody(BaseModel):
    on: bool


class LangSmithKeyBody(BaseModel):
    api_key: str = Field(max_length=400)


def _kept(workspace_id: str | None) -> tuple[Path, bool]:
    entry, _ = resolve_workspace(workspace_id)
    path = Path(entry.path)
    return path, langsmith.kept_key(CredentialStore(path, entry.id)) is not None


def _now(workspace_id: str | None) -> LangSmithOut:
    path, kept = _kept(workspace_id)
    return LangSmithOut(on=kept and preferences_runtime_for(path).current.logs.langsmith, kept=kept)


def _switch(path: Path, on: bool) -> None:
    preferences_runtime_for(path).update("logs.langsmith", on)


@langsmith_router.get("/langsmith")
async def get_langsmith(workspace_id: WorkspaceIdDep) -> LangSmithOut:
    return await run_in_threadpool(_now, workspace_id)


@langsmith_router.post("/langsmith")
async def switch_langsmith(body: LangSmithSwitchBody, workspace_id: WorkspaceIdDep) -> LangSmithOut:
    path, kept = await run_in_threadpool(_kept, workspace_id)
    if body.on and not kept:
        raise HTTPException(400, "Paste your LangSmith key first.")
    await run_in_threadpool(_switch, path, body.on)
    log.info(f"⚙️ The AI traces to LangSmith were turned {'on' if body.on else 'off'}")
    return await run_in_threadpool(_now, workspace_id)


@langsmith_router.post("/langsmith/key")
async def set_langsmith_key(body: LangSmithKeyBody, workspace_id: WorkspaceIdDep) -> LangSmithOut:
    """Save the key once LangSmith has accepted it."""
    key = body.api_key.strip()
    if not key:
        raise HTTPException(400, "Paste your LangSmith key first.")
    if (fix := await run_in_threadpool(langsmith.check_key, key)) is not None:
        raise HTTPException(400, fix)
    try:
        await run_in_threadpool(ProviderAddApiKeyTool().execute, provider_id=langsmith.PROVIDER_ID, api_key=key,
                                workspace=workspace_id)
    except KeyNotKept as exc:  # logged where it failed; its words are for people
        raise HTTPException(503, str(exc)) from exc
    log.info("🔑 The LangSmith key was saved")
    return await run_in_threadpool(_now, workspace_id)


@langsmith_router.delete("/langsmith/key")
async def remove_langsmith_key(workspace_id: WorkspaceIdDep) -> LangSmithOut:
    """The switch goes off first, so nothing is sent whatever happens to the key."""
    path, _ = await run_in_threadpool(_kept, workspace_id)
    await run_in_threadpool(_switch, path, False)
    try:
        await run_in_threadpool(ProviderRemoveTool().execute, provider_id=langsmith.PROVIDER_ID, workspace=workspace_id)
    except KeyNotKept as exc:
        raise HTTPException(503, str(exc)) from exc
    now = await run_in_threadpool(_now, workspace_id)
    if now.kept:  # started by hand, from a terminal whose environment holds a key: not Hiro's to remove
        raise HTTPException(409, "Sending is off, but the key is in this computer's own environment variables "
                                 "(LANGSMITH_API_KEY or LANGCHAIN_API_KEY): remove it there, then restart Hiro.")
    log.info("🔑 The LangSmith key was removed")
    return now
