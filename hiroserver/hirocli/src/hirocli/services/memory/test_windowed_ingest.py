"""Windowed batch ingestion controller — integration over a temp data.db + a fake memory facade.

Proves the two things unit tests of the pure planner can't: start-from-now pinning, and that the
watermark read/advance against the real ``messages`` table never re-ingests a turn.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from hirocli.domain.conversation_channel import create_channel
from hirocli.domain.data_store import ensure_data_db
from hirocli.domain.memory_ingest_cursor import advance_cursor, get_cursor
from hirocli.domain.message_store import _sync_save
from hirocli.services.memory.windowed_ingest import (
    ingest_pending_windows,
    sweep_idle_conversations,
)


class _FakeMemory:
    """Records ``add`` calls; returns a stored_count of 1 per window."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def add(self, content, *, user_id, run_id, character_id, metadata=None,
                  ledger_sink=None, rebuild_fts=True, trace_label=None):
        self.calls.append({"body": content, "meta": metadata, "rebuild_fts": rebuild_fts})
        return SimpleNamespace(stored_count=1)


def _msg(ws, channel_id, ext, sender, body, at) -> None:
    _sync_save(
        ws, external_id=ext, channel_id=channel_id, user_id=None, sender_type=sender,
        sender_id="x", content_type="text", body=body, metadata=None, created_at=at,
    )


async def _ingest(mem, ws, cid, *, n=1, reply_id="", reply_text="", reply_at=""):
    return await ingest_pending_windows(
        mem, workspace_path=ws, channel_id=cid, user_id=1, run_id="r", character_id="agent-a",
        user_name="Misho", character_name="Aria", window_turns=n, session_gap_minutes=120,
        chunk_min_tokens=1000, current_reply_id=reply_id, current_reply_text=reply_text,
        current_reply_at=reply_at,
    )


@pytest.mark.asyncio
async def test_fresh_conversation_counts_the_first_turn(tmp_path) -> None:
    # A wiped/fresh conversation (no cursor): the FIRST turn is windowed, NOT consumed as an
    # un-ingested anchor (the earlier start-from-now bug).
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    _msg(tmp_path, ch.id, "u1", "user", "hey there", "2026-07-01T09:00:00+00:00")

    mem = _FakeMemory()
    res = await _ingest(mem, tmp_path, ch.id, n=1, reply_id="a1", reply_text="hi",
                        reply_at="2026-07-01T09:00:05+00:00")

    assert res.facts == 1 and len(mem.calls) == 1
    assert "Misho: hey there" in mem.calls[0]["body"]  # turn 1 is included
    assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == "u1"


@pytest.mark.asyncio
async def test_first_watermark_skips_prior_history_keeps_current_turn(tmp_path) -> None:
    # Pre-existing history but no cursor (memory just enabled on an old chat): only the CURRENT turn
    # is windowed; the old pre-cursor history is skipped (decision A: don't back-fill).
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    cid = ch.id
    _msg(tmp_path, cid, "old_u", "user", "old stuff", "2026-07-01T08:00:00+00:00")
    _msg(tmp_path, cid, "old_a", "agent", "old reply", "2026-07-01T08:00:05+00:00")
    _msg(tmp_path, cid, "u_now", "user", "i live in alexandria", "2026-07-01T09:00:00+00:00")

    mem = _FakeMemory()
    res = await _ingest(mem, tmp_path, cid, n=1, reply_id="a_now", reply_text="nice",
                        reply_at="2026-07-01T09:00:05+00:00")

    assert res.facts == 1 and len(mem.calls) == 1
    body = mem.calls[0]["body"]
    assert "alexandria" in body and "old stuff" not in body  # current in, old history skipped
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == "u_now"


