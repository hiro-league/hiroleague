"""Phase 6: the admin asks for its own sign-in before any /api route but /api/auth/*."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.domain import callers
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.people import add_person


def _app(workspace: Path) -> FastAPI:
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=workspace, config=SimpleNamespace(admin_port=18083))
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)

    @api.get("/secret")
    async def secret() -> str:
        return "family"

    @api.get("/who")
    async def who() -> dict:  # Ground B phase 11: the caller a route runs as
        caller = callers.current()
        return {"kind": caller.kind if caller else None, "person": caller.name if caller else None}

    app.include_router(api)

    @app.get("/")
    async def page() -> dict:
        return {"page": "the admin's static files"}

    return app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    auth_routes._failures.clear()
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    return TestClient(_app(tmp_path))


def test_api_needs_a_sign_in_but_the_page_and_auth_dont(client: TestClient) -> None:
    assert client.get("/api/secret").status_code == 401
    assert client.get("/").status_code == 200
    me = client.get("/api/auth/me").json()
    assert me == {
        "signed_in": False,
        "person": None,
        "role_name": None,
        "role_names": [],
        "owner": False,
        "core_keys": [],
        "levels": {},
        "features_off": [],
        "can_open_settings": False,
        "anyone_signs_in": True,
        "setup_left": 0,  # the owner's only
        "sign_in_offers": [],
        "place": None,  # the tests name no switchboard: as live
    }


def test_signing_in_opens_the_api_and_signing_out_closes_it(client: TestClient) -> None:
    wrong = client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "wrong horse"})
    assert wrong.status_code == 401 and wrong.json()["detail"] == "Wrong name or password."

    ok = client.post("/api/auth/sign-in", json={"sign_in": "Michel", "password": "correct horse"})
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"]
    # Phase 8: Lax, so an extension's site can send the browser here
    assert "hiro_admin_18083=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Secure" not in cookie  # plain http on this machine
    assert client.get("/api/secret").json() == "family"
    assert client.get("/api/auth/me").json()["person"]["name"] == "Michel"

    client.post("/api/auth/sign-out")
    assert client.get("/api/secret").status_code == 401


MICHEL = {"sign_in": "michel", "password": "correct horse"}
HTTPS = {"x-forwarded-proto": "https"}  # what the front door adds


def _cookies(answer) -> dict[str, str]:
    """The cookies one answer sets, by name, as the browser is told."""
    return {c.split("=", 1)[0]: c for c in answer.headers.get_list("set-cookie")}


def test_https_signs_in_with_a_cookie_of_its_own(tmp_path: Path, client: TestClient) -> None:
    """One browser, http then https then http: each way has its own cookie and reads only its own. (A browser refuses an
    http page a secure cookie's name, so with one name the second http sign-in would never stick.)"""
    http = _cookies(client.post("/api/auth/sign-in", json=MICHEL))
    assert list(http) == ["hiro_admin_18083"] and "Secure" not in http["hiro_admin_18083"]

    door = TestClient(client.app, client=("127.0.0.1", 50000))  # behind the front door, on this machine
    https = _cookies(door.post("/api/auth/sign-in", json=MICHEL, headers=HTTPS))
    assert list(https) == ["__Host-hiro_admin_18083"]
    said = https["__Host-hiro_admin_18083"]
    assert "Secure" in said and "Path=/" in said and "HttpOnly" in said and "Domain" not in said

    at_http = http["hiro_admin_18083"].split(";")[0]
    at_https = said.split(";")[0]

    def secret(cookie: str, headers: dict) -> int:
        with TestClient(client.app, client=("127.0.0.1", 50000)) as fresh:
            return fresh.get("/api/secret", headers={**headers, "cookie": cookie}).status_code

    assert secret(at_https, HTTPS) == 200 and secret(at_http, {}) == 200
    assert secret(at_http, HTTPS) == 401 and secret(at_https, {}) == 401  # never the other's
    assert secret(f"{at_http}; {at_https}", {}) == 200  # both in one browser

    # Signing out at https ends that one, dropped the way a browser takes it; http stays signed in
    out = door.post("/api/auth/sign-out", headers={**HTTPS, "cookie": at_https})
    dropped = _cookies(out)["__Host-hiro_admin_18083"]
    assert "Max-Age=0" in dropped and "Secure" in dropped
    assert secret(at_https, HTTPS) == 401 and secret(at_http, {}) == 200


def test_only_this_machine_says_a_request_came_by_https(client: TestClient) -> None:
    far = TestClient(client.app, client=("192.168.1.50", 50000))
    assert list(_cookies(far.post("/api/auth/sign-in", json=MICHEL, headers=HTTPS))) == ["hiro_admin_18083"]


def test_too_many_wrong_passwords_wait(client: TestClient) -> None:
    for _ in range(10):
        client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "wrong horse"})
    blocked = client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "correct horse"})
    assert blocked.status_code == 429


