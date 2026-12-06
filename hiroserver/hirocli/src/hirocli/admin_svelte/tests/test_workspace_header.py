"""Only an owner names another workspace (Ground B): a person's roles are the hosting workspace's, so they held over
any workspace a request named in X-Hiro-Workspace."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from hirocli.admin_svelte import deps
from hirocli.admin_svelte.deps import HIRO_WORKSPACE_HEADER, SelectedWorkspaceIdDep


def _client(role_ids: list[str], monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(deps, "_hosting_workspace_id", lambda: "ws-home")
    monkeypatch.setattr("hirocli.admin_svelte.workspace_ctx._hosting_workspace_id", lambda: "ws-home")
    app = FastAPI()

    @app.middleware("http")
    async def signed_in(request: Request, call_next):  # what RequireSignIn keeps on the request
        request.state.admin_person = SimpleNamespace(name="Mum", person_id="p-mum", role_ids=role_ids)
        return await call_next(request)

    @app.get("/which")
    async def which(workspace_id: SelectedWorkspaceIdDep) -> str | None:
        return workspace_id

    return TestClient(app)


def test_a_non_owner_works_on_the_admins_own_workspace_only(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(["adult"], monkeypatch)
    assert client.get("/which").json() == "ws-home"
    assert client.get("/which", headers={HIRO_WORKSPACE_HEADER: "ws-home"}).json() == "ws-home"
    refused = client.get("/which", headers={HIRO_WORKSPACE_HEADER: "ws-other"})
    assert refused.status_code == 403 and "owner" in refused.json()["detail"]


def test_an_owner_names_any_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(["owner"], monkeypatch)
    assert client.get("/which", headers={HIRO_WORKSPACE_HEADER: "ws-other"}).json() == "ws-other"
