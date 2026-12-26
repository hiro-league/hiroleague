"""The voice hints in Settings: what to pick from, and what the picked model would get, unsaved edits included."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import preferences as route
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    prefs = WorkspacePreferencesRuntime(tmp_path)
    monkeypatch.setattr(route, "_preferences_runtime", lambda _request, _wid: prefs)
    app = FastAPI()
    app.include_router(route.preferences_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: "ws-1"
    return TestClient(app)


def test_the_choices(client: TestClient) -> None:
    choices = client.get("/api/preferences/voice-hints").json()
    assert choices == {"names": ["Hiro"]}
    assert {"code": "ar-EG", "name": "Arabic (Egypt)"} in client.get("/api/preferences/speech-languages").json()


def test_what_is_sent_follows_the_draft_and_the_model(client: TestClient) -> None:
    draft = {"languages": ["en-US"], "names_off": [], "words": ["Frigate"], "free_text": "Kitchen talk."}

    def sent(model: str | None) -> dict:
        return client.post("/api/preferences/voice-hints/sent", json={**draft, "model": model}).json()

    assert sent("google:gemini-transcribe-1") == {
        "model": "Gemini Transcribe 1",
        "fields": [{"name": "language_codes", "value": ["en-US"]}, {"name": "custom_vocabulary", "value": ["Hiro", "Frigate"]}],
        "not_sent": ["Free text is not sent: Gemini Transcribe 1 takes none."],
    }
    assert [f["name"] for f in sent("openai:gpt-transcribe")["fields"]] == ["languages", "keywords", "prompt"]
    for no_speech_model in (None, "openai:nothing", "anthropic:claude-sonnet-5-6"):
        assert sent(no_speech_model) == {"model": "", "fields": [], "not_sent": []}
