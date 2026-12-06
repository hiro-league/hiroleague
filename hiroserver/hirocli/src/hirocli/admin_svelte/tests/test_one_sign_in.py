"""Phase 8: one sign-in for HiroLeague and its extensions' sites.

A role that doesn't open HiroLeague's settings signs in for the apps only; an extension's site gets
signed-in browsers back with a one-time code it redeems over its connection (auth.code). Signing in with Home
Assistant is the core's own: test_home_assistant_sign_in.py.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.domain.access import CORE_SOURCE, set_rights
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.core_features import every_core_key
from hirocli.domain.people import PeopleError, add_person, list_roles, set_role_admin
from hirocli.runtime import sign_in_for_extensions as sign_in
from hirocli.runtime.request_handler import RequestRefused

HOME_INFO = {
    "name": "home",
    "offers": {
        "shows": [{"kind": "site", "title": "Home", "icon": "house", "url": "http://homehiro.local/x", "roles": []}],
    },
}


class FakeExtensions:
    """The running server's ExtensionManager, as far as the sign-in routes use it."""

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {"ext-home": {"name": "home", "info": HOME_INFO}}


def _app(workspace: Path, extensions: FakeExtensions) -> FastAPI:
    app = FastAPI()
    app.state.ctx = SimpleNamespace(
        workspace_path=workspace, config=SimpleNamespace(admin_port=18083), extension_manager=extensions
    )
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)

    @api.get("/secret")
    async def secret() -> str:
        return "settings"

    app.include_router(api)
    return app


@pytest.fixture
def family(tmp_path: Path) -> dict[str, Any]:
    auth_routes._failures.clear()
    sign_in.CODES.__init__()
    michel = add_person(tmp_path, name="Michel", role_id="owner")
    give_sign_in(tmp_path, michel.person_id, sign_in="michel", password="correct horse")
    mark = add_person(tmp_path, name="Mark", role_id="kid")
    give_sign_in(tmp_path, mark.person_id, sign_in="mark", password="kid password")
    extensions = FakeExtensions()
    client = TestClient(_app(tmp_path, extensions), follow_redirects=False)
    return {"path": tmp_path, "michel": michel, "mark": mark, "ext": extensions, "client": client}


def _sign_in(client: TestClient, name: str, password: str) -> None:
    assert client.post("/api/auth/sign-in", json={"sign_in": name, "password": password}).status_code == 200


def test_only_the_owner_opens_the_settings_by_default(family: dict[str, Any]) -> None:
    roles = {r.role_id: r.admin for r in list_roles(family["path"])}
    assert roles == {"owner": True, "adult": False, "kid": False}
    with pytest.raises(PeopleError):
        set_role_admin(family["path"], "owner", False)


def test_a_kid_signs_in_for_the_apps_only(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "mark", "kid password")
    refused = client.get("/api/secret")
    assert refused.status_code == 403 and refused.json()["detail"] == "Only an owner can do this."
    me = client.get("/api/auth/me").json()
    assert me["can_open_settings"] is False and me["role_name"] == "Kid"
    apps = client.get("/api/apps").json()["apps"]
    assert apps == [
        {"extension": "hiroleague", "title": "HiroLeague", "icon": "hiroleague", "url": "http://testserver",
         "online": True, "here": True},
        {"extension": "home", "title": "Home", "icon": "house", "url": "http://homehiro.local", "online": True,
         "here": False},
    ]

    # Every core permission opens the admin's pages, but a route with no rule stays the owner's
    set_rights(family["path"], "kid", CORE_SOURCE, every_core_key())
    assert client.get("/api/auth/me").json()["can_open_settings"] is True
    assert client.get("/api/secret").status_code == 403


def test_a_signed_out_browser_goes_to_the_sign_in_page(family: dict[str, Any]) -> None:
    r = family["client"].get("/api/auth/for/home", params={"next": "/people"})
    assert r.status_code == 303 and r.headers["location"] == "/sign-in?for=home&next=%2Fpeople"


