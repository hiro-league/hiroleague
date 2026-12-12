"""Every admin route acts on its own core's workspace (Ground B, phase 12): a request names none, and the header the
admin's picker sent is ignored. Starting, stopping or changing another workspace's core is the owner's."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from hirocli.admin_svelte import deps
from hirocli.admin_svelte.deps import WorkspaceIdDep, owner_for_another


def _client(role_ids: list[str], monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(deps, "_hosting_workspace_id", lambda: "ws-home")
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request: Request, call_next):  # what RequireSignIn keeps on the request
        request.state.admin_person = SimpleNamespace(name="Mum", person_id="p-mum", role_ids=role_ids)
        return await call_next(request)

    @app.get("/which")
    async def which(workspace_id: WorkspaceIdDep) -> str | None:
        return workspace_id

    @app.post("/workspaces/{workspace_id}/stop")
    async def stop(request: Request, workspace_id: str) -> str:
        owner_for_another(request, workspace_id)
        return "stopped"

    return TestClient(app)


@pytest.mark.parametrize("roles", [["adult"], ["owner"]])
def test_a_route_acts_on_its_own_workspace_whatever_a_request_names(roles, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(roles, monkeypatch)
    assert client.get("/which").json() == "ws-home"
    assert client.get("/which", headers={"X-Hiro-Workspace": "ws-other"}).json() == "ws-home"


def test_another_workspaces_core_is_the_owners(monkeypatch: pytest.MonkeyPatch) -> None:
    adult = _client(["adult"], monkeypatch)
    assert adult.post("/workspaces/ws-home/stop").json() == "stopped"
    refused = adult.post("/workspaces/ws-other/stop")
    assert refused.status_code == 403 and "owner" in refused.json()["detail"]
    assert _client(["owner"], monkeypatch).post("/workspaces/ws-other/stop").json() == "stopped"
