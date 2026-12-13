"""The Background work page's routes (Ground B phase 10): every job with its part's terms, its details and its runs,
the jobs that ended lately from their runs, and the owner's Run again and Clear, each refused where it isn't safe."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hiro_commons.timestamps import utc_now

from hirocli.admin_svelte.deps import _own_workspace_id
from hirocli.admin_svelte.routes import jobs as route
from hirocli.domain import mind_records, wake_ups
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.db import ensure_db
from hirocli.domain.jobs_view import JobDetails
from hirocli.domain.wake_ups import Job
from hirocli.runtime.running_work import AI_ASK, CHAT_TURN, CORE, RunningWork
from hirocli.runtime.scheduler import KEPT, NEVER, JobRun, Scheduler


async def _nothing(_run: JobRun) -> None:
    return None


def _upgrade_details(job: Job) -> JobDetails:
    return JobDetails([("Install", str(job.data.get("install", "")))], "/extensions")


@pytest.fixture
def scheduler(tmp_path: Path) -> Scheduler:
    s = Scheduler(tmp_path, asyncio.Event())
    s.register("upgrades", _nothing, label="App upgrades", allowed=3, ending=KEPT, tell_owner=True,
               may_run_again=True, describe=_upgrade_details)
    s.register("gate", _nothing, label="Hiro's limits", ending=NEVER)
    return s


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scheduler: Scheduler) -> TestClient:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    monkeypatch.setattr(route, "_workspace", lambda _wid: tmp_path)
    app = FastAPI()
    app.state.ctx = SimpleNamespace(scheduler=scheduler, running_work=RunningWork())
    app.include_router(route.jobs_router, prefix="/api")
    app.dependency_overrides[_own_workspace_id] = lambda: None
    now = utc_now()
    wake_ups.set_job(tmp_path, "upgrades", "net", now + timedelta(minutes=5), what="Upgrade NetHiro",
                     data={"install": 7})
    job = wake_ups.get(tmp_path, "upgrades", "net")
    assert job is not None
    wake_ups.failed_once(tmp_path, job, "The release couldn't be unpacked", now + timedelta(minutes=5))
    wake_ups.set_job(tmp_path, "gate", "review", now + timedelta(hours=1))
    # A job that ended: only its runs are left
    done = mind_records.Woken("upgrades", "home", now - timedelta(hours=2), now - timedelta(hours=1), 0,
                              "Upgrade HomeHiro", now - timedelta(hours=3))
    mind_records.wake_up_ran(tmp_path, done, took_ms=40_000, outcome="done", step="checked")
    return TestClient(app)


def test_the_jobs_carry_their_terms_details_and_runs(client: TestClient) -> None:
    jobs = {j["id"]: j for j in client.get("/api/jobs").json()["jobs"]}
    net = jobs["upgrades:net"]
    assert (net["feature"], net["what"], net["state"], net["failures"], net["allowed"], net["ending"]) == (
        "App upgrades", "Upgrade NetHiro", "waiting", 1, 3, "kept")
    assert net["details"] == [{"label": "Install", "value": "7"}] and net["link"] == "/extensions"
    assert net["owner_told"] and net["may_run_again"] and not net["may_clear"]
    assert net["last_error"] == "The release couldn't be unpacked"
    assert jobs["gate:review"]["what"] == "Review what the gate holds"  # named by its part's words
    home = jobs["upgrades:home"]
    assert (home["state"], home["what"], home["tries"], home["step"]) == ("done", "Upgrade HomeHiro", 1, "checked")
    assert home["added_at"] and home["first_run"] == home["runs"][0]["at"]
    assert not home["may_run_again"] and not home["may_clear"]  # a job that ended has nothing to run or clear


def test_run_again_only_where_the_part_allows_it(client: TestClient, tmp_path: Path) -> None:
    refused = client.post("/api/jobs/run-again", json={"part": "gate", "purpose": "review"})
    assert refused.status_code == 409 and "doesn't let it run again" in refused.json()["detail"]
    assert client.post("/api/jobs/run-again", json={"part": "upgrades", "purpose": "net"}).json()["done"] == "run again"
    again = wake_ups.get(tmp_path, "upgrades", "net")
    assert again is not None and again.failures == 0 and again.at <= utc_now()


def test_clear_only_a_job_that_failed_for_good(client: TestClient, tmp_path: Path) -> None:
    refused = client.post("/api/jobs/clear", json={"part": "upgrades", "purpose": "net"})
    assert refused.status_code == 409 and "failed for good" in refused.json()["detail"]
    wake_ups.end_failed(tmp_path, "upgrades", "net")
    jobs = {j["id"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert jobs["upgrades:net"]["state"] == "failed" and jobs["upgrades:net"]["may_clear"]
    assert client.post("/api/jobs/clear", json={"part": "upgrades", "purpose": "net"}).json()["done"] == "cleared"
    assert wake_ups.get(tmp_path, "upgrades", "net") is None


def test_running_now_lists_the_live_work_beside_the_jobs(client: TestClient) -> None:
    """Phase 12: what a stop would wait for, above the jobs: who, what kind, its name, since when."""
    assert client.get("/api/jobs").json()["running_now"] == []
    work: RunningWork = client.app.state.ctx.running_work  # type: ignore[attr-defined]
    with work.track(CORE, CHAT_TURN, "Hiro's answer", name="Michel"), \
            work.track("CodeHiro", AI_ASK, "AI ask for review", name="commit 3f2a1c"):
        running = client.get("/api/jobs").json()["running_now"]
    assert [(r["who"], r["kind"], r["what"], r["name"]) for r in running] == [
        (CORE, CHAT_TURN, "Hiro's answer", "Michel"), ("CodeHiro", AI_ASK, "AI ask for review", "commit 3f2a1c")]
    assert all(r["since"] for r in running)
    assert client.get("/api/jobs").json()["running_now"] == []  # signed out when each ended
