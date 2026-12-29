"""The People page's photo routes: a photo set in the person's box, served to the page, and taken away."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import people as route
from hirocli.domain.people import add_person
from hirocli.tools import people as tools


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str]:
    add_person(tmp_path, name="Sam", role_id="owner")
    mia = add_person(tmp_path, name="Mia", role_id="kid").person_id
    monkeypatch.setattr(tools, "_resolve_path", lambda _w: tmp_path)
    monkeypatch.setattr(route, "resolve_workspace", lambda _w: (SimpleNamespace(path=str(tmp_path)), None))
    app = FastAPI()
    app.include_router(route.people_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: None
    return TestClient(app), mia


def _data_url() -> str:
    out = io.BytesIO()
    Image.new("RGB", (40, 40), (10, 200, 10)).save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def _photos(client: TestClient) -> dict[str, str]:
    return {p["name"]: p["photo"] for p in client.get("/api/people").json()["people"]}


def test_a_photo_is_set_served_and_taken_away(house: tuple[TestClient, str]) -> None:
    client, mia = house
    assert _photos(client) == {"Sam": "", "Mia": ""}
    assert client.get(f"/api/people/{mia}/photo").status_code == 404
    saved = client.put(f"/api/people/{mia}/photo", json={"data_url": _data_url()})
    version = saved.json()["person"]["photo"]
    assert version and _photos(client) == {"Sam": "", "Mia": version}
    served = client.get(f"/api/people/{mia}/photo", params={"v": version})
    assert (served.status_code, served.headers["content-type"]) == (200, "image/webp")
    assert client.delete(f"/api/people/{mia}/photo").json()["person"]["photo"] == ""
    assert _photos(client)["Mia"] == ""


@pytest.mark.parametrize("data_url", ["data:image/png;base64,bm90IGEgcGljdHVyZQ==", "http://elsewhere/p.png"])
def test_what_is_no_photo_is_refused_in_words(house: tuple[TestClient, str], data_url: str) -> None:
    client, mia = house
    answer = client.put(f"/api/people/{mia}/photo", json={"data_url": data_url})
    assert answer.status_code == 400 and "photo" in answer.json()["detail"].lower()
