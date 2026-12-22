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
from hirocli.domain.app_pictures import core_picture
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
        {"extension": "hiroleague", "title": "Hiro Core", "icon": "hiroleague", "url": "http://testserver",
         "online": True, "here": True, "picture": f"apps/hiroleague/picture?v={core_picture().hash}",
         "extensions_url": ""},
        {"extension": "home", "title": "Home", "icon": "house", "url": "http://homehiro.local", "online": True,
         "here": False, "picture": ""},
    ]
    shown = client.get(f"/api/{apps[0]['picture']}")  # the picture a tile names, for whoever sees the grid
    assert (shown.content, shown.headers["content-type"]) == (core_picture().data, "image/webp")
    assert client.get("/api/apps/home/picture").status_code == 404

    # Every core permission opens the admin's pages, but a route with no rule stays the owner's
    set_rights(family["path"], "kid", CORE_SOURCE, every_core_key())
    assert client.get("/api/auth/me").json()["can_open_settings"] is True
    assert client.get("/api/secret").status_code == 403


def test_the_grid_offers_the_extensions_page_only_to_who_may_open_it(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "mark", "kid password")
    set_rights(family["path"], "kid", CORE_SOURCE, ["logs.see"])  # opens the admin, not that page
    assert client.get("/api/apps").json()["apps"][0]["extensions_url"] == ""
    set_rights(family["path"], "kid", CORE_SOURCE, ["extensions.see"])
    assert client.get("/api/apps").json()["apps"][0]["extensions_url"] == "http://testserver/extensions"
    _sign_in(client, "michel", "correct horse")
    assert client.get("/api/apps").json()["apps"][0]["extensions_url"] == "http://testserver/extensions"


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
    home = {"extension": "home", "title": "Home", "icon": "house", "url": "http://homehiro.local", "online": True, "picture": ""}
    core = {"core_picture": core_picture().hash}
    owner = _run(sign_in.handle_sites_list({"person_id": family["michel"].person_id}, ctx))
    assert owner == {"apps": [home], "opens_settings": True, "opens_extensions": True, **core}
    kid = _run(sign_in.handle_sites_list({"person_id": family["mark"].person_id}, ctx))
    assert kid == {"apps": [home], "opens_settings": False, "opens_extensions": False, **core}
    nobody = {"apps": [], "opens_settings": False, "opens_extensions": False}
    assert _run(sign_in.handle_sites_list({"person_id": "nobody"}, ctx)) == nobody


def test_every_list_of_apps_is_in_one_order(family: dict[str, Any], monkeypatch) -> None:
    """The app grid is the same everywhere: the core, then APP_ORDER, then an app it doesn't name, whatever order they
    connected in; the core's own list and the one it gives an app agree."""
    names = ("zebra", "eval", "study", "hello", "home", "train", "net", "code")
    client = _with_apps(family, monkeypatch, *(_app_info(n, NEW_KIT) for n in names))
    ordered = ["code", "home", "net", "study", "train", "eval", "hello", "zebra"]
    listed = client.get("/api/apps", headers=HTTP).json()["apps"]
    assert [a["extension"] for a in listed] == ["hiroleague", *ordered]
    ctx = SimpleNamespace(msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-home")),
                          server_ctx=SimpleNamespace(workspace_path=family["path"], extension_manager=family["ext"]))
    answer = _run(sign_in.handle_sites_list({"person_id": family["michel"].person_id}, ctx))
    assert [a["extension"] for a in answer["apps"]] == ordered


def test_a_next_off_the_site_goes_to_its_start(family: dict[str, Any]) -> None:
    client = family["client"]
    _sign_in(client, "michel", "correct horse")
    r = client.get("/api/auth/for/home", params={"next": "//evil.example/x"})
    assert parse_qs(urlsplit(r.headers["location"]).query)["next"] == ["/"]


def _run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


