"""A conversation's memory save as a job (Ground B phase 10): the job table holds the idle save and the window's tries.

- A quiet conversation's trailing window is saved by its job; one not yet quiet waits for it, set again for then.
- A window that fails is the job's: the turn counts one failure, the job's runs count the rest, and on the third try
  the window is skipped, so the conversation's later windows are remembered.
- A closed memory, the graph's AI limit used, or memory switched off asks for a later time: no failure counted.
- The conversations the hourly sweep would have saved get their job once, at the first start.
- The hourly sweep and the cursor's failure count are gone.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_now

from hirocli.domain import wake_ups
from hirocli.domain.conversation_channel import create_channel
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain.memory_ingest_cursor import advance_cursor, get_cursor, saves_for_pending
from hirocli.domain.message_store import _sync_save
from hirocli.runtime.scheduler import JobFailed, JobRun, Later
from hirocli.services.memory import memory_saves
from hirocli.services.memory.memory_saves import CLOSED_WAIT, LIMIT_WAIT, OFF_WAIT, PART, MemorySaves


class _FakeMemory:
    def __init__(self, fails: str = "") -> None:
        self.calls: list[str] = []
        self._fails = fails

    async def add(self, content, **_kw):
        self.calls.append(content)
        if self._fails and self._fails in content:
            raise ValueError("the extraction answer can't be read")
        return SimpleNamespace(stored_count=1)


def _prefs(*, enabled: bool = True, window_turns: int = 5) -> SimpleNamespace:
    extraction = SimpleNamespace(enabled=True, idle_flush_hours=12, window_turns=window_turns,
                                 session_gap_minutes=120, chunk_min_tokens=1000)
    return SimpleNamespace(memory=SimpleNamespace(enabled=enabled, user_name="Misho", extraction=extraction))


def _msg(ws, channel_id, ext, sender, body, at) -> None:
    _sync_save(ws, external_id=ext, channel_id=channel_id, user_id=None, sender_type=sender, sender_id="x",
               content_type="text", body=body, metadata=None, created_at=at)


def _conversation(ws, *, at: str, user_text: str = "I love pizza", name: str = "Kitchen") -> int:
    """A conversation with one exchange not yet saved, from ``at``."""
    ensure_data_db(ws)
    cid = create_channel(ws, name=name, character_id="agent-a").id
    advance_cursor(ws, cid, last_ingested_id="", last_ingested_at="")
    later = (parse_iso8601_utc(at) + timedelta(seconds=5)).isoformat()  # as ``at`` is written: times compare as text
    _msg(ws, cid, f"u{cid}", "user", user_text, at)
    _msg(ws, cid, f"a{cid}", "agent", "nice", later)
    return cid


def _run(ws, cid) -> JobRun:
    job = wake_ups.get(ws, PART, memory_saves.save_purpose(cid))
    assert job is not None
    return JobRun(ws, job)


def _saves(ws, memory, prefs=None) -> MemorySaves:
    return MemorySaves(ws, lambda: memory, lambda: prefs or _prefs())


@pytest.mark.asyncio
async def test_a_quiet_conversations_trailing_window_is_saved_by_its_job(tmp_path) -> None:
    cid = _conversation(tmp_path, at="2026-07-01T09:00:00+00:00")  # long quiet
    memory_saves.after_turn(tmp_path, cid, 12)
    mem = _FakeMemory()

    assert await _saves(tmp_path, mem).run(_run(tmp_path, cid)) is None  # done: the runner removes the job
    assert len(mem.calls) == 1 and "I love pizza" in mem.calls[0]  # one exchange, fewer than a window: forced out
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == f"u{cid}"


@pytest.mark.asyncio
async def test_a_conversation_not_yet_quiet_waits_for_it(tmp_path) -> None:
    started = utc_now() - timedelta(hours=1)
    cid = _conversation(tmp_path, at=started.isoformat())
    wake_ups.set_job(tmp_path, PART, memory_saves.save_purpose(cid), utc_now())  # due now (a retry, a start)
    mem = _FakeMemory()

    assert await _saves(tmp_path, mem).run(_run(tmp_path, cid)) is None
    assert mem.calls == []  # a window not yet whole isn't forced out while the person may go on
    job = wake_ups.get(tmp_path, PART, memory_saves.save_purpose(cid))
    assert job is not None and job.at > utc_now() + timedelta(hours=10)  # set again for when it is quiet


@pytest.mark.asyncio
async def test_a_failing_window_is_tried_three_times_then_skipped(tmp_path) -> None:
    # The turn's own save failed: its job holds the conversation, counting that failure
    cid = _conversation(tmp_path, at="2026-07-01T09:00:00+00:00", user_text="a bad message")
    memory_saves.after_turn(tmp_path, cid, 12, failed=True)
    assert memory_saves.failing(tmp_path, cid)  # the next turn leaves it to the job: no extra paid try
    job = wake_ups.get(tmp_path, PART, memory_saves.save_purpose(cid))
    assert job.failures == 1 and job.last_error == memory_saves.FAILED_WORDS
    mem = _FakeMemory(fails="bad")

    # The second try (the job's first run) fails: the runner counts it, the place unmoved
    with pytest.raises(JobFailed):
        await _saves(tmp_path, mem).run(_run(tmp_path, cid))
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == ""

    # The third try is the last: the window is skipped, so the conversation's later windows are remembered
    wake_ups.failed_once(tmp_path, job, "failed", utc_now())  # as the runner counts the second
    assert await _saves(tmp_path, mem).run(_run(tmp_path, cid)) is None
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == f"u{cid}"
    assert len(mem.calls) == 2  # each of the job's tries paid once, never more


@pytest.mark.asyncio
async def test_a_closed_memory_a_used_limit_or_memory_off_asks_for_a_later_time(tmp_path, monkeypatch) -> None:
    from hiro_memory.conversation.results import MemoryClosed

    from hirocli.services.knowledge import graph_factory

    cid = _conversation(tmp_path, at="2026-07-01T09:00:00+00:00")
    memory_saves.after_turn(tmp_path, cid, 12)

    def later_by(answer, wait: timedelta) -> bool:
        return isinstance(answer, Later) and abs((answer.at - utc_now()) - wait) < timedelta(seconds=30)

    assert later_by(await _saves(tmp_path, None).run(_run(tmp_path, cid)), CLOSED_WAIT)  # being built
    off = _prefs(enabled=False)
    assert later_by(await _saves(tmp_path, _FakeMemory(), off).run(_run(tmp_path, cid)), OFF_WAIT)

    class _Closing(_FakeMemory):
        async def add(self, content, **_kw):
            raise MemoryClosed("closing")

    assert later_by(await _saves(tmp_path, _Closing()).run(_run(tmp_path, cid)), CLOSED_WAIT)
    monkeypatch.setattr(graph_factory, "graph_limit_words", lambda _wp: "Graph: its $1 for today is used")
    assert later_by(await _saves(tmp_path, _FakeMemory()).run(_run(tmp_path, cid)), LIMIT_WAIT)
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == ""  # nothing skipped, nothing lost


@pytest.mark.asyncio
async def test_a_deleted_conversations_job_ends(tmp_path) -> None:
    ensure_data_db(tmp_path)
    wake_ups.set_job(tmp_path, PART, memory_saves.save_purpose(999), utc_now())
    mem = _FakeMemory()
    assert await _saves(tmp_path, mem).run(_run(tmp_path, 999)) is None and mem.calls == []


def test_conversations_waiting_for_the_sweep_get_their_job_once(tmp_path) -> None:
    cid = _conversation(tmp_path, at="2026-07-01T09:00:00+00:00")
    done = _conversation(tmp_path, at="2026-07-01T10:00:00+00:00", name="Garden")
    advance_cursor(tmp_path, done, last_ingested_id=f"a{done}", last_ingested_at="2026-07-01T10:00:05+00:00")
    now = "2026-12-08T10:00:00Z"
    with opened(data_db_path(tmp_path)) as conn:
        assert saves_for_pending(conn, now) == 1  # only the conversation with turns not yet saved
        conn.commit()
        assert saves_for_pending(conn, now) == 0  # twice: no change
    assert [j.purpose for j in wake_ups.of_part(tmp_path, PART)] == [memory_saves.save_purpose(cid)]

    # Once the table has held a memory save, each turn sets its conversation's job: the step finds no more work
    wake_ups.remove(tmp_path, PART, memory_saves.save_purpose(cid))
    with opened(data_db_path(tmp_path)) as conn:
        conn.execute("INSERT INTO wake_up_runs (part, purpose, ran_at) VALUES (?, ?, ?)", (PART, "x", now))
        assert saves_for_pending(conn, now) == 0


def test_the_hourly_sweep_and_the_cursors_failure_count_are_gone() -> None:
    from hirocli.domain import memory_ingest_cursor
    from hirocli.runtime import stories
    from hirocli.runtime.agent_manager import AgentManager
    from hirocli.services.memory import windowed_ingest

    assert not hasattr(AgentManager, "_idle_sweep_loop")
    assert not hasattr(windowed_ingest, "sweep_idle_conversations")
    assert not hasattr(memory_ingest_cursor, "count_window_failure")
    assert "core.memory_sweep" not in {s.name for s in stories.STORIES}
