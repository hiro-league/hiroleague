"""What the parts record for the Events page as they work (Hiro Row 1 - Mind A).

- The hub keeps one row per event: its facts, every rule the gate read with its answer, each part's step; delivery
  adds its step (its AI call through the gate, what it sent) and how the event ended.
- An event held at the gate and passed at a review keeps the rule that held it, adds the review's judgement and the
  scheduler's step (the review runs inside the gate's wake-up), and delivery's outcome.
- The scheduler keeps each wake-up it ran, in its story, done or failed.
- Recording never breaks what it records: a write that fails is one warning, and the event still takes its route.

The character's model is a stand-in: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons.timestamps import utc_now

from hirocli.domain import held_events, mind_records, wake_ups
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.runtime.agent_manager import Written
from hirocli.runtime.delivery import ABOUT, INSTRUCTION, TEXT, USER, WHY, Delivery
from hirocli.runtime.event_hub import DELIVERY, DUE_REMINDER, REMINDER_CHECK_IN, SENT, EventHub
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.runtime.scheduler import Scheduler
from hirocli.services.ai_ask import gate as ai_gate
from hirocli.runtime.tests.send_lines import with_send_lines

pytestmark = pytest.mark.asyncio

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


class _Agent:
    """The character: its one call goes through the AI gate's count, as a real model's does."""

    def __init__(self, ws: Path) -> None:
        self.ws = ws

    async def write_as_character(self, conversation_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        ai_gate.record(self.ws, ai_gate.Payer("chat"), kind="question", model_id="openai:gpt-test", tokens_in=480,
                       tokens_out=40, cost=0.0004)
        return Written("The dentist is in an hour.", "Hiro")

    async def add_sent_message(self, conversation_id: int, text: str) -> bool:
        return True


def _hub(ws: Path, limits: LimitsPreferences = OPEN) -> EventHub:
    async def emit(_frame: Any) -> None:
        return None

    ctx = with_send_lines(SimpleNamespace(workspace_path=ws, agent_manager=_Agent(ws)))
    hub = EventHub(gate=PermissionGate(ws, lambda: limits), workspace_path=ws)
    hub.route(DELIVERY, Delivery(ctx, emit).deliver)  # type: ignore[arg-type]
    return hub


def _carries(ws: Path) -> dict[str, Any]:
    return {USER: get_default_user_id(ws), TEXT: "Reminder: Dentist", INSTRUCTION: "Remind them of the dentist.",
            ABOUT: "Dentist", WHY: "Due reminder"}


def _row(ws: Path, sending_id: str) -> dict[str, Any]:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM hub_events WHERE sending_id = ?", (sending_id,)).fetchone()
    assert row is not None
    out = dict(row)
    out["judgements"], out["steps"] = json.loads(out["judgements"]), json.loads(out["steps"])
    return out


async def test_an_event_is_kept_with_the_gates_every_rule_and_each_parts_step(ws: Path) -> None:
    hub = _hub(ws)
    reminder_step = mind_records.step(mind_records.REMINDERS, utc_now(), 4, [("Reminder", "Dentist")],
                                      [("Event", "Due reminder, to be worded")])
    outcome = await hub.receive(DUE_REMINDER.event(for_person="", sending_id="reminder:7:x", carries=_carries(ws)),
                                before=[reminder_step])
    assert outcome.what == SENT
    ai_gate.flush()
    row = _row(ws, "reminder:7:x")
    assert (row["kind_label"], row["about"], row["verdict"], row["route"]) == ("Due reminder", "Dentist", "passed",
                                                                               "delivery")
    assert row["rule"] == "A moment the person chose"
    assert row["outcome"] == "Sent to the app, in the character's words"
    assert [s["part"] for s in row["steps"]] == ["reminders", "hub", "gate", "delivery"]
    [judged] = row["judgements"]
    # Still worth sending, a notice of the house, then the person chose
    assert [c["answer"] for c in judged["checks"]] == ["next", "next", "pass"] and judged["verdict"] == "pass"
    delivered = row["steps"][-1]
    assert delivered["ai"] == {"model": "openai:gpt-test", "calls": 1, "tokens_in": 480, "tokens_out": 40,
                               "cost": 0.0004}
    assert {"label": "Text", "value": "The dentist is in an hour."} in delivered["gave_out"]


async def test_held_then_passed_at_a_review_keeps_the_rule_that_held_it(ws: Path) -> None:
    now = utc_now()
    quiet = OPEN.model_copy(update={"quiet_from": (now - timedelta(hours=1)).astimezone().strftime("%H:%M"),
                                    "quiet_to": (now + timedelta(hours=1)).astimezone().strftime("%H:%M")})
    limits = SimpleNamespace(value=quiet)
    hub = EventHub(gate=PermissionGate(ws, lambda: limits.value), workspace_path=ws)

    async def emit(_frame: Any) -> None:
        return None

    ctx = with_send_lines(SimpleNamespace(workspace_path=ws, agent_manager=_Agent(ws)))
    hub.route(DELIVERY, Delivery(ctx, emit).deliver)  # type: ignore[arg-type]
    event = REMINDER_CHECK_IN.event(for_person="", sending_id="check_in:3:x", carries=_carries(ws))
    await hub.receive(event)
    held = _row(ws, "check_in:3:x")
    assert (held["verdict"], held["rule"]) == ("held", "Quiet hours") and held["outcome"].startswith("Held: quiet")
    # The quiet hours end; the review runs inside the gate's wake-up, as the scheduler runs it
    limits.value = OPEN
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE held_events SET review_at = ?", ("2000-01-01T00:00:00Z",))
        conn.commit()
    with mind_records.woken(mind_records.Woken(held_events.GATE, held_events.REVIEW, now, now)):
        await hub.review("review")
    ai_gate.flush()
    row = _row(ws, "check_in:3:x")
    assert (row["verdict"], row["rule"]) == ("passed", "Quiet hours")
    assert row["outcome"] == "Sent to the app, in the character's words"
    assert [j["verdict"] for j in row["judgements"]] == ["wait", "pass"]
    assert [s["part"] for s in row["steps"]] == ["hub", "gate", "scheduler", "gate", "delivery"]
    assert {"label": "Set by", "value": "Permission gate"} in row["steps"][2]["took_in"]


async def test_a_record_that_fails_is_one_warning_and_the_event_still_goes(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="MIND.RECORDS")

    def locked(*_a: Any, **_k: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(mind_records, "record_event", locked)
    outcome = await _hub(ws).receive(DUE_REMINDER.event(for_person="", sending_id="reminder:8:x",
                                                        carries=_carries(ws)))
    ai_gate.flush()
    assert outcome.what == SENT
    lines = [r for r in caplog.records if r.name == "MIND.RECORDS"]
    assert [(r.levelno, r.getMessage()) for r in lines] == [
        (logging.WARNING, "⚠️ Events page: an event wasn't recorded — OperationalError")]


async def test_the_scheduler_keeps_each_wake_up_it_ran_in_its_story(ws: Path) -> None:
    from hirocli.domain.events import get_domain_event_bus

    seen: list[Any] = []

    async def part(run: Any) -> None:
        seen.append(mind_records.current_wake())
        if run.purpose == "bad":
            raise RuntimeError("the part failed")

    bus = get_domain_event_bus()
    bus.attach_loop(asyncio.get_running_loop())
    stop = asyncio.Event()
    scheduler = Scheduler(ws, stop)
    scheduler.register("test", part, label="Test")
    wake_ups.set_job(ws, "test", "good", utc_now() - timedelta(minutes=1))
    wake_ups.set_job(ws, "test", "bad", utc_now() - timedelta(minutes=1))
    running = asyncio.create_task(scheduler.run())
    try:
        for _ in range(250):
            with sqlite3.connect(str(data_db_path(ws))) as conn:
                if conn.execute("SELECT COUNT(*) FROM wake_up_runs").fetchone()[0] >= 2:
                    break
            await asyncio.sleep(0.02)
    finally:
        stop.set()
        await asyncio.wait_for(running, timeout=5)
        bus.detach_loop()
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        runs = dict(conn.execute("SELECT purpose, outcome || '|' || words || '|' || story_id FROM wake_up_runs"))
    assert runs["good"].startswith("done||") and len(runs["good"].split("|")[2]) == 32
    assert runs["bad"].startswith("failed|Tried again in 1 min|")
    assert {w.purpose for w in seen if w is not None} == {"good", "bad"}