HTTPS = {"x-forwarded-proto": "https", "host": "hiro.local"}
HTTP = {"host": "hiro.local"}
NEW_KIT, OLD_KIT = "0.3.38+b40", "0.3.37+b39"


def _app_info(name: str, built_with: str, url: str = "") -> dict[str, Any]:
    site = {"kind": "site", "title": name.title(), "icon": "house", "url": url or f"http://{name}.hiro.local", "roles": []}
    return {"name": name, "built_with": built_with, "offers": {"shows": [site]}}


def _with_apps(family: dict[str, Any], monkeypatch, *infos: dict[str, Any]) -> TestClient:
    """The front door's own side of the core, with these apps connected, and Michel signed in at http and at https."""
    live = {f"ext-{i['name']}": {"name": i["name"], "info": i} for i in infos}
    monkeypatch.setattr(family["ext"], "snapshot", lambda: live)
    client = TestClient(family["client"].app, follow_redirects=False, client=("127.0.0.1", 50000),
                        base_url="http://hiro.local")
    jar = []
    for headers in (HTTP, HTTPS):
        r = client.post("/api/auth/sign-in", json={"sign_in": "michel", "password": "correct horse"}, headers=headers)
        jar.append(r.headers["set-cookie"].split(";")[0])
    client.cookies.clear()
    client.headers["cookie"] = "; ".join(jar)
    return client


def _browse(client: TestClient, url: str) -> list[str]:
    """Follow a sign-out as a browser does, each app ending its session and sending it back to the core's own address,
    as the kit does: one whose kit is old knows the core at http alone. The places it passed through."""
    seen = []
    for _ in range(10):
        parts = urlsplit(url)
        seen.append(f"{parts.scheme}://{parts.netloc}{parts.path}")
        if parts.path == "/sign-in":
            return [*seen, parts.query]
        if parts.netloc == "hiro.local":
            url = client.get(f"{parts.path}?{parts.query}",
                             headers=HTTPS if parts.scheme == "https" else HTTP).headers["location"]
            continue
        back = urlsplit(parse_qs(parts.query)["next"][0])
        assert back.netloc == "hiro.local"
        if parts.netloc.startswith("old"):
            assert (parts.scheme, back.scheme) == ("http", "http")
        url = back.geturl()
    raise AssertionError(f"the sign-out never ended: {seen}")


def test_signing_out_here_passes_through_every_app(family: dict[str, Any], monkeypatch) -> None:
    """Two apps and more: the core sends the browser to each in turn, since an app sends it on to the core alone."""
    client = _with_apps(family, monkeypatch, _app_info("home", NEW_KIT), _app_info("old", OLD_KIT),
                        _app_info("net", NEW_KIT))
    then = client.post("/api/auth/sign-out", headers=HTTP).json()["then"]
    hop = "http://hiro.local/api/auth/sign-out/next"
    assert _browse(client, then) == [
        "http://home.hiro.local/api/auth/signout", hop, "http://net.hiro.local/api/auth/signout", hop,
        "http://old.hiro.local/api/auth/signout", hop, "http://hiro.local/sign-in", ""]
    assert client.get("/api/auth/me", headers=HTTP).json()["signed_in"] is False


def test_signing_out_at_https_ends_at_https_an_old_kit_by_http(family: dict[str, Any], monkeypatch) -> None:
    client = _with_apps(family, monkeypatch, _app_info("home", NEW_KIT), _app_info("old", OLD_KIT),
                        _app_info("net", NEW_KIT))
    monkeypatch.setattr(auth_routes, "_https_is_on", lambda _path: True)
    then = client.post("/api/auth/sign-out", headers=HTTPS).json()["then"]
    assert _browse(client, then) == [
        "https://home.hiro.local/api/auth/signout", "https://hiro.local/api/auth/sign-out/next",
        "https://net.hiro.local/api/auth/signout", "https://hiro.local/api/auth/sign-out/next",
        "http://old.hiro.local/api/auth/signout", "http://hiro.local/api/auth/sign-out/next",
        "https://hiro.local/sign-in", ""]
    # An address somebody made up never sends a browser to https while it is off
    monkeypatch.setattr(auth_routes, "_https_is_on", lambda _path: False)
    made_up = client.get("/api/auth/sign-out/next", params={"https": "1", "left": "nobody"}, headers=HTTP)
    assert made_up.headers["location"] == "http://hiro.local/sign-in"