@pytest.mark.asyncio
async def test_windows_advance_and_no_reingest(tmp_path) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    cid = ch.id

    # Turn 1 (fresh): the exchange is windowed and the cursor advances to u1.
    _msg(tmp_path, cid, "u1", "user", "hello", "2026-07-01T09:00:00+00:00")
    mem = _FakeMemory()
    r1 = await _ingest(mem, tmp_path, cid, n=1, reply_id="a1", reply_text="hi",
                       reply_at="2026-07-01T09:00:05+00:00")
    assert r1.facts == 1 and get_cursor(tmp_path, cid)["last_ingested_id"] == "u1"

    # Turn 2: a1 now durable (leading → ignored), u2 arrives, a2 spliced → only u2's window ingests.
    _msg(tmp_path, cid, "a1", "agent", "hi", "2026-07-01T09:00:05+00:00")
    _msg(tmp_path, cid, "u2", "user", "I love pizza", "2026-07-01T09:01:00+00:00")
    mem2 = _FakeMemory()
    r2 = await _ingest(mem2, tmp_path, cid, n=1, reply_id="a2", reply_text="Great!",
                       reply_at="2026-07-01T09:01:05+00:00")
    assert r2.facts == 1 and len(mem2.calls) == 1
    body = mem2.calls[0]["body"]
    assert "I love pizza" in body and "hello" not in body  # u1/a1 already ingested → not repeated
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == "u2"

    # Turn 3: a2 persists (leading agent), no new user turn → nothing to re-ingest.
    _msg(tmp_path, cid, "a2", "agent", "Great!", "2026-07-01T09:01:05+00:00")
    mem3 = _FakeMemory()
    assert (await _ingest(mem3, tmp_path, cid, n=1)).facts == 0
    assert mem3.calls == [] and get_cursor(tmp_path, cid)["last_ingested_id"] == "u2"


async def _sweep(mem, ws, *, hours=12, now):
    return await sweep_idle_conversations(
        mem, workspace_path=ws, idle_flush_hours=hours, window_turns=5, session_gap_minutes=120,
        chunk_min_tokens=1000, user_name="Misho", now=now,
    )


@pytest.mark.asyncio
async def test_idle_sweep_flushes_subn_pending(tmp_path) -> None:
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    cid = ch.id

    # Two complete exchanges pending (sub-N with N=5 → nothing flushes normally). Seed a
    # beginning-watermark cursor (a real conversation gets one on its first turn).
    _msg(tmp_path, cid, "u1", "user", "hello", "2026-07-01T09:00:00+00:00")
    _msg(tmp_path, cid, "a1", "agent", "hi", "2026-07-01T09:00:05+00:00")
    _msg(tmp_path, cid, "u2", "user", "I love pizza", "2026-07-01T09:01:00+00:00")
    _msg(tmp_path, cid, "a2", "agent", "nice", "2026-07-01T09:01:05+00:00")
    advance_cursor(tmp_path, cid, last_ingested_id="", last_ingested_at="")

    mem = _FakeMemory()
    # Not idle yet → the sweep does nothing (a normal N=5 flush wouldn't fire either).
    not_idle = dt.datetime(2026, 7, 1, 9, 3, tzinfo=dt.UTC)
    assert await _sweep(mem, tmp_path, now=not_idle) == 0
    assert mem.calls == []

    # A day later the conversation is idle → the sweep force-flushes the pending sub-N window.
    idle = dt.datetime(2026, 7, 2, 12, 0, tzinfo=dt.UTC)
    n = await _sweep(mem, tmp_path, now=idle)
    assert n == 1 and len(mem.calls) == 1
    assert "Misho: I love pizza" in mem.calls[0]["body"]  # windowed body, user-labelled
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == "u2"  # watermark advanced to last user

    # Idempotent: a second sweep finds nothing pending.
    assert await _sweep(mem, tmp_path, now=idle) == 0


@pytest.mark.asyncio
async def test_windows_wait_while_the_graphs_ai_limit_is_used(tmp_path, monkeypatch, caplog) -> None:
    # The graph's AI profiles at their limits: nothing is stored and the place doesn't move, so the same window is
    # stored once a limit frees (a later turn, or the idle sweep). The line says why, once per turn, at INFO.
    import logging

    from hirocli.services.knowledge import graph_factory

    caplog.set_level(logging.DEBUG, logger="SVC.MEMORY.WINDOWED_INGEST")
    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    _msg(tmp_path, ch.id, "u1", "user", "I moved to Cairo", "2026-07-01T09:00:00+00:00")
    monkeypatch.setattr(graph_factory, "graph_limit_words", lambda wp: "Graph: its $1 for today is used")

    mem = _FakeMemory()
    held = await _ingest(mem, tmp_path, ch.id, n=1, reply_id="a1", reply_text="Nice!",
                         reply_at="2026-07-01T09:00:05+00:00")

    assert held.windows == 0 and mem.calls == []
    assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == ""  # the first turn still waits
    line = [r for r in caplog.records if "memory windows wait" in r.getMessage()]
    assert len(line) == 1 and line[0].levelno == logging.INFO

    _msg(tmp_path, ch.id, "a1", "agent", "Nice!", "2026-07-01T09:00:05+00:00")
    monkeypatch.setattr(graph_factory, "graph_limit_words", lambda wp: None)
    stored = await _ingest(mem, tmp_path, ch.id, n=1)
    assert stored.windows == 1 and "Cairo" in mem.calls[0]["body"]
    assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == "u1"


