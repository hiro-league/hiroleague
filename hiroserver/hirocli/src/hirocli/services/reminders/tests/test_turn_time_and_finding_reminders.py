"""The chat turn knows the time, and a find of the person's reminders (Hiro Row 1 - Mind A, found with memory on):
"in 3 minutes" became "7:10 PM" at 4 AM, a quiet reminder of Hiro's own was told to the person, and a call already
done was still said to be planned."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain import reminders as store
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.reminders import ReminderFields
from hirocli.runtime.agent_graph.context_assembly import now_line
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


def test_a_quiet_reminder_says_in_its_line_whose_idea_it_is(ws: Path) -> None:
    today = datetime.now().astimezone().date()
    quiet = _add(ws, "Results", today, asked_by="hiro")
    theirs = _add(ws, "Pill", today)
    assert "your own, the person never asked for it" in store.short_line(quiet, today)
    assert "never asked" not in store.short_line(theirs, today)
    # Its time is never said, since nothing is sent at it (a fix: Hiro promised the person a nudge then)
    assert store.short_line(quiet, today) == f"#{quiet.id} Results · open · your own, the person never asked for it"
    assert store.short_line(theirs, today) == f"#{theirs.id} Pill · Today, 9:00 AM · open"


def test_the_now_lines_words() -> None:
    assert now_line(datetime(2026, 12, 6, 4, 5, tzinfo=UTC)) == "Now (the house's time): Sunday, December 6, 2026, 4:05 AM."
    assert now_line(datetime(2026, 12, 6, 0, 30, tzinfo=UTC)).endswith("12:30 AM.")


@pytest.mark.asyncio
async def test_every_turn_is_given_the_time_and_never_the_reminders(ws: Path) -> None:
    _add(ws, "Pill", datetime.now().astimezone().date())
    state = {"retrieved_memories": [], "knowledge_sources": [], "data_user_id": get_default_user_id(ws),
             "tools_offered": ["reminder_find"]}
    nodes = ContextNodes(make_agent_services(ws, preferences=WorkspacePreferencesRuntime(ws)))
    composed = await nodes.compose_context_node(state, lambda _e: None)
    context = f"{composed['turn_context']}\n\n{composed['turn_context_after']}"
    assert "Now (the house's time):" in context
    # Reminders are found when the turn needs them, not given to every turn
    assert "Pill" not in context


def test_a_find_gives_a_quiet_one_only_when_asked_and_gives_the_ones_closed_lately(ws: Path) -> None:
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
    # Hiro's own quiet ones come only when asked for
    mine = find_reminders(ws, get_default_user_id(ws), date_from=today.isoformat(), own=True)
    assert sorted(r["title"] for r in mine.reminders) == ["Pill", "Results"]
    told = {r["title"]: r for r in mine.reminders}
    assert told["Pill"]["time"] == "09:00" and not {"date", "time", "prompt", "next_look"} & set(told["Results"])
    assert not any("9:00" in line for line in mine.lines if "Results" in line)
    # A search for closed ones is that search alone
    assert find_reminders(ws, get_default_user_id(ws), state="closed").closed_lately == []
