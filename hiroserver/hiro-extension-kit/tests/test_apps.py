"""The app switcher's list (hiroleague.py `apps_for`): the apps one person may open, as the core answers sites.list,
Hiro Core first for a role that opens its settings, then the core's own order, the app it is shown in marked `here`."""

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk import ExtensionRequestError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hiro_channel_sdk.constants import METHOD_SITES_LIST, METHOD_SITES_PICTURE
from hiro_channel_sdk.pictures import AppPicture

from hiro_extension_kit import errors, extension, hiroleague, hiroleague_api
from hiro_extension_kit.auth.guard import KIT_RULES
from hiro_extension_kit.errors import NotFound, OutsideError, Unavailable

NET = {"extension": "net", "title": "Network", "icon": "network", "url": "http://net.hiro.local", "online": True}
HOME = {"extension": "home", "title": "Home", "icon": "house", "url": "http://home.hiro.local", "online": False}

OWN = AppPicture.of(b"\x89PNG\r\n\x1a\n" + b"net")
HOMES = AppPicture.of(b"\x89PNG\r\n\x1a\n" + b"home")


class FakeClient:
    def __init__(self, answer: dict[str, Any] | Exception, connected: bool = True) -> None:
        self.answer = answer
        self.connected = connected
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.status_detail: dict[str, Any] = {}
        self.url = "ws://127.0.0.1:18082"

    async def request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        self.asked.append((method, params))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def link(monkeypatch: pytest.MonkeyPatch):
    me = SimpleNamespace(name="net", site_title="Network", site_icon="network", site_default="http://net.hiro.local",
                         image=OWN)
    monkeypatch.setattr(hiroleague, "ext", lambda: me)
    the_link = hiroleague.HiroLeagueLink.__new__(hiroleague.HiroLeagueLink)
    the_link.admin_url_set = "http://hiro.local"
    the_link.site_url_set = "http://net.hiro.local"
    the_link.pictures = {}
    return the_link


def _apps(link, client: FakeClient, person_id: str = "p1") -> list[dict[str, Any]]:
    link.client = client
    return asyncio.run(link.apps_for(person_id))


def test_an_owner_sees_hiro_core_first_and_this_app_marked_here(link):
    client = FakeClient({"apps": [HOME, NET], "opens_settings": True})
    apps = _apps(link, client)
    assert client.asked == [(METHOD_SITES_LIST, {"person_id": "p1"})]
    assert [(a["extension"], a["here"]) for a in apps] == [("hiroleague", False), ("home", False), ("net", True)]
    assert apps[0]["title"] == "Hiro Core"
    assert apps[0]["url"] == "http://hiro.local" and apps[1]["online"] is False


def test_at_https_the_core_is_asked_for_https_addresses_and_an_app_it_leaves_at_http_stays(link):
    """The core knows which apps' kits can follow a person to https; a core that doesn't know the question answers
    http, and those links go on working."""
    secure_net = {**NET, "url": "https://net.hiro.local"}
    client = link.client = FakeClient({"apps": [HOME, secure_net], "opens_settings": True})
    page = SimpleNamespace(scope={"scheme": "https"}, client=None, headers={})
    apps = asyncio.run(link.apps_for("p1", page))
    assert client.asked == [(METHOD_SITES_LIST, {"person_id": "p1", "https": True})]
    assert [a["url"] for a in apps] == ["https://hiro.local", "http://home.hiro.local", "https://net.hiro.local"]
    assert asyncio.run(link.apps_for("dev", page))[0]["url"] == "https://net.hiro.local"  # itself, where it is open


def test_the_cores_tile_carries_its_extensions_page_for_who_may_open_it(link):
    opens = _apps(link, FakeClient({"apps": [NET], "opens_settings": True, "opens_extensions": True}))
    assert opens[0]["extensions_url"] == "http://hiro.local/extensions"
    other = _apps(link, FakeClient({"apps": [NET], "opens_settings": True, "opens_extensions": False}))
    older_core = _apps(link, FakeClient({"apps": [NET], "opens_settings": True}))
    assert other[0]["extensions_url"] == "" and older_core[0]["extensions_url"] == ""


def test_a_role_that_doesnt_open_the_settings_sees_only_the_apps(link):
    apps = _apps(link, FakeClient({"apps": [NET], "opens_settings": False}))
    assert [a["extension"] for a in apps] == ["net"]


