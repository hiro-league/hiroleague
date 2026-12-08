"""The knowledge stack at the server's start (Ground B): built only while the knowledge feature is shown in the
feature ledger, and then off the loop. It was built on the loop at every start, hidden or not (13 to 23 s on a slow
Windows 11), and a fresh install gave up waiting for the front door behind it."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from typing import Any

import pytest

from hirocli.runtime import knowledge_manager, server_process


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
