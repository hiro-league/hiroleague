"""``GET /preferences/hiro-skills`` (the harness plan, phase 1): every skill Hiro has, its text to read and its switch, the
ones switched off too."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import preferences as route
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.services.skills import registry


def test_every_skill_with_its_text_and_its_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prefs = WorkspacePreferencesRuntime(tmp_path)
    monkeypatch.setattr(route, "_preferences_runtime", lambda _request, _wid: prefs)
    app = FastAPI()
    app.include_router(route.preferences_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: "ws-1"
    client = TestClient(app)
    [about, media] = client.get("/api/preferences/hiro-skills").json()
    [shipped, _media] = registry.load(tmp_path)
    assert about == {"id": "about_you", "name": "About you", "when": shipped.when, "text": shipped.text, "on": True}
    assert (media["id"], media["name"], media["on"]) == ("media", "Media", True)
    prefs.update_many({"chat.skills_off": ["about_you"]})
    assert [(s["id"], s["on"]) for s in client.get("/api/preferences/hiro-skills").json()] == [
        ("about_you", False), ("media", True)]
