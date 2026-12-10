"""The Restart dialog's routes (Ground B, phase 12): what the workspace's core runs now, which a restart waits for, and
the restart itself, told to wait for it or to cut it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from hirocli.admin.features.workspaces.service import WorkspaceService
from hirocli.admin.shared.result import Result
from hirocli.admin_svelte import deps
from hirocli.admin_svelte.routes import workspaces as route
from hirocli.runtime.running_work import AI_ASK, RunningWork


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(deps, "_hosting_workspace_id", lambda: "ws-home")
    monkeypatch.setattr(route, "_hosting_workspace_id", lambda: "ws-home")
    app = FastAPI()
    app.state.ctx = SimpleNamespace(running_work=RunningWork())

    @app.middleware("http")
    async def signed_in(request: Request, call_next):  # what RequireSignIn keeps on the request
        request.state.admin_person = SimpleNamespace(name="Mum", person_id="p-mum", role_ids=["owner"])
        return await call_next(request)

    app.include_router(route.workspaces_router, prefix="/api")
    return TestClient(app)


def test_the_own_core_says_what_it_runs_now(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.admin.features.workspaces.service.resolve_workspace",
                        lambda *_a, **_k: (SimpleNamespace(path="."), None))
    work: RunningWork = client.app.state.ctx.running_work  # type: ignore[attr-defined]
    assert client.get("/api/workspaces/ws-home/running").json() == {"running_now": []}
    with work.track("CodeHiro", AI_ASK, "AI ask for review", name="commit 3f2a1c"):
        running = client.get("/api/workspaces/ws-home/running").json()["running_now"]
    assert [(r["who"], r["what"], r["name"]) for r in running] == [("CodeHiro", "AI ask for review", "commit 3f2a1c")]


def test_another_workspace_is_asked_through_its_own_core(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(WorkspaceService, "running_now",
                        lambda _self, wid, running_work=None: asked.append((wid, running_work)) or [])
    assert client.get("/api/workspaces/ws-other/running").json() == {"running_now": []}
    assert asked == [("ws-other", None)]  # never this core's own running work


@pytest.mark.parametrize("body, mode", [({"admin": True}, "wait"), ({"admin": True, "mode": "now"}, "now")])
def test_a_restart_waits_unless_told_to_cut(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                            body: dict[str, Any], mode: str) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(WorkspaceService, "restart",
                        lambda _self, wid, *, admin, mode="wait": asked.append((wid, admin, mode)) or Result.success(None))
    assert client.post("/api/workspaces/ws-home/restart", json=body).status_code == 200
    assert asked == [("ws-home", True, mode)]


def test_a_restart_refuses_another_mode(client: TestClient) -> None:
    assert client.post("/api/workspaces/ws-home/restart", json={"mode": "later"}).status_code == 422
