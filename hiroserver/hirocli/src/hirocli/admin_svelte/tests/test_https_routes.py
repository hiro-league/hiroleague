"""Settings → General → Https and Set up this device: only the owner changes or reads https, and a phone nobody signed
in on gets the steps' address and the certificate file, while https is on."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.admin_svelte.routes.https import https_router
from hirocli.domain.access import CORE_SOURCE, set_rights
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.core_features import every_core_key
from hirocli.domain.https_certificates import HttpsCertificateError
from hirocli.domain.people import add_person

FILE = b"0\x82the certificate"


class FakeNames:
    """The names service as the https tools use it (runtime/site_names.py)."""

    def __init__(self) -> None:
        self.on = False
        self.problem = ""
        self.changes: list[str] = []

    async def https_now(self) -> SimpleNamespace:
        return SimpleNamespace(on=self.on, address="https://hiro.local", problem=self.problem,
                               expires="2036-12-18T00:00:00+00:00" if self.on else None,
                               fingerprint="AB:CD" if self.on else None)

    async def set_https(self, on: bool) -> SimpleNamespace:
        self.changes.append("on" if on else "off")
        self.on = on and not self.problem
        return await self.https_now()

    async def remove_https(self) -> SimpleNamespace:
        self.changes.append("remove")
        self.on = False
        return await self.https_now()

    async def device_certificate(self) -> bytes | None:
        return FILE if self.on else None


@pytest.fixture
def names() -> FakeNames:
    return FakeNames()


@pytest.fixture
def client(tmp_path: Path, names: FakeNames) -> TestClient:
    auth_routes._failures.clear()
    for name, role in (("Michel", "owner"), ("Mark", "adult")):
        person = add_person(tmp_path, name=name, role_id=role)
        give_sign_in(tmp_path, person.person_id, sign_in=name.lower(), password="correct horse")
    set_rights(tmp_path, "adult", CORE_SOURCE, every_core_key())  # every page of the admin, and still no https
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=tmp_path, config=SimpleNamespace(admin_port=18083), site_names=names)
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)
    api.include_router(https_router)
    app.include_router(api)
    return TestClient(app)


def _sign_in(client: TestClient, name: str) -> None:
    assert client.post("/api/auth/sign-in", json={"sign_in": name, "password": "correct horse"}).status_code == 200


def test_the_owner_turns_https_on_off_and_removes_it(client: TestClient, names: FakeNames) -> None:
    _sign_in(client, "michel")
    off = {"on": False, "address": "https://hiro.local", "expires": None, "fingerprint": None, "problem": ""}
    assert client.get("/api/https").json() == off
    on = client.post("/api/https", json={"on": True}).json()
    assert on == {**off, "on": True, "expires": "2036-12-18T00:00:00+00:00", "fingerprint": "AB:CD"}
    assert client.post("/api/https", json={"on": False}).json()["on"] is False
    assert client.request("DELETE", "/api/https").json() == off
    assert names.changes == ["on", "off", "remove"]


def test_what_stops_https_comes_back_in_words(client: TestClient, names: FakeNames) -> None:
    _sign_in(client, "michel")
    names.problem = "Another program uses port 443."
    answer = client.post("/api/https", json={"on": True})
    assert answer.status_code == 200
    assert (answer.json()["on"], answer.json()["problem"]) == (False, "Another program uses port 443.")


@pytest.mark.parametrize("who", ["", "mark"])
def test_nobody_but_the_owner_reads_or_changes_it(client: TestClient, names: FakeNames, who: str) -> None:
    if who:
        _sign_in(client, who)
    for method, body in (("GET", None), ("POST", {"on": True}), ("DELETE", None)):
        assert client.request(method, "/api/https", json=body).status_code == (403 if who else 401), method
    assert names.changes == []


def test_a_phone_nobody_signed_in_on_gets_the_file_while_https_is_on(client: TestClient, names: FakeNames) -> None:
    assert client.get("/api/set-up-device").json() == {"on": False, "address": "https://hiro.local"}
    gone = client.get("/api/set-up-device/certificate")
    assert gone.status_code == 404 and "off" in gone.json()["detail"]

    names.on = True
    assert client.get("/api/set-up-device").json() == {"on": True, "address": "https://hiro.local"}
    file = client.get("/api/set-up-device/certificate")
    assert file.content == FILE
    assert file.headers["content-type"] == "application/x-x509-ca-cert"
    assert file.headers["content-disposition"] == 'attachment; filename="hiro.crt"'
    assert client.get("/api/set-up-device-else").status_code == 401  # the opening is these two addresses, no more


def test_only_the_device_check_can_be_read_from_a_page_at_http(client: TestClient, names: FakeNames) -> None:
    names.on = True
    at_http = {"Origin": "http://hiro.local"}
    answer = client.get("/api/set-up-device", headers=at_http)
    assert answer.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in answer.headers  # never with somebody's sign-in
    _sign_in(client, "michel")
    for path in ("/api/https", "/api/set-up-device/certificate"):
        other = client.get(path, headers=at_http)
        assert other.status_code == 200 and "access-control-allow-origin" not in other.headers, path


def test_a_file_that_cant_be_read_or_a_core_still_starting_says_so(client: TestClient, names: FakeNames,
                                                                   monkeypatch) -> None:
    async def broken() -> bytes:
        raise HttpsCertificateError("Hiro's certificate can't be read.")

    monkeypatch.setattr(names, "device_certificate", broken)
    answer = client.get("/api/set-up-device/certificate")
    assert (answer.status_code, answer.json()["detail"]) == (503, "Hiro's certificate can't be read.")
    client.app.state.ctx.site_names = None
    answer = client.get("/api/set-up-device")
    assert answer.status_code == 503 and "starting" in answer.json()["detail"]
