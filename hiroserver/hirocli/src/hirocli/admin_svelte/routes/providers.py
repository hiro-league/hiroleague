"""Active provider configuration routes (workspace-scoped)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin.features.providers.service import ProvidersPageService
from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import _api_data, _api_list
from hirocli.admin_svelte.schemas import (
    ProviderAddApiKeyRequest,
    ProviderCheckRequest,
    ProviderEnvKeysRequest,
    ProviderSetEndpointRequest,
)
from hirocli.domain.local_models import (
    list_local_model_rows,
    list_local_providers,
)
from hirocli.domain.workspace import resolve_workspace

providers_router = APIRouter()


class KeyKept(BaseModel):
    """What became of a key: kept or not, and what its provider said (``key_check.KeyState``) with its words."""

    provider_id: str
    stored: bool
    key: str
    words: str


class KeyChecked(BaseModel):
    provider_id: str
    key: str
    words: str


class EnvKey(BaseModel):
    provider_id: str
    display_name: str
    env: str


def _local_active_provider(workspace_id: str | None) -> dict[str, Any]:
    """The local in-process provider as an always-available (no-key) active-provider row."""
    prov = list_local_providers()[0]
    entry, _ = resolve_workspace(workspace_id)
    rows = list_local_model_rows(Path(entry.path))
    kinds = {r.model_kind for r in rows}
    return {
        "provider_id": prov.id,
        "display_name": prov.display_name,
        "hosting": prov.hosting,
        "auth_method": "local",  # no credential — always available
        "available_model_count": len(rows),
        "has_chat": False,
        "has_tts": False,
        "has_stt": False,
        "has_embedding": "embedding" in kinds,
        "has_rerank": "rerank" in kinds,
        "has_decision": False,
        "has_image_gen": False,
        "key_status": "",
        "key_checked_at": None,
        "key_ending": "",
    }


@providers_router.get("/providers")
async def list_active_providers(workspace_id: WorkspaceIdDep) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().list_configured,
        workspace_id,
    )
    if not result.ok:
        return _api_data(result)
    data = list(result.data or [])
    data.append(await run_in_threadpool(_local_active_provider, workspace_id))
    return data


@providers_router.get("/providers/addable")
async def list_addable_providers(workspace_id: WorkspaceIdDep) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().list_addable_providers,
        workspace_id,
    )
    return _api_list(result)


@providers_router.post("/providers", response_model=KeyKept)
async def add_provider_api_key(
    body: ProviderAddApiKeyRequest,
    workspace_id: WorkspaceIdDep,
) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().add_api_key,
        workspace_id,
        body.provider_id,
        body.api_key,
        body.account_id,
        check=body.check,
    )
    return _api_data(result)


@providers_router.post("/providers/{provider_id}/check-key", response_model=KeyChecked)
async def check_provider_key(provider_id: str, workspace_id: WorkspaceIdDep) -> Any:
    return _api_data(await run_in_threadpool(ProvidersPageService().check_key, workspace_id, provider_id))


@providers_router.post("/providers/local")
async def set_provider_local_endpoint(
    body: ProviderSetEndpointRequest,
    workspace_id: WorkspaceIdDep,
) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().set_local_endpoint,
        workspace_id,
        body.provider_id,
        body.base_url,
    )
    return _api_data(result)


@providers_router.post("/providers/check")
async def check_provider_endpoint(
    body: ProviderCheckRequest,
    workspace_id: WorkspaceIdDep,
) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().check_endpoint,
        workspace_id,
        body.provider_id,
        body.base_url,
    )
    return _api_data(result)


@providers_router.get("/providers/env-keys", response_model=list[EnvKey])
async def list_env_keys(workspace_id: WorkspaceIdDep) -> Any:
    return _api_list(await run_in_threadpool(ProvidersPageService().env_keys, workspace_id))


@providers_router.post("/providers/env-keys", response_model=list[KeyKept])
async def add_env_keys(body: ProviderEnvKeysRequest, workspace_id: WorkspaceIdDep) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().add_env_keys, workspace_id, body.provider_ids, check=body.check
    )
    return _api_list(result)


@providers_router.delete("/providers/{provider_id}")
async def remove_provider(
    provider_id: str,
    workspace_id: WorkspaceIdDep,
) -> Any:
    result = await run_in_threadpool(
        ProvidersPageService().remove_provider,
        workspace_id,
        provider_id,
    )
    return _api_data(result)
