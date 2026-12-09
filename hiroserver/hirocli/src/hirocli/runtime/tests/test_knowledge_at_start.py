"""The knowledge stack at the server's start (Ground B): built only while the knowledge feature is shown in the
feature ledger, and then off the loop. It was built on the loop at every start, hidden or not (13 to 23 s on a slow
Windows 11), and a fresh install gave up waiting for the front door behind it."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.timestamps import utc_now

from hirocli.domain import wake_ups
from hirocli.domain.data_store import ensure_data_db
from hirocli.runtime import knowledge_manager, server_process
from hirocli.runtime.scheduler import Scheduler
from hirocli.services.knowledge.service import DOWNLOAD_PART, IMPORT_PART


class _Built:
    """A stand-in KnowledgeManager: says which thread built it."""

    def __init__(self, ctx: Any, *, credential_store: Any = None) -> None:
        self.ctx = ctx
        self.credential_store = credential_store
        self.thread = threading.get_ident()


def test_a_hidden_knowledge_feature_builds_no_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_process, "feature_active", lambda feature: feature != "knowledge")

    def refused(*_args: Any, **_kw: Any) -> None:
        raise AssertionError("the knowledge stack was built while the feature is hidden")

    monkeypatch.setattr(knowledge_manager, "KnowledgeManager", refused)
    assert asyncio.run(server_process._knowledge_manager(SimpleNamespace(), None)) is None


def test_a_shown_knowledge_feature_builds_its_stack_off_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_process, "feature_active", lambda feature: True)
    monkeypatch.setattr(knowledge_manager, "KnowledgeManager", _Built)
    ctx, store = SimpleNamespace(), object()

    async def go() -> tuple[_Built, int]:
        return await server_process._knowledge_manager(ctx, store), threading.get_ident()

    built, loop_thread = asyncio.run(go())
    assert (built.ctx, built.credential_store) == (ctx, store)
    assert built.thread != loop_thread


async def _until(done: Callable[[], bool], timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not done():
        if loop.time() >= deadline:
            return
        await asyncio.sleep(0.02)


def test_a_hidden_knowledge_feature_starts_with_its_jobs_left_on_the_table(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The lab's start crash (Ground B): with knowledge hidden, the default, its jobs were registered on a stack that
    isn't built, and every start stopped. Hidden, nothing registers, and an import already on the table stays for
    when knowledge is shown again."""
    caplog.set_level(logging.INFO, logger="SCHEDULER")
    monkeypatch.setattr(server_process, "feature_active", lambda feature: feature != "knowledge")
    ensure_data_db(tmp_path)
    wake_ups.set_job(tmp_path, IMPORT_PART, "cut-1", utc_now() - timedelta(seconds=5))

    async def go() -> Scheduler:
        stop = asyncio.Event()
        scheduler = Scheduler(tmp_path, stop, started=utc_now() + timedelta(seconds=2))
        server_process._register_knowledge_jobs(scheduler, await server_process._knowledge_manager(SimpleNamespace(),
                                                                                                  None))
        running = asyncio.create_task(scheduler.run())
        await _until(lambda: "no part answers" in caplog.text)
        stop.set()
        await asyncio.wait_for(running, 5)
        return scheduler

    scheduler = asyncio.run(go())
    assert scheduler.registration(IMPORT_PART) is None and scheduler.registration(DOWNLOAD_PART) is None
    assert "no part answers" in caplog.text
    assert wake_ups.get(tmp_path, IMPORT_PART, "cut-1") is not None


def test_a_shown_knowledge_feature_registers_its_imports_and_downloads(tmp_path: Path) -> None:
    built = SimpleNamespace(run_import=lambda _run: None, run_download=lambda _run: None)
    scheduler = Scheduler(tmp_path, asyncio.Event())
    server_process._register_knowledge_jobs(scheduler, built)
    imports, downloads = scheduler.registration(IMPORT_PART), scheduler.registration(DOWNLOAD_PART)
    assert imports is not None and imports.handler is built.run_import and imports.may_run_again
    assert downloads is not None and downloads.handler is built.run_download
