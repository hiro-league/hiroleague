"""Knowledge's work on the job table (Ground B phase 10).

- An import the core runs is held as a job while it runs; one a stop cut off is resumed by its job, skipping the
  files already ready, and the start's recovery leaves it running instead of failing it.
- A local model's download the owner asks for is a job the runner runs: done when the model is there, failed (and
  tried again) when its process fails, gone when the owner cancels it.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_now

from hirocli.domain import held_jobs, wake_ups
from hirocli.domain.data_store import data_db_path
from hirocli.runtime.scheduler import JobFailed, JobRun
from hirocli.services.knowledge import reranker_registry
from hirocli.services.knowledge import service as knowledge_service
from hirocli.services.knowledge.live_registry import maybe_recover_abandoned_work
from hirocli.services.knowledge.service import DOWNLOAD_PART, IMPORT_PART, KnowledgeService
from hirocli.services.knowledge.test_service import FakeEmbedder, FakeSparseEmbedder

MODEL = "local:ms-marco-multibert-l-12"


def _service(workspace: Path) -> KnowledgeService:
    return KnowledgeService(workspace, embedder=FakeEmbedder(), sparse_embedder=FakeSparseEmbedder())


def _runs(workspace: Path, part: str) -> list[str]:
    with opened(data_db_path(workspace)) as conn:
        return [r[0] for r in conn.execute("SELECT outcome FROM wake_up_runs WHERE part = ? ORDER BY id", (part,))]


def _notes(tmp_path: Path, *names: str) -> list[Path]:
    docs = tmp_path / "docs"
    docs.mkdir(exist_ok=True)
    paths = []
    for name in names:
        path = docs / f"{name}.md"
        path.write_text(f"# {name}\n\nSome words about {name} for the knowledge base.\n", encoding="utf-8")
        paths.append(path)
    return paths


@pytest.mark.asyncio
async def test_an_import_is_held_as_a_job_while_it_runs(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    [note] = _notes(tmp_path, "tea")
    service = _service(workspace)
    try:
        job = await service.start_ingest([str(note)])
        held = wake_ups.get(workspace, IMPORT_PART, job.job_id)
        assert held is not None and held.running_since is not None  # running, never started by the runner
        await service._tasks[job.job_id]
    finally:
        await service.close()
    assert wake_ups.get(workspace, IMPORT_PART, job.job_id) is None and _runs(workspace, IMPORT_PART) == ["done"]


@pytest.mark.asyncio
async def test_an_import_a_stop_cut_off_is_resumed_skipping_the_files_already_ready(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    ready, waiting = _notes(tmp_path, "ready", "waiting")
    service = _service(workspace)
    try:
        await service.ingest_and_wait([str(ready)])
        # An import of both, cut off by a stop after its first file: its record says running, its job is held
        params = {"paths": [str(ready.resolve()), str(waiting.resolve())], "force_reingest": True}
        service._insert_job("cut-1", "running", {"requested": 2}, {}, params)
        held_jobs.hold(workspace, IMPORT_PART, "cut-1", what="Import 2 file(s) into knowledge")
    finally:
        await service.close()

    maybe_recover_abandoned_work(workspace)  # the start's recovery: the core's own import is left to its job
    resumed = _service(workspace)
    try:
        assert resumed.catalog.job_row("cut-1")["status"] == "running"
        await resumed.run_import(JobRun(workspace, wake_ups.get(workspace, IMPORT_PART, "cut-1")))
        row = await resumed.job_status("cut-1")
    finally:
        await resumed.close()
    assert row.status == "completed"
    assert (row.totals["skipped"], row.totals["ingested"]) == (1, 1)  # resumed without forcing: the ready one kept


def test_the_recovery_still_fails_another_processs_abandoned_import(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    service = _service(workspace)
    service._insert_job("other", "running", {"requested": 1}, {}, {"paths": []})
    asyncio.run(service.close())
    with sqlite3.connect(service.db_path) as con:  # a process long gone owned it
        con.execute("UPDATE knowledge_ingestion_jobs SET owner_token = 'x:999999:dead' WHERE id = 'other'")
    maybe_recover_abandoned_work(workspace)
    with sqlite3.connect(service.db_path) as con:
        assert con.execute("SELECT status FROM knowledge_ingestion_jobs WHERE id = 'other'").fetchone()[0] == "failed"


class _Process:
    """A download's process that ends at once with ``code``, leaving the model there when it succeeds."""

    def __init__(self, code: int, cache: Path, done: list[bool]) -> None:
        self.returncode = code
        self._done = done
        done.append(code == 0)

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode

    def poll(self) -> int:
        return self.returncode


def _fake_downloads(monkeypatch, code: int) -> list[bool]:
    done: list[bool] = []
    monkeypatch.setattr(knowledge_service.subprocess, "Popen",
                        lambda command: _Process(code, Path(command[-1]), done))
    monkeypatch.setattr(reranker_registry, "is_downloaded", lambda spec, cache: any(done))
    return done


@pytest.mark.asyncio
async def test_a_download_the_owner_asks_for_is_a_job_the_runner_runs(tmp_path: Path, monkeypatch) -> None:
    workspace = tmp_path / "workspace"
    _fake_downloads(monkeypatch, 0)
    service = _service(workspace)
    try:
        assert service.start_reranker_download(MODEL)["status"] == "downloading"
        purpose = knowledge_service.download_purpose("reranker", MODEL)
        job = wake_ups.get(workspace, DOWNLOAD_PART, purpose)
        assert job is not None and job.data == {"kind": "reranker", "model": MODEL}
        assert next(r for r in service.reranker_options() if r["id"] == MODEL)["status"] == "downloading"
        await service.run_download(JobRun(workspace, job))  # the runner's run: done once the model is there
        assert next(r for r in service.reranker_options() if r["id"] == MODEL)["status"] == "ready"
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_a_failed_download_fails_its_job_and_shows_its_error(tmp_path: Path, monkeypatch) -> None:
    workspace = tmp_path / "workspace"
    _fake_downloads(monkeypatch, 1)
    service = _service(workspace)
    purpose = knowledge_service.download_purpose("reranker", MODEL)
    try:
        service.start_reranker_download(MODEL)
        job = wake_ups.get(workspace, DOWNLOAD_PART, purpose)
        with pytest.raises(JobFailed, match="failed"):
            await service.run_download(JobRun(workspace, job))
        wake_ups.failed_once(workspace, job, "The download of MultiBERT failed (exit 1)", utc_now())
        row = next(r for r in service.reranker_options() if r["id"] == MODEL)
        assert row["status"] == "error" and "exit 1" in row["error"]
        assert service.cancel_reranker_download(MODEL)["status"] == "cancelled"  # the owner stops it: its job goes
        assert wake_ups.get(workspace, DOWNLOAD_PART, purpose) is None
    finally:
        await service.close()
