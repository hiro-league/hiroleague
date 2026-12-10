"""Running now and the two-step stop (Ground B, phase 12).

- Each piece of live work signs in while it runs and out however it ends; the runner's jobs are listed beside it.
- A stop waits for the live work, then the parts stop; told "now", or past its deadline, it cuts what still runs.
- While the core stops, new long work is refused; work that belongs to a piece already running (its story) passes.
- The runner starts no job while the core stops, and lists the jobs running as running now.
- An entry in words names who, what, the name and since when.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import utc_now

from hirocli.domain import wake_ups
from hirocli.domain.data_store import ensure_data_db
from hirocli.runtime.running_work import (
    AI_ASK,
    CHAT_TURN,
    CORE,
    JOB,
    NOW,
    STOPPING_WORDS,
    RunningWork,
    Stopping,
    describe,
)
from hirocli.runtime.scheduler import JobRun, Scheduler


def test_work_signs_in_while_it_runs_and_out_however_it_ends() -> None:
    work = RunningWork()
    with work.track("CodeHiro", AI_ASK, "AI ask for review", name="commit 3f2a1c", limit_s=600) as entry:
        assert [e.id for e in work.entries()] == [entry.id]
        assert (entry.who, entry.kind, entry.name, entry.limit_s) == ("CodeHiro", AI_ASK, "commit 3f2a1c", 600)
    assert work.entries() == []
    with pytest.raises(RuntimeError), work.track(CORE, CHAT_TURN, "Hiro's answer"):
        raise RuntimeError("the turn failed")
    assert work.entries() == []


def test_a_stop_waits_for_the_live_work_then_the_parts_stop() -> None:
    async def scenario() -> None:
        work, stop = RunningWork(), asyncio.Event()
        finish = asyncio.Event()

        async def review() -> None:
            with work.track("CodeHiro", AI_ASK, "AI ask for review"):
                await finish.wait()

        running = asyncio.create_task(review())
        await asyncio.sleep(0)
        work.ask_stop(stop, why="a test")
        await asyncio.sleep(0.05)
        assert work.stopping and not stop.is_set()  # the review still runs
        finish.set()
        await asyncio.wait_for(stop.wait(), timeout=2)
        await running

    asyncio.run(scenario())


def test_a_stop_told_now_or_past_its_deadline_cuts_what_runs() -> None:
    async def scenario() -> None:
        work, stop = RunningWork(), asyncio.Event()
        with work.track("StudyHiro", AI_ASK, "AI ask for exam"):
            work.ask_stop(stop, why="a test")
            await asyncio.sleep(0.05)
            assert not stop.is_set()
            work.ask_stop(stop, NOW, why="asked again")  # a second ask can make it now
            await asyncio.wait_for(stop.wait(), timeout=2)
            assert work.mode == NOW

        work, stop = RunningWork(), asyncio.Event()
        with work.track("StudyHiro", AI_ASK, "AI ask for exam"):
            work.ask_stop(stop, why="a service", deadline_s=0.1)
            await asyncio.wait_for(stop.wait(), timeout=2)

    asyncio.run(scenario())


def test_a_stop_with_nothing_running_goes_on_at_once() -> None:
    async def scenario() -> None:
        work, stop = RunningWork(), asyncio.Event()
        work.ask_stop(stop, why="a test")
        await asyncio.wait_for(stop.wait(), timeout=2)

    asyncio.run(scenario())


def test_new_long_work_is_refused_while_stopping_unless_it_belongs_to_running_work() -> None:
    async def scenario() -> None:
        work = RunningWork()
        work.admit()  # not stopping: anything starts
        with story.begin("core.chat_turn"), work.track(CORE, CHAT_TURN, "Hiro's answer"):
            work.begin_stopping()
            work.admit()  # the turn asks an app, which asks the core's AI: the same story passes
        with pytest.raises(Stopping, match=STOPPING_WORDS), story.begin("app.review"):
            work.admit()

    asyncio.run(scenario())


def test_the_runner_starts_no_job_while_stopping_and_lists_the_running_ones(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    wake_ups.set_job(tmp_path, "reminders", "due:7", utc_now() - timedelta(seconds=5), what="Call the dentist")

    async def scenario() -> None:
        work, stop = RunningWork(), asyncio.Event()
        scheduler = Scheduler(tmp_path, stop, started=utc_now() + timedelta(seconds=2), running_work=work)
        started: list[str] = []
        hold = asyncio.Event()

        async def handler(run: JobRun) -> None:
            started.append(run.purpose)
            await hold.wait()

        scheduler.register("reminders", handler, label="Reminders")
        runner = asyncio.create_task(scheduler.run())
        for _ in range(100):
            if started:
                break
            await asyncio.sleep(0.02)
        jobs = [e for e in work.entries() if e.kind == JOB]
        assert [(e.what, e.name) for e in jobs] == [("Reminders", "Call the dentist")]
        assert work.live() == []  # a stop doesn't wait for a job: it runs again after the start
        hold.set()
        for _ in range(100):
            if not work.entries():
                break
            await asyncio.sleep(0.02)

        work.begin_stopping()
        wake_ups.set_job(tmp_path, "reminders", "due:8", utc_now() - timedelta(seconds=5))
        scheduler.poke()
        await asyncio.sleep(0.2)
        assert started == ["due:7"]  # due:8 waits for the next start
        stop.set()
        await asyncio.wait_for(runner, timeout=5)

    asyncio.run(scenario())
    assert wake_ups.get(tmp_path, "reminders", "due:8") is not None


def test_an_entry_in_words_names_who_what_and_since_when() -> None:
    work = RunningWork()
    with work.track("CodeHiro", AI_ASK, "AI ask for review", name="commit 3f2a1c") as entry:
        words = describe(entry)
    assert words.startswith('CodeHiro: AI ask for review "commit 3f2a1c", since ')
    assert ("AM" in words or "PM" in words)
    assert describe({"who": CORE, "what": "Hiro's answer"}) == "the core: Hiro's answer"


def test_the_stop_is_a_declared_story() -> None:
    """The stop names its story (core.stop, an action titled "Stopping"); one named but never declared isn't listed,
    which env8 showed at the first real stop."""
    from hiro_commons.logging_foundation import story as story_api

    from hirocli.runtime import stories

    assert story_api.declared()["core.stop"] == stories.CORE_STOP
