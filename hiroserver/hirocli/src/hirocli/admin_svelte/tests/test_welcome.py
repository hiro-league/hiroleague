"""Onboarding, phase 4: the setup link's routes. Opening the page spends nothing; the owner is made with the owner
item's own checks, then the code is spent and the opener signed in; a refusal keeps the code; a spent code never
works again."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.domain.people import OWNER_ROLE, list_people
from hirocli.domain.preferences import load_preferences
from hirocli.domain.setup_link import new_code

OWNER = {"name": "Sam", "sign_in": "sam", "password": "correct horse"}


def _app(workspace: Path) -> FastAPI:
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=workspace, config=SimpleNamespace(admin_port=18083))
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)
    app.include_router(api)
    return app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    auth_routes._failures.clear()
    return TestClient(_app(tmp_path))


def test_opening_the_link_spends_nothing(client: TestClient, tmp_path: Path) -> None:
    code = new_code(tmp_path)
    for _ in range(2):  # a reload
        checked = client.post("/api/auth/welcome/check", json={"code": code}).json()
        assert checked["state"] == "good" and checked["item"]["id"] == "owner"
    assert client.post("/api/auth/welcome/check", json={"code": "not-it"}).json() == {"state": "used", "item": None}


def test_the_link_makes_the_owner_signs_them_in_and_is_spent(client: TestClient, tmp_path: Path) -> None:
    code = new_code(tmp_path)
    made = client.post("/api/auth/welcome/owner", json={"code": code, **OWNER})
    assert made.status_code == 200 and made.json()["saved"] is True
    assert "hiro_admin_18083=" in made.headers["set-cookie"]
    owner = next(p for p in list_people(tmp_path) if OWNER_ROLE in p.role_ids)
    assert (owner.name, owner.sign_in) == ("Sam", "sam")
    assert load_preferences(tmp_path).memory.user_name == "Sam"  # the one name reaches their memory
    me = client.get("/api/auth/me").json()
    assert me["person"]["name"] == "Sam" and me["setup_left"] == 1  # the AI providers and models are left

    again = client.post("/api/auth/welcome/owner", json={"code": code, **OWNER, "sign_in": "other"})
    assert again.status_code == 409 and "owner already" in again.json()["detail"]
    assert client.post("/api/auth/welcome/check", json={"code": code}).json()["state"] == "owner"


def test_a_refusal_keeps_the_code(client: TestClient, tmp_path: Path) -> None:
    code = new_code(tmp_path)
    short = client.post("/api/auth/welcome/owner", json={"code": code, **OWNER, "password": "short"})
    assert short.json() == {"saved": False, "field": "password", "fix": "The password needs at least 8 characters."}
    assert "set-cookie" not in short.headers
    assert client.post("/api/auth/welcome/check", json={"code": code}).json()["state"] == "good"


def test_a_replaced_link_says_how_to_get_a_new_one(client: TestClient, tmp_path: Path) -> None:
    old = new_code(tmp_path)
    new_code(tmp_path)
    refused = client.post("/api/auth/welcome/owner", json={"code": old, **OWNER})
    assert refused.status_code == 409 and "hiro setup link" in refused.json()["detail"]
    assert list_people(tmp_path) == []