def test_this_app_shows_even_before_its_site_is_declared(link):
    apps = _apps(link, FakeClient({"apps": [HOME], "opens_settings": False}))
    assert [(a["extension"], a["here"]) for a in apps] == [("net", True), ("home", False)]


def test_sign_in_off_lists_only_this_app_without_asking(link):
    client = FakeClient({"apps": [HOME], "opens_settings": True})
    assert [a["extension"] for a in _apps(link, client, person_id="dev")] == ["net"]
    assert client.asked == []


def test_the_core_away_or_failing_says_why(link):
    with pytest.raises(Unavailable):
        _apps(link, FakeClient({}, connected=False))
    with pytest.raises(Unavailable):
        _apps(link, FakeClient(ExtensionRequestError("timeout", "no answer")))
    with pytest.raises(OutsideError, match="method_not_found"):
        _apps(link, FakeClient(ExtensionRequestError("method_not_found", "unknown method")))
    with pytest.raises(OutsideError, match="can't be read"):
        _apps(link, FakeClient({"apps": [{"title": "no name"}], "opens_settings": True}))


def test_anyone_with_a_role_may_ask():
    assert [(r.path, r.who) for r in KIT_RULES] == [("/api/apps", "signed_in"), ("/api/page-problems", "signed_in")]


def test_each_tile_names_its_apps_own_picture(link):
    home = {**HOME, "picture": "abc"}
    apps = _apps(link, FakeClient({"apps": [home, NET], "opens_settings": True, "core_picture": "def"}))
    assert [a["picture"] for a in apps] == ["apps/hiroleague/picture?v=def", "apps/home/picture?v=abc", ""]
    older_core = _apps(link, FakeClient({"apps": [HOME], "opens_settings": True}))
    # Its own is in its build, whatever the core says; the others draw their icons
    assert [a["picture"] for a in older_core] == ["", f"apps/net/picture?v={OWN.hash}", ""]


def test_another_apps_picture_is_asked_of_the_core_once_for_each_new_one(link):
    client = link.client = FakeClient(HOMES.wire())
    assert asyncio.run(link.picture_of("net", OWN.hash)) == OWN and client.asked == []
    for _ in range(2):
        assert asyncio.run(link.picture_of("home", HOMES.hash)) == HOMES
    assert client.asked == [(METHOD_SITES_PICTURE, {"extension": "home"})]
    newer = AppPicture.of(HOMES.data + b"2")
    client.answer = newer.wire()
    assert asyncio.run(link.picture_of("home", newer.hash)) == newer and len(client.asked) == 2


def test_a_picture_that_cant_be_had_says_why(link):
    for answer, error in ((ExtensionRequestError("not_found", "none"), NotFound),
                          (ExtensionRequestError("method_not_found", "an older core"), NotFound),
                          (ExtensionRequestError("timeout", "no answer"), Unavailable),
                          ({"data": "PHN2Zz4="}, OutsideError)):  # an <svg>: never shown
        link.client = FakeClient(answer)
        with pytest.raises(error):
            asyncio.run(link.picture_of("home", "x"))


def test_the_route_gives_the_image_kept_by_browsers_while_its_hash_holds(link, monkeypatch):
    monkeypatch.setattr(hiroleague_api, "link", link)
    link.client = FakeClient(HOMES.wire())
    app = FastAPI()
    app.include_router(hiroleague_api.router)
    errors.install(app)
    page = TestClient(app)
    r = page.get(f"/api/apps/home/picture?v={HOMES.hash}")
    assert (r.content, r.headers["content-type"]) == (HOMES.data, "image/png")
    assert "immutable" in r.headers["cache-control"] and r.headers["x-content-type-options"] == "nosniff"
    assert page.get("/api/apps/home/picture?v=old").headers["cache-control"] == "no-cache"


def test_the_picture_ships_in_the_declaration_and_a_missing_file_stops_the_app(tmp_path: Path, monkeypatch):
    file = tmp_path / "app-picture.webp"
    file.write_bytes(OWN.data)
    me = replace(extension.ext(), picture=file)
    monkeypatch.setattr(hiroleague, "ext", lambda: me)
    assert hiroleague.info_for("http://net.hiro.local").picture == OWN.hash
    assert asyncio.run(hiroleague.link._picture({})) == OWN.wire()
    with pytest.raises(ValueError, match="can't be read"):
        replace(me, picture=tmp_path / "gone.webp")
