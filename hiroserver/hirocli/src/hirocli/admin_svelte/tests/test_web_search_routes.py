"""Settings → Skills and tools: the web search's own key (Hiro Harness, "The web"). It is optional; an answer says whether
there is one and never the key; whoever may not open Settings neither reads nor changes it; and it counts among no AI
provider."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import keyring
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte import deps
from hirocli.admin_svelte.route_rules import require_rule
from hirocli.admin_svelte.routes import auth as auth_routes
from hirocli.admin_svelte.routes import web_search as web_search_routes
from hirocli.admin_svelte.routes.auth import RequireSignIn, auth_router
from hirocli.admin_svelte.routes.web_search import web_search_router
from hirocli.domain.admin_sign_in import give_sign_in
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.people import add_person
from hirocli.services.web import search
from hirocli.tools import provider as provider_tools

KEY = "tvly-a-secret"


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], str]:
    """The computer's password store, in memory."""
    secrets: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: secrets.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: secrets.get((s, u)))
    monkeypatch.setattr(keyring, "delete_password", lambda s, u: secrets.pop((s, u)))
    return secrets


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: dict[tuple[str, str], str]) -> TestClient:
    auth_routes._failures.clear()
    entry = SimpleNamespace(id="ws-web", path=str(tmp_path), name="web")
    for module in (web_search_routes, provider_tools):
        monkeypatch.setattr(module, "resolve_workspace", lambda _id: (entry, False))
    monkeypatch.setattr(deps, "_hosting_workspace_id", lambda: "ws-web")
    for name, role in (("Michel", "owner"), ("Mark", "kid")):
        person = add_person(tmp_path, name=name, role_id=role)
        give_sign_in(tmp_path, person.person_id, sign_in=name.lower(), password="correct horse")
    app = FastAPI()
    app.state.ctx = SimpleNamespace(workspace_path=tmp_path, config=SimpleNamespace(admin_port=18083))
    app.add_middleware(RequireSignIn, ctx=app.state.ctx)
    api = APIRouter(prefix="/api", dependencies=[Depends(require_rule)])  # as admin_svelte/api.py
    api.include_router(auth_router)
    api.include_router(web_search_router)
    app.include_router(api)
    return TestClient(app)


def _sign_in(client: TestClient, name: str) -> None:
    assert client.post("/api/auth/sign-in", json={"sign_in": name, "password": "correct horse"}).status_code == 200


def test_the_key_is_kept_replaced_and_removed_and_never_sent_back(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hirocli.tools import rights

    monkeypatch.setattr(rights, "workspace_id_of", lambda _path: "ws-web")
    _sign_in(client, "michel")
    assert client.get("/api/web-search").json() == {"kept": False}
    assert [s.name for s in search.services(tmp_path, kid=False)][0] == "Parallel"
    saved = client.post("/api/web-search", json={"api_key": f"  {KEY} "})
    assert saved.json() == client.get("/api/web-search").json() == {"kept": True} and KEY not in saved.text
    store = CredentialStore(tmp_path, "ws-web")
    assert store.get_api_key("tavily") == KEY
    assert [s.name for s in search.services(tmp_path, kid=False)][:2] == ["Tavily", "Parallel"]
    # A kid's search uses the same key, and never the service with no adult filter
    assert [s.name for s in search.services(tmp_path, kid=True)] == ["Tavily", "The search sites (ddgs)"]
    assert store.list_configured() == []  # no AI provider
    assert client.post("/api/web-search", json={"api_key": "another"}).json() == {"kept": True}
    assert CredentialStore(tmp_path, "ws-web").get_api_key("tavily") == "another"
    assert client.delete("/api/web-search").json() == {"kept": False}
    assert client.delete("/api/web-search").json() == {"kept": False}  # nothing left to remove
    assert CredentialStore(tmp_path, "ws-web").get_api_key("tavily") is None


def test_no_key_typed_or_no_password_store_says_so_in_words(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    _sign_in(client, "michel")
    assert client.post("/api/web-search", json={"api_key": "  "}).json()["detail"] == "Type the key first."

    def refuses(*_: str) -> None:
        raise keyring.errors.NoKeyringError("no backend")

    monkeypatch.setattr(keyring, "set_password", refuses)
    answer = client.post("/api/web-search", json={"api_key": KEY})
    assert answer.status_code == 503 and "couldn't keep the key" in answer.json()["detail"]
    assert "no backend" not in answer.text and KEY not in caplog.text
    assert client.get("/api/web-search").json() == {"kept": False}


@pytest.mark.parametrize("who", ["", "mark"])
def test_nobody_without_the_settings_right_reads_or_changes_it(client: TestClient, kept: dict, who: str) -> None:
    if who:
        _sign_in(client, who)
    for method, body in (("GET", None), ("POST", {"api_key": KEY}), ("DELETE", None)):
        assert client.request(method, "/api/web-search", json=body).status_code == (403 if who else 401), method
    assert kept == {}


def test_the_web_search_provider_is_listed_with_no_ai_provider() -> None:
    catalog = get_model_catalog()
    assert catalog.get_provider("tavily") is not None
    assert "tavily" in {p.id for p in catalog.key_holders()} and "tavily" not in {p.id for p in catalog.list_providers()}
