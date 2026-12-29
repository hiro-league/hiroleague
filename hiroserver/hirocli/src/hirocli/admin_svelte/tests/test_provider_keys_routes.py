"""The Providers page's keys: checked before they are kept, replaced only by one that isn't refused, checked again on
request, and the ones the server's environment holds added only when picked. Against a fake provider."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hiro_commons import switchboard

from hirocli.admin.features.providers import service
from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import providers as route
from hirocli.domain import credential_store
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.services.setup import key_check
from hirocli.tools import provider as tools

GOOD, OTHER, BAD = "good-key", "good-key-2", "bad-key"


class House:
    def __init__(self, path: Path, secrets: dict[tuple[str, str], str], client: TestClient) -> None:
        self.path, self.secrets, self.client = path, secrets, client
        self.down = False
        self.asked = 0

    @property
    def store(self) -> CredentialStore:
        return CredentialStore(self.path, "wid", _test_secrets=self.secrets)

    def row(self, provider_id: str) -> dict:
        return next((r for r in self.client.get("/api/providers").json() if r["provider_id"] == provider_id), {})

    def add(self, key: str, provider_id: str = "openai", **more: object) -> dict:
        return self.client.post("/api/providers", json={"provider_id": provider_id, "api_key": key, **more}).json()


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> House:
    secrets: dict[tuple[str, str], str] = {}
    entry = SimpleNamespace(id="wid", path=str(tmp_path), name="ws")
    for module in (tools, service, route):
        monkeypatch.setattr(module, "resolve_workspace", lambda _w: (entry, None))
    for module in (tools, service):
        monkeypatch.setattr(module, "CredentialStore", lambda p, w: CredentialStore(p, w, _test_secrets=secrets))
    board = switchboard.Switchboard(live=True)
    monkeypatch.setattr(switchboard, "_board", board)
    monkeypatch.setattr(credential_store.switchboard, "for_workspace", lambda _p: board)
    for prov in get_model_catalog().key_holders():
        for name in (*prov.credential_env_keys, *prov.account_env_keys):
            monkeypatch.delenv(name, raising=False)
    app = FastAPI()
    app.include_router(route.providers_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: "wid"
    made = House(tmp_path, secrets, TestClient(app))

    def get(url: str, headers: dict[str, str]) -> httpx.Response:
        made.asked += 1
        if made.down:
            raise httpx.ConnectError("no route")
        return httpx.Response(401 if any(BAD in v for v in headers.values()) else 200)

    monkeypatch.setattr(key_check, "_get", get)
    return made


def test_a_key_that_works_is_kept_and_says_so(house: House) -> None:
    kept = house.add(GOOD)
    assert (kept["stored"], kept["key"]) == (True, "works") and GOOD not in str(kept)
    row = house.row("openai")
    assert row["key_status"] == "works" and row["key_checked_at"]


def test_the_list_shows_only_how_a_key_ends(house: House) -> None:
    house.add("made-up-long-key-9876")
    row = house.row("openai")
    assert row["key_ending"] == "9876" and "made-up" not in str(row)
    house.add(GOOD)  # too short to show four of
    assert house.row("openai")["key_ending"] == ""


def test_a_refused_key_is_not_kept_and_the_old_one_stays(house: House) -> None:
    house.add(GOOD)
    refused = house.add(BAD)
    assert (refused["stored"], refused["key"]) == (False, "refused") and "refused this key" in refused["words"]
    assert house.store.get_api_key("openai") == GOOD and house.row("openai")["key_status"] == "works"
    assert house.add(BAD, "deepseek")["stored"] is False and house.row("deepseek") == {}


def test_replacing_a_key_keeps_the_account_id_it_has(house: House) -> None:
    missing = house.client.post("/api/providers", json={"provider_id": "cloudflare", "api_key": GOOD})
    assert missing.status_code == 400 and "account ID" in missing.json()["detail"]
    house.add(GOOD, "cloudflare", account_id="acc-1")
    assert house.add(OTHER, "cloudflare")["stored"]
    assert (house.store.get_api_key("cloudflare"), house.store.get_account_id("cloudflare")) == (OTHER, "acc-1")


def test_a_provider_that_cannot_be_asked_keeps_nothing_until_the_person_says_so(house: House) -> None:
    house.down = True
    unclear = house.add(GOOD)
    assert (unclear["stored"], unclear["key"]) == (False, "unclear") and house.row("openai") == {}
    assert house.add(GOOD, check=False)["stored"]
    assert house.row("openai")["key_status"] == "saved"


def test_checking_a_saved_key_again(house: House) -> None:
    house.add(BAD, check=False)
    assert house.client.post("/api/providers/openai/check-key").json()["key"] == "refused"
    assert house.row("openai")["key_status"] == "refused"
    house.add(GOOD, check=False)
    assert house.row("openai")["key_status"] == "saved"  # what was said of the old key is no word on the new one
    assert house.client.post("/api/providers/openai/check-key").json()["key"] == "works"
    house.down = True
    assert house.client.post("/api/providers/openai/check-key").json()["key"] == "unclear"
    assert house.row("openai")["key_status"] == "works"  # not reached: what it said last still stands
    assert house.client.post("/api/providers/voyage/check-key").status_code == 400  # no key kept for it


def test_the_environments_keys_are_shown_without_their_value_and_added_only_when_picked(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    house.add(GOOD)
    monkeypatch.setenv("OPENAI_API_KEY", OTHER)
    monkeypatch.setenv("VOYAGE_API_KEY", OTHER)
    monkeypatch.setenv("DEEPSEEK_API_KEY", BAD)
    monkeypatch.setenv("COHERE_API_KEY", OTHER)
    listed = house.client.get("/api/providers/env-keys")
    assert [(f["provider_id"], f["env"]) for f in listed.json()] == [
        ("cohere", "COHERE_API_KEY"), ("deepseek", "DEEPSEEK_API_KEY"), ("voyage", "VOYAGE_API_KEY")]
    assert OTHER not in listed.text and BAD not in listed.text
    assert house.row("cohere") == {}  # listing adds nothing

    done = house.client.post("/api/providers/env-keys", json={"provider_ids": ["voyage", "deepseek", "openai"]}).json()
    assert [(r["provider_id"], r["stored"], r["key"]) for r in done] == [
        ("voyage", True, "works"), ("deepseek", False, "refused"), ("openai", False, "unchecked")]
    assert house.store.get_api_key("openai") == GOOD  # a connected provider's key is never replaced
    assert house.row("cohere") == {} and house.row("deepseek") == {}


def test_a_test_environment_with_fake_ai_says_why_it_lists_no_keys(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = switchboard.Switchboard(live=False, place="env9", modes={"ai": "fake"})
    monkeypatch.setattr(credential_store.switchboard, "for_workspace", lambda _p: fake)
    answer = house.client.get("/api/providers/env-keys")
    assert answer.status_code == 400 and "AI is fake in env9" in answer.json()["detail"]
