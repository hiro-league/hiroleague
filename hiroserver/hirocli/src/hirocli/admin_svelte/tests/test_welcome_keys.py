"""Onboarding, phase 4: the install hands the keys it found to the running core with the setup link's code; they are
held for the wizard, only while the link works, and never answered back."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.domain.found_keys import held
from hirocli.domain.setup_link import new_code

KEY = "sk-found-in-the-terminal"


def _client(workspace: Path) -> TestClient:
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=workspace, config=SimpleNamespace(admin_port=18083))
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])
    api.include_router(auth_router)
    app.include_router(api)
    return TestClient(app)


def test_the_keys_found_are_held_with_a_good_link(tmp_path: Path) -> None:
    code = new_code(tmp_path)
    answer = _client(tmp_path).post("/api/auth/welcome/keys", json={
        "code": code, "keys": [{"provider_id": "openai", "env": "OPENAI_API_KEY", "key": KEY}]})
    assert answer.status_code == 200 and answer.json() == {"held": ["openai"]}
    assert KEY not in answer.text
    assert [(k.provider_id, k.key) for k in held(tmp_path)] == [("openai", KEY)]


def test_a_spent_link_holds_nothing(tmp_path: Path) -> None:
    refused = _client(tmp_path).post("/api/auth/welcome/keys", json={
        "code": "not-it", "keys": [{"provider_id": "openai", "env": "OPENAI_API_KEY", "key": KEY}]})
    assert refused.status_code == 409 and held(tmp_path) == []


def test_only_a_providers_own_variable_is_taken(tmp_path: Path) -> None:
    code = new_code(tmp_path)
    refused = _client(tmp_path).post("/api/auth/welcome/keys", json={
        "code": code, "keys": [{"provider_id": "openai", "env": "PATH", "key": KEY}]})
    assert refused.status_code == 400 and held(tmp_path) == []
