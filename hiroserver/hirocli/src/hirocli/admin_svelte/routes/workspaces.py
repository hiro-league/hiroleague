"""Workspace admin routes (largest handler count on the Svelte admin API)."""

from __future__ import annotations

from functools import partial
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin.features.workspaces.service import WorkspaceService
from hirocli.admin_svelte.deps import owner_for_another
from hirocli.admin_svelte.routes.jobs import RunningOut
from hirocli.admin_svelte.result_payload import _api_data
from hirocli.admin_svelte.workspace_ctx import _hosting_workspace_id
from hirocli.admin_svelte.schemas import (
    OpenFolderRequest,
    WorkspaceCreateRequest,
    WorkspaceRemoveRequest,
    WorkspaceRestartRequest,
    WorkspaceSetupRequest,
    WorkspaceUpdateRequest,
)

workspaces_router = APIRouter()


@workspaces_router.get("/workspaces")
async def list_workspaces() -> Any:
    """Return workspace rows for the admin UI."""
    hosting_workspace_id = _hosting_workspace_id()
    result = await run_in_threadpool(WorkspaceService().list_rows, hosting_workspace_id)
    if not result.ok:
        return _api_data(result)
    # Step 1d: the hosting workspace rode beside the old wrapper's data; it is part of the answer now.
    return {"workspaces": list(result.data or []), "hosting_workspace_id": hosting_workspace_id}


@workspaces_router.post("/workspaces")
async def create_workspace(body: WorkspaceCreateRequest) -> Any:
    result = await run_in_threadpool(WorkspaceService().create, body.name, body.path)
    return _api_data(result)


@workspaces_router.patch("/workspaces/{workspace_id}")
async def update_workspace(request: Request, workspace_id: str, body: WorkspaceUpdateRequest) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(
        partial(
            WorkspaceService().update,
            workspace_id,
            name=body.name,
            gateway_url=body.gateway_url,
            set_default=body.set_default,
            previous_display_name=body.previous_display_name,
        )
    )
    return _api_data(result)


@workspaces_router.delete("/workspaces/{workspace_id}")
async def remove_workspace(request: Request, workspace_id: str, body: WorkspaceRemoveRequest) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(
        WorkspaceService().remove,
        workspace_id,
        body.purge,
        _hosting_workspace_id(),
    )
    return _api_data(result)


@workspaces_router.post("/workspaces/{workspace_id}/start")
async def start_workspace(request: Request, workspace_id: str) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(WorkspaceService().start, workspace_id)
    if not result.ok or result.data is None:
        return _api_data(result)
    name, already_running, pid = result.data
    return {"name": name, "already_running": already_running, "pid": pid}


@workspaces_router.post("/workspaces/{workspace_id}/stop")
async def stop_workspace(request: Request, workspace_id: str) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(
        WorkspaceService().stop,
        workspace_id,
        _hosting_workspace_id(),
    )
    return _api_data(result)


class RunningNowOut(BaseModel):
    running_now: list[RunningOut]


@workspaces_router.get("/workspaces/{workspace_id}/running", response_model=RunningNowOut)
async def workspace_running_now(request: Request, workspace_id: str) -> RunningNowOut:
    """The live work a restart would wait for (Ground B, phase 12): this core's own, or another workspace's core's."""
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    own = workspace_id == _hosting_workspace_id()
    running_work = getattr(request.app.state.ctx, "running_work", None) if own else None
    entries = await run_in_threadpool(WorkspaceService().running_now, workspace_id, running_work)
    return RunningNowOut.model_validate({"running_now": entries})


@workspaces_router.post("/workspaces/{workspace_id}/restart")
async def restart_workspace(request: Request, workspace_id: str, body: WorkspaceRestartRequest) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(
        partial(WorkspaceService().restart, workspace_id, admin=body.admin, mode=body.mode)
    )
    return _api_data(result)


@workspaces_router.post("/workspaces/{workspace_id}/setup")
async def setup_workspace(request: Request, workspace_id: str, body: WorkspaceSetupRequest) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(
        partial(
            WorkspaceService().setup,
            workspace_id,
            gateway_url=body.gateway_url,
            http_port=body.http_port,
            start_server=body.start_server,
        )
    )
    if not result.ok or result.data is None:
        return _api_data(result)
    setup_result = result.data
    return {
            "workspace": getattr(setup_result, "workspace", ""),
            "desktop_pub": getattr(setup_result, "desktop_pub", ""),
        }


@workspaces_router.get("/workspaces/{workspace_id}/public-key")
async def get_workspace_public_key(request: Request, workspace_id: str) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(WorkspaceService().get_public_key, workspace_id)
    return _api_data(result)


@workspaces_router.post("/workspaces/{workspace_id}/regenerate-key")
async def regenerate_workspace_key(request: Request, workspace_id: str) -> Any:
    owner_for_another(request, workspace_id)  # another workspace's core is the owner's (Ground B, phase 12)
    result = await run_in_threadpool(WorkspaceService().regenerate_key, workspace_id)
    return _api_data(result)


@workspaces_router.post("/workspaces/open-folder")
async def open_workspace_folder(body: OpenFolderRequest) -> Any:
    result = await run_in_threadpool(WorkspaceService().open_folder, body.path)
    return _api_data(result)


@workspaces_router.post("/open-path")
async def open_path(body: OpenFolderRequest) -> Any:
    result = await run_in_threadpool(WorkspaceService().open_folder, body.path)
    return _api_data(result)
