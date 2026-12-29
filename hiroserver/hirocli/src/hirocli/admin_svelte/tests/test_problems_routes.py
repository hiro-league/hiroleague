"""The admin's problem routes: the bar's, the chat page's and the dashboard card's (admin_svelte/routes/problems.py)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from hirocli.admin.shared.result import Result
from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import problems
from hirocli.domain.config import ChannelLink
from hirocli.runtime.part_health import PartHealth

SINCE = "2026-12-21T22:15:00Z"


def _client(ctx: Any) -> TestClient:
    app = FastAPI()
    app.state.ctx = ctx

    @app.middleware("http")
    async def signed_in(request: Request, call_next: Any) -> Any:
        request.state.admin_person = SimpleNamespace(person_id="p1")
        return await call_next(request)

    app.dependency_overrides[_own_workspace_id] = lambda: "w"
    app.include_router(problems.problems_router)
    return TestClient(app)


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    down = {"whatsapp": ChannelLink(seen_at=SINCE, down_since=SINCE, why="Update Hiro.")}
    monkeypatch.setattr(problems.ExtensionService, "list_extensions", lambda self, w: Result.success([]))
    return SimpleNamespace(part_health=PartHealth(tmp_path), extension_manager=None,
                           channel_links=SimpleNamespace(down=down.get, all_down=lambda: down))


def test_the_bar_and_the_card_never_say_the_same(ctx: Any) -> None:
    client = _client(ctx)
    ctx.part_health.stopped("site names", reason="it ended with an error")
    assert client.get("/problems/critical").json() == {"problems": [{
        "id": "part:whatsapp", "title": "WhatsApp is down", "fix": "Update Hiro.", "since": SINCE,
        "source": "Hiro Core", "tone": "error", "path": "/extensions?settings=whatsapp", "app": ""}]}
    assert [p["id"] for p in client.get("/problems").json()["problems"]] == ["part:site names"]
    # The chat page sits under the bar: it says only what the bar doesn't
    assert [p["id"] for p in client.get("/problems/hiro").json()["problems"]] == ["part:site names"]


def test_what_cannot_be_read_is_said_never_nothing_wrong(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(problems.ExtensionService, "list_extensions", lambda self, w: Result.failure("The list is broken."))
    answer = _client(ctx).get("/problems")
    assert answer.status_code >= 400 and answer.json() == {"detail": "The list is broken."}
    assert _client(None).get("/problems/critical").status_code == 503
    assert _client(None).get("/problems/hiro").status_code == 503
