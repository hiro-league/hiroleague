"""`hiro knowledge` beside a running core: its tools run in the core (Qdrant's local store admits one process), an
ingest starts there and is followed through the job's status, and the store's lock is said in words.

Before: each command opened the store itself, which failed while the core held it, and the port's 120 s would have
cut a long ingest off."""

from __future__ import annotations

from pathlib import Path

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from hiro_memory.knowledge.models import KnowledgeJobResult
from hiro_memory.knowledge.vector_store import KnowledgeStoreBusy, KnowledgeVectorStore
from hirocli.commands import knowledge as knowledge_cmd
from hirocli.domain.workspace_server_client import Ran


def _group() -> typer.Typer:
    group = typer.Typer()
    knowledge_cmd.register(group, Console())
    return group


def test_an_ingest_starts_in_the_core_and_follows_its_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: dict = {}
    asked: list[str] = []
    answers = iter(["running", "completed"])

    def run_tool(tool, **params):
        started.update(params, tool=tool.name)
        return KnowledgeJobResult(job_id="j1", status="running", totals={"requested": 1})

    def run_tool_where(tool, **params):
        asked.append(tool.name)
        return Ran(KnowledgeJobResult(job_id="j1", status=next(answers), totals={"ingested": 1}), live=True)

    monkeypatch.setattr(knowledge_cmd, "run_tool", run_tool)
    monkeypatch.setattr(knowledge_cmd, "run_tool_where", run_tool_where)
    monkeypatch.setattr(knowledge_cmd, "_POLL_S", 0)
    note = tmp_path / "note.md"
    note.write_text("# a note", encoding="utf-8")
    out = CliRunner().invoke(_group(), ["ingest", str(note)])
    assert out.exit_code == 0, out.output
    assert started["tool"] == "knowledge_ingest" and started["wait"] is False
    assert started["paths"] == [str(note.resolve())]  # the core's own folder isn't this terminal's
    assert asked == ["knowledge_job_status", "knowledge_job_status"]
    assert "completed" in out.output and "ingested=1" in out.output


def test_a_core_that_stops_mid_ingest_is_said(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(knowledge_cmd, "run_tool", lambda tool, **p: KnowledgeJobResult(job_id="j1", status="running",
                                                                                         totals={}))
    monkeypatch.setattr(knowledge_cmd, "run_tool_where", lambda tool, **p: Ran(
        KnowledgeJobResult(job_id="j1", status="running", totals={}), live=False))
    monkeypatch.setattr(knowledge_cmd, "_POLL_S", 0)
    out = CliRunner().invoke(_group(), ["ingest", str(tmp_path / "a.md")])
    assert out.exit_code == 1 and "Hiro stopped while ingesting" in out.output


def test_the_stores_lock_is_said_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hiro_memory.knowledge import vector_store

    def held(*_a, **_k):
        raise RuntimeError(f"Storage folder {tmp_path} is already accessed by another instance of Qdrant client.")

    monkeypatch.setattr(vector_store, "QdrantClient", held)
    with pytest.raises(KnowledgeStoreBusy, match="open in another Hiro process"):
        _ = KnowledgeVectorStore(tmp_path, embedder=None).qdrant  # type: ignore[arg-type]

    def busy(tool, **params):
        raise KnowledgeStoreBusy("The knowledge store is open in another Hiro process.")

    monkeypatch.setattr(knowledge_cmd, "run_tool", busy)
    out = CliRunner().invoke(_group(), ["documents"])
    assert out.exit_code == 1 and "open in another Hiro process" in out.output