def test_a_signed_in_browser_goes_back_with_a_code_the_extension_redeems_once(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "mark", "kid password")
    r = client.get("/api/auth/for/home", params={"next": "/myroom?x=1"})
    back = urlsplit(r.headers["location"])
    assert r.status_code == 303 and f"{back.scheme}://{back.netloc}{back.path}" == "http://homehiro.local/api/auth/hiro"
    query = parse_qs(back.query)
    assert query["next"] == ["/myroom?x=1"]
    code = query["code"][0]

    other = SimpleNamespace(
        msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-other")),
        server_ctx=SimpleNamespace(workspace_path=family["path"], extension_manager=None),
    )
    with pytest.raises(RequestRefused):  # only the extension it was made for
        _run(sign_in.handle_auth_code({"code": code}, other))

    ctx = SimpleNamespace(
        msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-home")),
        server_ctx=SimpleNamespace(workspace_path=family["path"], extension_manager=None),
    )
    who = _run(sign_in.handle_auth_code({"code": code}, ctx))
    assert who.pop("token")  # Permissions phase 8: the person's proof, for this app alone
    assert who == {"person_id": family["mark"].person_id, "name": "Mark", "role_id": "kid", "role_ids": ["kid"],
                   "role_name": "Kid"}
    with pytest.raises(RequestRefused):  # one use
        _run(sign_in.handle_auth_code({"code": code}, ctx))


def test_an_app_asks_which_apps_a_person_may_open(family: dict[str, Any]) -> None:
    """The app switcher: an app asks (sites.list) for the person using it; the sites their role sees, and whether their
    role opens HiroLeague's settings."""
    ctx = SimpleNamespace(
        msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-home")),
        server_ctx=SimpleNamespace(workspace_path=family["path"], extension_manager=family["ext"]),
    )
    home = {"extension": "home", "title": "Home", "icon": "house", "url": "http://homehiro.local", "online": True}
    owner = _run(sign_in.handle_sites_list({"person_id": family["michel"].person_id}, ctx))
    assert owner == {"apps": [home], "opens_settings": True}
    kid = _run(sign_in.handle_sites_list({"person_id": family["mark"].person_id}, ctx))
    assert kid == {"apps": [home], "opens_settings": False}
    assert _run(sign_in.handle_sites_list({"person_id": "nobody"}, ctx)) == {"apps": [], "opens_settings": False}


def test_a_next_off_the_site_goes_to_its_start(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "michel", "correct horse")
    r = client.get("/api/auth/for/home", params={"next": "//evil.example/x"})
    assert parse_qs(urlsplit(r.headers["location"]).query)["next"] == ["/"]


def _run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


def test_signing_out_here_passes_through_the_apps(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "michel", "correct horse")
    then = client.post("/api/auth/sign-out").json()["then"]
    assert then == "http://homehiro.local/api/auth/signout?next=http%3A%2F%2Ftestserver%2Fsign-in"
    assert client.get("/api/auth/me").json()["signed_in"] is False


def test_an_apps_sign_out_ends_the_session_here_and_comes_back_to_sign_in(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "michel", "correct horse")
    r = client.get("/api/auth/sign-out", params={"for": "home"})
    assert r.status_code == 303 and r.headers["location"] == "http://testserver/sign-in?for=home"  # home skipped
    assert client.get("/api/auth/me").json()["signed_in"] is False


def test_a_code_only_for_an_app_the_persons_roles_open(family: dict[str, Any], monkeypatch) -> None:
    # Ground B: the Apps card hid the app, but /api/auth/for/<app> still made its code (the same gate now)
    adults_only = {**HOME_INFO, "offers": {"shows": [{**HOME_INFO["offers"]["shows"][0], "roles": ["adult"]}]}}
    monkeypatch.setattr(family["ext"], "snapshot", lambda: {"ext-home": {"name": "home", "info": adults_only}})
    client = family["client"]
    _sign_in(client, "mark", "kid password")
    r = client.get("/api/auth/for/home", params={"next": "/"})
    assert r.status_code == 303 and r.headers["location"].startswith("/sign-in?")
    assert "roles" in parse_qs(urlsplit(r.headers["location"]).query)["signin_error"][0]
