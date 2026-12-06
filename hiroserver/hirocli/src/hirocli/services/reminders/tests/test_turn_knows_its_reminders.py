"""The chat turn knows the time and the person's reminders for today and tomorrow (Hiro Row 1 - Mind A, found with
memory on): "anything planned today?" was answered from memory alone while a pill was due that morning, a quiet
reminder of Hiro's own was told to the person, and "in 3 minutes" became "7:10 PM" at 4 AM."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain import reminders as store
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.reminders import ReminderFields
from hirocli.runtime.agent_graph.context_assembly import now_block, reminders_block
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import make_agent_services


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _add(ws: Path, title: str, day: date | None, **kw: Any) -> store.Reminder:
    fields = ReminderFields(title=title, prompt=f"{title}.", date=day.isoformat() if day else "", time="09:00", **kw)
    return store.add(ws, get_default_user_id(ws), fields, by_whom="hiro")


def _turn(ws: Path, **state: Any) -> dict[str, Any]:
    return {"retrieved_memories": [], "knowledge_sources": [], "data_user_id": get_default_user_id(ws), **state}


async def _context_of(ws: Path, state: dict[str, Any]) -> str:
    nodes = ContextNodes(make_agent_services(ws, preferences=WorkspacePreferencesRuntime(ws)))
    result = await nodes.compose_context_node(state, lambda _e: None)
    return str(result["turn_context"])


def test_planned_is_today_and_tomorrow_open_and_never_a_quiet_one(ws: Path) -> None:
    today = datetime.now().astimezone().date()
    _add(ws, "Pill", today)
    _add(ws, "Dentist", today + timedelta(days=1))
    _add(ws, "Rent", today + timedelta(days=2))
    _add(ws, "Results", today, asked_by="hiro")
    _add(ws, "Undated", None)
    closed = _add(ws, "Bill", today)
    store.close(ws, closed.id, how="done", by_whom="person")
    titles = [r.title for r in store.planned(ws, get_default_user_id(ws), today)]
    assert sorted(titles) == ["Dentist", "Pill"]


def test_a_quiet_reminder_says_in_its_line_that_it_is_never_brought_up(ws: Path) -> None:
    today = datetime.now().astimezone().date()
    quiet = _add(ws, "Results", today, asked_by="hiro")
    theirs = _add(ws, "Pill", today)
    assert "never bring it up" in store.short_line(quiet, today)
    assert "never bring it up" not in store.short_line(theirs, today)


def test_the_blocks_words() -> None:
    assert reminders_block(None) is None
    assert "(none for this message)" in reminders_block([]).body
    assert "- #3 Pill · Today, 9:00 AM · open" in reminders_block(["#3 Pill · Today, 9:00 AM · open"]).body
    assert now_block(datetime(2026, 12, 6, 4, 5, tzinfo=UTC)).body == "Now (the house's time): Sunday, December 6, 2026, 4:05 AM."
    assert now_block(datetime(2026, 12, 6, 0, 30, tzinfo=UTC)).body.endswith("12:30 AM.")


@pytest.mark.asyncio
async def test_the_turn_is_given_the_time_and_their_reminders_when_it_offers_the_reminders_tool(ws: Path) -> None:
    _add(ws, "Pill", datetime.now().astimezone().date())
    with_tool = await _context_of(ws, _turn(ws, tools_offered=["reminder_find"]))
    assert "Now (the house's time):" in with_tool
    assert "Their reminders, today and tomorrow" in with_tool and "Pill" in with_tool
    # A person who may not see reminders is offered no reminders tool: the turn gets none of them
    without = await _context_of(ws, _turn(ws, tools_offered=[]))
    assert "Now (the house's time):" in without
    assert "Their reminders" not in without


@pytest.mark.asyncio
async def test_reminders_that_cant_be_read_leave_the_turn_going_with_a_warning(
    ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_a: Any, **_k: Any) -> list[store.Reminder]:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "planned", broken)
    caplog.set_level(logging.WARNING, logger="AGENT.GRAPH")
    context = await _context_of(ws, _turn(ws, tools_offered=["reminder_find"]))
    assert "Their reminders" not in context and "Now (the house's time):" in context
    lines = [r for r in caplog.records if "reminders couldn't be read" in r.getMessage()]
    assert lines and lines[0].levelno == logging.WARNING


def test_a_find_never_gives_a_quiet_one_and_gives_the_ones_closed_lately(ws: Path) -> None:
    from hirocli.domain.data_store import data_db_path
    from hirocli.services.reminders.service import find_reminders

    today = datetime.now().astimezone().date()
    _add(ws, "Pill", today)
    _add(ws, "Results", today, asked_by="hiro")
    called = _add(ws, "Call mother", today + timedelta(days=6))
    store.close(ws, called.id, how="done", by_whom="person")
    old = _add(ws, "Old call", today + timedelta(days=6))
    store.close(ws, old.id, how="done", by_whom="person")
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE reminders SET closed_at = '2026-01-01T09:00:00Z' WHERE id = ?", (old.id,))
    found = find_reminders(ws, get_default_user_id(ws), date_from=today.isoformat(),
                           date_to=(today + timedelta(days=7)).isoformat())
    assert [line.split(" · ")[0] for line in found.lines] == [f"#{found.reminders[0]['id']} Pill"]
    assert len(found.closed_lately) == 1 and "Call mother" in found.closed_lately[0]
    assert found.closed_lately[0].endswith("done")
    # A search for closed ones is that search alone
    assert find_reminders(ws, get_default_user_id(ws), state="closed").closed_lately == []