@pytest.mark.asyncio
async def test_a_limit_reached_in_the_middle_leaves_the_window_to_retry(tmp_path) -> None:
    from hirocli.services.knowledge.graph_factory import GraphLimitReached

    class _Refused(_FakeMemory):
        async def add(self, content, **kw):
            raise GraphLimitReached("The graph's AI limit is used")

    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    _msg(tmp_path, ch.id, "u1", "user", "hello", "2026-07-01T09:00:00+00:00")
    with pytest.raises(GraphLimitReached):
        await _ingest(_Refused(), tmp_path, ch.id, n=1, reply_id="a1", reply_text="hi",
                      reply_at="2026-07-01T09:00:05+00:00")
    assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == ""


class _AlwaysFails(_FakeMemory):
    async def add(self, content, **kw):
        self.calls.append({"body": content, "meta": kw.get("metadata")})
        if "bad" in content:
            raise ValueError("the extraction answer can't be read")
        return SimpleNamespace(stored_count=1)


@pytest.mark.asyncio
async def test_a_window_that_always_fails_is_tried_a_few_times_then_skipped(tmp_path) -> None:
    # Ground B: one bad window stopped its conversation's memory for good, and paid its extraction on every turn
    from hirocli.services.memory.windowed_ingest import MAX_WINDOW_TRIES

    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    _msg(tmp_path, ch.id, "u1", "user", "a bad message", "2026-07-01T09:00:00+00:00")
    _msg(tmp_path, ch.id, "a1", "agent", "hi", "2026-07-01T09:00:05+00:00")
    advance_cursor(tmp_path, ch.id, last_ingested_id="", last_ingested_at="")
    mem = _AlwaysFails()
    for _ in range(MAX_WINDOW_TRIES - 1):
        with pytest.raises(ValueError):
            await _ingest(mem, tmp_path, ch.id, n=1)
        assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == ""  # unmoved: tried again
    await _ingest(mem, tmp_path, ch.id, n=1)  # the last try: skipped, not raised
    assert get_cursor(tmp_path, ch.id)["last_ingested_id"] == "u1"
    assert len(mem.calls) == MAX_WINDOW_TRIES  # paid once per try, never more

    # The conversation's next window is remembered
    _msg(tmp_path, ch.id, "u2", "user", "a good one", "2026-07-01T09:01:00+00:00")
    _msg(tmp_path, ch.id, "a2", "agent", "ok", "2026-07-01T09:01:05+00:00")
    result = await _ingest(mem, tmp_path, ch.id, n=1)
    assert result.facts == 1 and get_cursor(tmp_path, ch.id)["last_ingested_id"] == "u2"


@pytest.mark.asyncio
async def test_a_memory_closing_under_a_save_is_no_failed_try(tmp_path) -> None:
    from hiro_memory.conversation.results import MemoryClosed

    from hirocli.domain.memory_ingest_cursor import count_window_failure

    class _Closing(_FakeMemory):
        async def add(self, content, **kw):
            raise MemoryClosed("closing")

    ensure_data_db(tmp_path)
    ch = create_channel(tmp_path, name="C", character_id="agent-a")
    _msg(tmp_path, ch.id, "u1", "user", "hello", "2026-07-01T09:00:00+00:00")
    advance_cursor(tmp_path, ch.id, last_ingested_id="", last_ingested_at="")
    with pytest.raises(MemoryClosed):
        await _ingest(_Closing(), tmp_path, ch.id, n=1, reply_id="a1", reply_text="hi",
                      reply_at="2026-07-01T09:00:05+00:00")
    assert count_window_failure(tmp_path, ch.id, "u1") == 1  # the closing counted nothing before this


# -- with one turn at a time (Hiro Row 1 - Ground, phase 2) ----------------------------------------------------------
# A message is saved when it arrives and waits its turn, and the memory step runs after its turn: so messages that
# arrive while Hiro answers are saved before that answer, and a conversation's passes may overlap.


