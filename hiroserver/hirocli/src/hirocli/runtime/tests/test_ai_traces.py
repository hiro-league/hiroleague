"""The AI traces to the owner's LangSmith account (runtime/ai_traces.py, services/langsmith.py): sent only when the
switch is on and there is a key, followed while the server runs, and never decided by the environment's variables."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from langsmith import run_trees
from langsmith.utils import tracing_is_enabled

from hiro_commons import switchboard
from hirocli.domain.credential_store import CredentialStore
from hirocli.domain.events import get_domain_event_bus
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.domain.preferences.models_logs import LogsPreferences
from hirocli.runtime import ai_traces
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.services import langsmith

KEY, NEW = "lsv2_made_up", "lsv2_another"


@pytest.fixture(autouse=True)
def place(monkeypatch: pytest.MonkeyPatch):
    """A live place: AI real, no key in the environment, the library's own switch as a stray variable leaves it."""
    monkeypatch.setattr(run_trees._context, "_GLOBAL_TRACING_ENABLED", None)
    monkeypatch.setattr(run_trees, "_CLIENT", None)
    for name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ai_traces.switchboard, "mode", lambda _system: switchboard.REAL)
    monkeypatch.setattr(ai_traces, "workspace_id_for_path", lambda _path: "ws-1")
    secrets: dict = {}
    monkeypatch.setattr(ai_traces, "CredentialStore", lambda path, wid: CredentialStore(path, wid, _test_secrets=secrets))
    yield secrets
    get_domain_event_bus().reset()


class _Reactor:
    def __init__(self) -> None:
        self.handlers: dict = {}

    def on_change(self, prefix, handler, *, key):
        self.handlers[prefix] = handler


def _ctx(path: Path, on: bool) -> SimpleNamespace:
    prefs = WorkspacePreferences(logs=LogsPreferences(langsmith=on))
    return SimpleNamespace(preferences=WorkspacePreferencesRuntime(path, initial=prefs), preference_reactor=_Reactor(),
                           workspace_path=path)


def _sent_with() -> str | None:
    return run_trees.get_cached_client().api_key if tracing_is_enabled() else None


async def _settled(want: str | None) -> None:
    for _ in range(100):
        if _sent_with() == want:
            return
        await asyncio.sleep(0.02)
    assert _sent_with() == want


def test_the_switch_and_the_key_are_followed_while_the_server_runs(tmp_path: Path, place: dict, caplog) -> None:
    async def run() -> None:
        get_domain_event_bus().attach_loop(asyncio.get_running_loop())
        ctx = _ctx(tmp_path, on=False)
        store = CredentialStore(tmp_path, "ws-1", _test_secrets=place)
        store.set_api_key(langsmith.PROVIDER_ID, KEY)
        await ai_traces.AiTraces(ctx).start()
        assert _sent_with() is None
        switched = ctx.preference_reactor.handlers["logs.langsmith"]

        # A task that runs from before the change (the scheduler, a channel) follows it too
        change, seen = asyncio.Event(), []

        async def long_running() -> None:
            await change.wait()
            seen.append(_sent_with())

        task = asyncio.create_task(long_running())
        await asyncio.sleep(0)
        ctx.preferences.update("logs.langsmith", True)
        await switched(tmp_path, {})
        change.set()
        await task
        assert seen == [KEY]

        store.set_api_key(langsmith.PROVIDER_ID, NEW)
        await _settled(NEW)
        store.remove(langsmith.PROVIDER_ID)
        await _settled(None)

    asyncio.run(run())
    said = [r.getMessage() for r in caplog.records if "AI traces" in r.getMessage()]
    assert [s.rsplit("AI traces ", 1)[1] for s in said] == ["on", "on, with a new key", "off"]
    assert KEY not in caplog.text and NEW not in caplog.text


def test_the_environments_switch_decides_nothing_and_its_key_is_used(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGCHAIN_API_KEY", KEY)
    asyncio.run(ai_traces.AiTraces(_ctx(tmp_path, on=False)).start())
    assert _sent_with() is None
    asyncio.run(ai_traces.AiTraces(_ctx(tmp_path, on=True)).start())
    assert _sent_with() == KEY


def test_on_with_no_key_sends_nothing(tmp_path: Path) -> None:
    asyncio.run(ai_traces.AiTraces(_ctx(tmp_path, on=True)).start())
    assert _sent_with() is None


@pytest.mark.parametrize("mode", [switchboard.FAKE, switchboard.OFF])
def test_a_test_environment_without_real_ai_sends_nothing(tmp_path: Path, monkeypatch, mode: str) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    monkeypatch.setattr(ai_traces.switchboard, "mode", lambda _system: mode)
    asyncio.run(ai_traces.AiTraces(_ctx(tmp_path, on=True)).start())
    assert _sent_with() is None


def test_a_library_that_fails_is_logged_and_hiro_starts(tmp_path: Path, monkeypatch, caplog) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    real = langsmith.send

    def fails(key):
        if key:
            raise RuntimeError("no client")
        real(key)

    monkeypatch.setattr(ai_traces.langsmith, "send", fails)
    asyncio.run(ai_traces.AiTraces(_ctx(tmp_path, on=True)).start())
    (line,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "couldn't be switched" in line.getMessage() and KEY not in caplog.text