def test_an_apps_sign_out_ends_the_others_and_comes_back_to_sign_in(family: dict[str, Any], monkeypatch) -> None:
    client = _with_apps(family, monkeypatch, _app_info("home", NEW_KIT), _app_info("net", NEW_KIT))
    for headers, way in ((HTTP, "http"), (HTTPS, "https")):
        r = client.get("/api/auth/sign-out", params={"for": "home"}, headers=headers)
        assert r.status_code == 303
        assert _browse(client, r.headers["location"]) == [  # home skipped: it asked, signed out already
            f"{way}://net.hiro.local/api/auth/signout", f"{way}://hiro.local/api/auth/sign-out/next",
            f"{way}://hiro.local/sign-in", "for=home"]
        assert client.get("/api/auth/me", headers=headers).json()["signed_in"] is False


def test_with_no_app_connected_signing_out_goes_nowhere_else(family: dict[str, Any], monkeypatch) -> None:
    client = _with_apps(family, monkeypatch)
    assert client.post("/api/auth/sign-out", headers=HTTP).json() == {"then": None}


def test_every_address_follows_the_page_it_is_on(family: dict[str, Any], monkeypatch) -> None:
    """The Apps card, an app's app switcher and the way back after signing in: at https from a page at https, but for an
    app whose kit can't follow and one whose address has a number or a port."""
    client = _with_apps(family, monkeypatch, _app_info("home", NEW_KIT), _app_info("old", OLD_KIT),
                        _app_info("net", NEW_KIT, "http://192.168.1.20:8100"), _app_info("unsaid", ""))
    at_http = ["http://home.hiro.local", "http://192.168.1.20:8100", "http://old.hiro.local", "http://unsaid.hiro.local"]
    at_https = ["https://home.hiro.local", *at_http[1:]]
    for headers, way, sites in ((HTTP, "http", at_http), (HTTPS, "https", at_https)):
        apps = client.get("/api/apps", headers=headers).json()["apps"]
        assert [a["url"] for a in apps] == [f"{way}://hiro.local", *sites]
        back = [client.get(f"/api/auth/for/{a}", headers=headers).headers["location"] for a in ("home", "net", "old")]
        assert [b.split("/api/")[0] for b in back] == sites[:3]

    ctx = SimpleNamespace(msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-home")),
                          server_ctx=SimpleNamespace(workspace_path=family["path"], extension_manager=family["ext"]))
    who = {"person_id": family["michel"].person_id}
    assert [a["url"] for a in _run(sign_in.handle_sites_list(who, ctx))["apps"]] == at_http
    assert [a["url"] for a in _run(sign_in.handle_sites_list({**who, "https": True}, ctx))["apps"]] == at_https


def test_a_code_only_for_an_app_the_persons_roles_open(family: dict[str, Any], monkeypatch) -> None:
    # Ground B: the Apps card hid the app, but /api/auth/for/<app> still made its code (the same gate now)
    adults_only = {**HOME_INFO, "offers": {"shows": [{**HOME_INFO["offers"]["shows"][0], "roles": ["adult"]}]}}
    monkeypatch.setattr(family["ext"], "snapshot", lambda: {"ext-home": {"name": "home", "info": adults_only}})
    client = family["client"]
    _sign_in(client, "mark", "kid password")
    r = client.get("/api/auth/for/home", params={"next": "/"})
    assert r.status_code == 303 and r.headers["location"].startswith("/sign-in?")
    assert "roles" in parse_qs(urlsplit(r.headers["location"]).query)["signin_error"][0]