def _row(ext, sender, body, at, **metadata) -> dict:
    return {"external_id": ext, "sender_type": sender, "body": body, "created_at": at, "metadata": metadata}


def test_a_reply_follows_its_own_message_not_the_one_saved_just_before_it() -> None:
    from hirocli.services.memory.windowed_ingest import _rows_to_turns

    rows = [
        _row("a", "user", "lights on", "09:00:00"),
        _row("b", "user", "and the fan", "09:00:01"),  # arrived while Hiro answered "a"
        _row("ra", "agent", "lights are on", "09:00:05", in_reply_to="a"),
        _row("rb", "agent", "fan is on", "09:00:09", in_reply_to="b"),
        _row("old", "agent", "a reply whose message was ingested already", "09:00:10", in_reply_to="before"),
        _row("ext", "agent", "Joe is home (an app's message, no reply)", "09:00:11"),
    ]
    assert [t.external_id for t in _rows_to_turns(rows)] == ["a", "ra", "b", "rb", "ext"]


def test_messages_hiro_never_ran_and_the_notice_stay_out_of_memory() -> None:
    from hirocli.services.memory.windowed_ingest import _rows_to_turns

    missed = {"status": "failed", "error": {"code": "missed"}}
    cut = {"status": "failed", "error": {"code": "interrupted"}}
    failed_turn = {"status": "failed", "error": {"code": "reply_generation_failed"}}
    rows = [
        _row("m1", "user", "sent while Hiro was off", "08:00", agent=missed),
        _row("m2", "user", "cut off by a restart", "08:01", agent=cut),
        _row("n", "agent", "I missed 2 messages ...", "08:02", said={"kind": "missed_notice", "by": "house"}),
        _row("f", "user", "a turn that ran and failed", "08:03", agent=failed_turn),
        _row("u", "user", "hello", "08:04"),
    ]
    assert [t.external_id for t in _rows_to_turns(rows)] == ["f", "u"]


@pytest.mark.asyncio
async def test_the_first_watermark_is_just_before_the_turns_own_message(tmp_path) -> None:
    # Old history, then the turn's message, then one that arrived while Hiro answered: the conversation's first
    # window starts at the turn's own message (before: at the last but one, which skipped the turn's message).
    ensure_data_db(tmp_path)
    cid = create_channel(tmp_path, name="C", character_id="agent-a").id
    _msg(tmp_path, cid, "old_u", "user", "old stuff", "2026-07-01T08:00:00+00:00")
    _msg(tmp_path, cid, "u_now", "user", "i live in alexandria", "2026-07-01T09:00:00+00:00")
    _msg(tmp_path, cid, "u_next", "user", "and my sister too", "2026-07-01T09:00:02+00:00")

    mem = _FakeMemory()
    await ingest_pending_windows(
        mem, workspace_path=tmp_path, channel_id=cid, user_id=1, run_id="r", character_id="agent-a",
        user_name="Misho", character_name="Aria", window_turns=1, session_gap_minutes=120, chunk_min_tokens=1000,
        current_reply_id="a_now", current_reply_text="noted", current_reply_at="2026-07-01T09:00:05+00:00",
        current_message_id="u_now",
    )

    assert len(mem.calls) == 1 and "i live in alexandria" in mem.calls[0]["body"]
    assert "old stuff" not in mem.calls[0]["body"] and "my sister" not in mem.calls[0]["body"]
    assert get_cursor(tmp_path, cid)["last_ingested_id"] == "u_now"  # "u_next" waits for its own answer


@pytest.mark.asyncio
async def test_a_conversations_passes_run_one_at_a_time(tmp_path, monkeypatch) -> None:
    import asyncio

    from hirocli.services.memory import windowed_ingest

    running: list[int] = []
    overlap: list[bool] = []

    async def slow_pass(_memory, *, channel_id, **_kw):
        running.append(channel_id)
        overlap.append(running.count(channel_id) > 1)
        await asyncio.sleep(0.02)
        running.remove(channel_id)
        return windowed_ingest.WindowIngestResult()

    monkeypatch.setattr(windowed_ingest, "_ingest_pending_windows", slow_pass)
    await asyncio.gather(*(_ingest(_FakeMemory(), tmp_path, cid) for cid in (1, 1, 2)))
    assert overlap == [False, False, False]  # channel 2 ran beside channel 1's first pass; 1's second waited