# ---- a test environment's quick sign-in (its switchboard): no sign-in screen


def _named_board(tmp_path: Path, monkeypatch, sign_in: dict) -> None:
    import json

    from hiro_commons import switchboard

    path = tmp_path / "switchboard.json"
    path.write_text(json.dumps({"place": "env2", "preset": "Safe", "modes": {}, "sign_in": sign_in}), encoding="utf-8")
    monkeypatch.setattr(switchboard, "_board", switchboard.read({switchboard.ENV: str(path)}))


def test_with_sign_in_off_in_a_test_environment_everyone_is_the_owner(client: TestClient, tmp_path, monkeypatch) -> None:
    _named_board(tmp_path, monkeypatch, {"mode": "off"})
    me = client.get("/api/auth/me").json()
    assert me["signed_in"] is True and me["person"]["name"] == "Michel" and me["can_open_settings"] is True
    assert client.get("/api/secret").status_code == 200  # no cookie, no sign-in screen


def test_as_a_person_everyone_is_them_with_their_role(client: TestClient, tmp_path, monkeypatch) -> None:
    kid = add_person(tmp_path, name="Mark", role_id="kid")
    _named_board(tmp_path, monkeypatch, {"mode": "as", "person": kid.person_id, "name": "Mark"})
    me = client.get("/api/auth/me").json()
    assert me["person"]["name"] == "Mark" and me["can_open_settings"] is False
    assert client.get("/api/secret").status_code == 403  # a kid's role doesn't open the settings


def test_as_someone_not_in_the_family_list_people_sign_in(client: TestClient, tmp_path, monkeypatch) -> None:
    _named_board(tmp_path, monkeypatch, {"mode": "as", "person": "gone", "name": "Gone"})
    assert client.get("/api/auth/me").json()["signed_in"] is False
    assert client.get("/api/secret").status_code == 401


def test_guessing_across_many_names_from_one_address_waits(client: TestClient) -> None:
    # Ground B: the count was per name only, so a guess across names was never slowed
    for i in range(30):
        client.post("/api/auth/sign-in", json={"sign_in": f"someone{i}", "password": "guess"})
    blocked = client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "correct horse"})
    assert blocked.status_code == 429


def test_the_list_of_failures_stays_small(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(auth_routes, "_MAX_TRACKED", 20)
    monkeypatch.setattr(auth_routes, "_MAX_FAILURES_PER_ADDRESS", 10_000)
    for i in range(60):
        client.post("/api/auth/sign-in", json={"sign_in": f"name{i}", "password": "guess"})
    assert len(auth_routes._failures) <= 20


def test_the_address_behind_the_front_door_is_the_browsers() -> None:
    from starlette.requests import Request

    def request(peer: str, forwarded: str) -> Request:
        return Request({"type": "http", "client": (peer, 1), "headers": [(b"x-forwarded-for", forwarded.encode())]})

    assert auth_routes.client_address(request("127.0.0.1", "192.168.1.40, 127.0.0.1")) == "192.168.1.40"
    assert auth_routes.client_address(request("192.168.1.66", "10.0.0.1")) == "192.168.1.66"  # not ours to believe


def test_a_route_runs_as_the_signed_in_person(client: TestClient) -> None:
    # Ground B phase 11: every admin route names its caller, the person signed in; never the owner by default
    client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "correct horse"})
    assert client.get("/api/who").json() == {"kind": callers.PERSON, "person": "Michel"}
