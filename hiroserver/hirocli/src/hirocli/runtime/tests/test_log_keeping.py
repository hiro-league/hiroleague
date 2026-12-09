"""The server's keeper of its logs (runtime/log_keeping.py; Ground B, phase 4): the owner's words switch, applied at
start and on a save, and the folder brought within its limit."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from hiro_commons.logging_foundation import words
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.domain.preferences.models_logs import LogsPreferences
from hirocli.runtime import log_keeping
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime


@pytest.fixture(autouse=True)
def _restore():
    before = words.kept()
    yield
    words.keep(before)


class _Reactor:
    def __init__(self) -> None:
        self.handlers: dict[str, object] = {}

    def on_change(self, prefix, handler, *, key):
        self.handlers[prefix] = handler


def _ctx(tmp_path: Path, keep: bool) -> SimpleNamespace:
    prefs = WorkspacePreferences(logs=LogsPreferences(keep_conversation_text=keep, folder_limit_mb=50))
    return SimpleNamespace(preferences=WorkspacePreferencesRuntime(tmp_path, initial=prefs),
                           preference_reactor=_Reactor(), stop_event=asyncio.Event(), log_dir=tmp_path / "logs")


def test_start_applies_the_owners_choice_and_follows_saves(tmp_path: Path) -> None:
    async def run() -> None:
        ctx = _ctx(tmp_path, keep=False)
        words.keep(True)
        log_keeping.LogKeeping(ctx).start()
        assert words.kept() is False
        assert "logs" in ctx.preference_reactor.handlers
        ctx.stop_event.set()
        await asyncio.sleep(0)

    asyncio.run(run())


def test_the_folder_is_brought_within_its_limit(tmp_path: Path) -> None:
    folder = tmp_path / "logs"
    folder.mkdir()
    old = folder / "server-2026-11-01.jsonl"
    old.write_bytes(b"x" * (60 * 1024 * 1024))
    week_ago = time.time() - 7 * 86400
    os.utime(old, (week_ago, week_ago))
    limited = log_keeping.keep_within(folder, LogsPreferences(folder_limit_mb=50))
    assert old in limited.deleted and not old.exists()
    assert limited.over is False
