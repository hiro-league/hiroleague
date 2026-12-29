"""Settings → General → Logs: the AI traces to LangSmith (routes/langsmith.py). The key is saved once LangSmith accepts
it and never sent back; without one the switch doesn't turn on; and only whoever may open Settings reads or changes it."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import keyring
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte import deps
from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes import langsmith as routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.people import add_person
from hirocli.domain.preferences import load_preferences
from hirocli.services.setup import key_check
from hirocli.tools import provider as provider_tools

KEY = "lsv2_made_up"


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """A stand-in for LangSmith, which accepts KEY alone; and the computer's password store, in memory."""
    calls: list[tuple[str, str]] = []

    def answer(url: str, headers: dict[str, str]) -> httpx.Response:
        calls.append((url, headers["x-api-key"]))
        return httpx.Response(200 if headers["x-api-key"] == KEY else 403)

    monkeypatch.setattr(key_check, "_get", answer)
    secrets: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: secrets.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: secrets.get((s, u)))
    monkeypatch.setattr(keyring, "delete_password", lambda s, u: secrets.pop((s, u)))
    return calls


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asked: list) -> TestClient:
    auth_routes._failures.clear()
    for name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    entry = SimpleNamespace(id="ws-ls", path=str(tmp_path), name="ls")
    for module in (routes, provider_tools):
        monkeypatch.setattr(module, "resolve_workspace", lambda _id: (entry, False))
    monkeypatch.setattr(deps, "_hosting_workspace_id", lambda: "ws-ls")
    for name, role in (("Michel", "owner"), ("Mark", "kid")):
        person = add_person(tmp_path, name=name, role_id=role)
        give_sign_in(tmp_path, person.person_id, sign_in=name.lower(), password="correct horse")
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=tmp_path, config=SimpleNamespace(admin_port=18083))
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)
    api.include_router(routes.langsmith_router)
    app.include_router(api)
    return TestClient(app)


def _sign_in(client: TestClient, name: str) -> None:
    assert client.post("/api/auth/sign-in", json={"sign_in": name, "password": "correct horse"}).status_code == 200


def test_a_key_then_the_switch_then_off_keeps_the_key_and_removing_it_turns_it_off(
    client: TestClient, tmp_path: Path, asked: list, caplog,
) -> None:
    _sign_in(client, "michel")
    assert client.get("/api/langsmith").json() == {"on": False, "kept": False}
    saved = client.post("/api/langsmith/key", json={"api_key": f"  {KEY} "})
    assert saved.json() == {"on": False, "kept": True} and KEY not in saved.text
    ((url, sent),) = asked
    assert sent == KEY and KEY not in url
    assert client.post("/api/langsmith", json={"on": True}).json() == {"on": True, "kept": True}
    assert load_preferences(tmp_path).logs.langsmith is True
    assert client.post("/api/langsmith", json={"on": False}).json() == {"on": False, "kept": True}
    client.post("/api/langsmith", json={"on": True})
    assert client.delete("/api/langsmith/key").json() == {"on": False, "kept": False}
    assert load_preferences(tmp_path).logs.langsmith is False
    assert KEY not in caplog.text


def test_what_is_missing_or_wrong_is_said_in_words_and_changes_nothing(client: TestClient, tmp_path: Path) -> None:
    _sign_in(client, "michel")
    for path, body in (("/api/langsmith", {"on": True}), ("/api/langsmith/key", {"api_key": "  "})):
        answer = client.post(path, json=body)
        assert (answer.status_code, answer.json()["detail"]) == (400, "Paste your LangSmith key first.")
    refused = client.post("/api/langsmith/key", json={"api_key": "lsv2_wrong"})
    assert refused.status_code == 400 and refused.json()["detail"].startswith("LangSmith refused this key.")
    assert client.get("/api/langsmith").json() == {"on": False, "kept": False}


def test_a_key_that_could_not_be_kept_says_so(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses(*_: str) -> None:
        raise keyring.errors.NoKeyringError("no backend")

    _sign_in(client, "michel")
    monkeypatch.setattr(keyring, "set_password", refuses)
    answer = client.post("/api/langsmith/key", json={"api_key": KEY})
    assert answer.status_code == 503 and "couldn't keep the key" in answer.json()["detail"]


def test_a_key_of_the_computers_own_environment_is_used_and_said_when_it_cannot_be_removed(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANGCHAIN_API_KEY", KEY)
    _sign_in(client, "michel")
    assert client.post("/api/langsmith", json={"on": True}).json() == {"on": True, "kept": True}
    answer = client.delete("/api/langsmith/key")
    assert answer.status_code == 409 and "Sending is off" in answer.json()["detail"]
    assert load_preferences(tmp_path).logs.langsmith is False


@pytest.mark.parametrize("who", ["", "mark"])
def test_nobody_without_the_settings_right_reads_or_changes_it(client: TestClient, tmp_path: Path, who: str) -> None:
    if who:
        _sign_in(client, who)
    for method, path, body in (("GET", "", None), ("POST", "", {"on": True}), ("POST", "/key", {"api_key": KEY}),
                               ("DELETE", "/key", None)):
        assert client.request(method, f"/api/langsmith{path}", json=body).status_code == (403 if who else 401), method
    assert CredentialStore(tmp_path, "ws-ls").get_api_key("langsmith") is None


def test_langsmith_is_listed_with_no_ai_provider() -> None:
    catalog = get_model_catalog()
    assert "langsmith" in {p.id for p in catalog.key_holders()}
    assert "langsmith" not in {p.id for p in catalog.list_providers()}
