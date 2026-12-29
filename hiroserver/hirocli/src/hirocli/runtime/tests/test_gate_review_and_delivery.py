"""The hub's gate, its waiting list, its review, and delivery (Hiro Row 1 - Mind A, phase 6).

- No event reaches its route without passing the gate; what must wait goes to the gate's waiting list with one wake-up
  for its review, and its line names the rule that held it.
- A review judges what waits with the limits as they are then: it passes (and takes its route), waits again, or is
  dropped once it lost its value; its sender is told once it is settled. A review is the story ``core.gate_review``.
- A change of the limits makes the gate review at once.
- A held event whose send fails is tried again later, a set number of times, then settled failed.
- Delivery stops a second copy by its sending id, words the message in the character's voice (or the plain words when
  the character can't), keeps it in the core's chat marked as started by Hiro, and sends it on WhatsApp too when the
  person chose that.

The character's model and the channels are stand-ins: nothing beyond this computer is reached.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons import switchboard
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_now

from hirocli.domain import held_events, wake_ups
from hirocli.runtime.agent_manager import Written
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.runtime import speak as speak_module
from hirocli.runtime.delivery import ABOUT, INSTRUCTION, TEXT, USER, WHY, Delivery
from hirocli.runtime.event_hub import (
    DELIVERY,
    DROPPED,
    DUE_REMINDER,
    FAILED,
    HELD,
    MOST_TRIES,
    REMINDER_CHECK_IN,
    SENT,
    Event,
    EventHub,
)
from hirocli.runtime.permission_gate import PermissionGate, limits_changed
from hirocli.runtime.tests.send_lines import Taking, with_send_lines

pytestmark = pytest.mark.asyncio

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)


def _quiet_now() -> LimitsPreferences:
    """Quiet hours around now (an hour each side)."""
    now = utc_now()
    return OPEN.model_copy(update={"quiet_from": (now - timedelta(hours=1)).astimezone().strftime("%H:%M"),
                                   "quiet_to": (now + timedelta(hours=1)).astimezone().strftime("%H:%M")})


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


class _Limits:
    """Limits a test changes while the hub runs."""

    def __init__(self, value: LimitsPreferences) -> None:
        self.value = value

    def __call__(self) -> LimitsPreferences:
        return self.value


class _Route:
    """Delivery's stand-in: answers each event with the next scripted answer (sent by default)."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.answers: list[str] = []

    async def __call__(self, event: Event) -> str:
        self.events.append(event)
        return self.answers.pop(0) if self.answers else SENT


def _hub(ws: Path, limits: _Limits) -> tuple[EventHub, _Route, list[tuple[str, str, str]]]:
    hub = EventHub(gate=PermissionGate(ws, limits), workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    settled: list[tuple[str, str, str]] = []

    async def told(event: Event, what: str, words: str) -> None:
        settled.append((event.sending_id, what, words))

    hub.on_settled(REMINDER_CHECK_IN.name, told)
    return hub, route, settled


def _check_in(n: int = 1, **facts: Any) -> Event:
    return REMINDER_CHECK_IN.event(for_person="", sending_id=f"check_in:{n}:x", carries={"n": n}, **facts)


def _review_now(ws: Path) -> None:
    """Every held event's review moved to now."""
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE held_events SET review_at = ?", ("2000-01-01T00:00:00Z",))
        conn.commit()


async def test_a_check_in_in_quiet_hours_is_held_with_its_rule_and_one_wake_up(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="HUB")
    hub, route, _ = _hub(ws, _Limits(_quiet_now()))
    outcome = await hub.receive(_check_in())
    assert outcome.what == HELD and outcome.rule == "quiet_hours" and route.events == []
    [item] = held_events.held(ws)
    assert item.sending_id == "check_in:1:x" and "quiet hours, until" in item.rule
    wake = wake_ups.get(ws, held_events.GATE, held_events.REVIEW)
    assert wake is not None and wake.at == item.review_at.replace(microsecond=0)
    [line] = [r for r in caplog.records if "held" in r.getMessage()]
    assert line.levelno == logging.INFO and getattr(line, ATTRIBUTES)["gate_rule"] == "quiet_hours"
    # Held twice (sent again after a stop) is held once
    await hub.receive(_check_in())
    assert len(held_events.held(ws)) == 1


async def test_a_due_reminder_passes_the_gate_in_quiet_hours(ws: Path) -> None:
    hub, route, _ = _hub(ws, _Limits(_quiet_now()))
    outcome = await hub.receive(DUE_REMINDER.event(for_person="", sending_id="reminder:1:x"))
    assert (outcome.what, outcome.rule) == (SENT, "person_chose") and len(route.events) == 1


async def test_a_review_lets_what_waits_pass_once_the_rule_ends_and_tells_its_sender(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    from hiro_commons.logging_foundation import story

    caplog.set_level(logging.INFO)
    limits = _Limits(_quiet_now())
    hub, route, settled = _hub(ws, limits)
    await hub.receive(_check_in())
    limits.value = OPEN  # the quiet hours ended
    _review_now(ws)
    with story.begin("scheduler.wake"):
        await hub.review("review")
    assert [e.sending_id for e in route.events] == ["check_in:1:x"]
    assert settled == [("check_in:1:x", SENT, "no rule held it")]
    assert held_events.held(ws) == [] and wake_ups.get(ws, held_events.GATE, held_events.REVIEW) is None
    named = [r for r in caplog.records if getattr(r, ATTRIBUTES, {}).get("story.name") == "core.gate_review"]
    assert named and "Reviewing 1 held message" in getattr(named[0], ATTRIBUTES)["story.title"]
    assert any("1 held message(s) reviewed: 1 sent" in r.getMessage() for r in caplog.records)


async def test_a_review_holds_again_and_drops_what_lost_its_value(ws: Path) -> None:
    hub, route, settled = _hub(ws, _Limits(_quiet_now()))
    await hub.receive(_check_in(1))
    await hub.receive(_check_in(2, loses_value_at=utc_now() + timedelta(seconds=1)))
    _review_now(ws)
    with sqlite3.connect(str(data_db_path(ws))) as conn:  # the second one's value is gone by the review
        facts = json.loads(conn.execute("SELECT event FROM held_events WHERE sending_id = 'check_in:2:x'").fetchone()[0])
        facts["loses_value_at"] = "2000-01-01T00:00:00Z"
        conn.execute("UPDATE held_events SET event = ? WHERE sending_id = 'check_in:2:x'", (json.dumps(facts),))
        conn.commit()
    await hub.review("review")
    assert route.events == []
    assert [s[:2] for s in settled] == [("check_in:2:x", DROPPED)]
    [still] = held_events.held(ws)
    assert still.sending_id == "check_in:1:x" and still.review_at > utc_now()


async def test_a_change_of_the_limits_makes_the_gate_review_everything_at_once(ws: Path) -> None:
    limits = _Limits(_quiet_now())
    hub, route, settled = _hub(ws, limits)
    await hub.receive(_check_in())
    limits.value = OPEN  # the owner ends quiet hours
    await limits_changed(ws, {"limits.quiet_to": ("07:00", "08:00")})
    wake = wake_ups.get(ws, held_events.GATE, held_events.REVIEW)
    assert wake is not None and wake.at <= utc_now()
    await hub.review("review")
    assert [e.sending_id for e in route.events] == ["check_in:1:x"] and settled[0][1] == SENT


async def test_a_review_woken_before_anything_is_due_keeps_the_wake_up(ws: Path) -> None:
    """Found running it (December 5, 2026): a review that judged nothing left what it held with no wake-up at all."""
    hub, route, _ = _hub(ws, _Limits(_quiet_now()))
    await hub.receive(_check_in())
    wake_ups.set_job(ws, held_events.GATE, held_events.REVIEW, utc_now())  # woken early
    await hub.review("review")
    [item] = held_events.held(ws)
    wake = wake_ups.get(ws, held_events.GATE, held_events.REVIEW)
    assert route.events == [] and wake is not None and wake.at == item.review_at.replace(microsecond=0)


async def test_a_held_event_whose_send_fails_is_tried_again_then_settled_failed(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="HUB")
    limits = _Limits(_quiet_now())
    hub, route, settled = _hub(ws, limits)
    await hub.receive(_check_in())
    limits.value = OPEN
    route.answers = [FAILED] * MOST_TRIES
    for _ in range(MOST_TRIES - 1):
        _review_now(ws)
        await hub.review("review")
        assert settled == [] and len(held_events.held(ws)) == 1
    assert held_events.held(ws)[0].tries == MOST_TRIES - 1
    assert any("its send failed — tried again" in r.getMessage() for r in caplog.records)
    _review_now(ws)
    await hub.review("review")
    assert settled == [("check_in:1:x", FAILED, f"its send failed {MOST_TRIES} times")]
    assert held_events.held(ws) == []


# -- delivery --------------------------------------------------------------------------------------------------------


class _Agent:
    """The character's stand-in: writes what it is told (or fails), and keeps what is added to its thread."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.instructions: list[str] = []
        self.thread: list[tuple[int, str]] = []

    async def write_as_character(self, conversation_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        self.instructions.append(instruction)
        if self.fail:
            raise RuntimeError("Hiro has no chat model set")
        return Written("Hey! The dentist is in an hour.", "Hiro")

    async def add_sent_message(self, conversation_id: int, text: str) -> bool:
        self.thread.append((conversation_id, text))
        return True


class _Channels(Taking):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.handed: list[dict[str, Any]] = []

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        self.handed.append(frame)  # the app's copy
        return await super().hand_over(channel_name, frame)

    async def call_channel(self, channel: str, call: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        self.calls.append(params)
        return {}


def _delivery(ws: Path, agent: _Agent) -> tuple[Delivery, list[Any], _Channels]:
    channels = _Channels()

    async def emit(frame: Any) -> None: ...

    ctx = with_send_lines(SimpleNamespace(workspace_path=ws, agent_manager=agent), channels)
    return Delivery(ctx, emit), channels.handed, channels  # type: ignore[arg-type]


def _due(ws: Path, *, wording: bool = True) -> Event:
    carries = {USER: get_default_user_id(ws), TEXT: "Reminder: Dentist (Today, 3:00 PM)",
               INSTRUCTION: "Remind them of the dentist.", ABOUT: "Dentist", WHY: "Due reminder"}
    return DUE_REMINDER.event(for_person="", sending_id="reminder:7:2026-12-05T13:00:00Z", carries=carries,
                              wording=wording)


def _kept(ws: Path) -> list[dict[str, Any]]:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        rows = conn.execute("SELECT external_id, body, metadata FROM messages WHERE sender_type = 'agent'").fetchall()
    return [{"id": r[0], "body": r[1], "metadata": json.loads(r[2])} for r in rows]


async def _settle_tasks() -> None:
    import asyncio

    for _ in range(5):
        await asyncio.sleep(0)


async def test_delivery_words_sends_to_the_app_and_keeps_it_marked(ws: Path) -> None:
    agent = _Agent()
    delivery, frames, _channels = _delivery(ws, agent)
    assert await delivery.deliver(_due(ws)) == SENT
    await _settle_tasks()
    assert "Remind them of the dentist." in agent.instructions[0]
    [frame] = frames
    assert frame["content"][0]["body"] == "Hey! The dentist is in an hour."
    assert frame["routing"]["metadata"]["said"]["why"] == "Due reminder"
    [kept] = _kept(ws)
    assert kept["id"] == "reminder:7:2026-12-05T13:00:00Z" and kept["body"] == "Hey! The dentist is in an hour."
    assert kept["metadata"]["said"] == {"kind": "reminder", "by": "hiro", "started": True, "why": "Due reminder",
                                        "about": "Dentist"}
    # Hiro's next turn reads it from the chat (Ground B, phase 8): nothing is written to his copy


async def test_delivery_stops_a_second_copy_by_its_sending_id(ws: Path) -> None:
    agent = _Agent()
    delivery, frames, _ = _delivery(ws, agent)
    await delivery.deliver(_due(ws))
    assert await delivery.deliver(_due(ws)) == SENT
    assert len(frames) == 1 and len(_kept(ws)) == 1 and len(agent.instructions) == 1


async def test_delivery_sends_the_plain_words_when_the_character_cant(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="SPEAK")  # the one way to speak words it (Ground B, phase 8)
    delivery, frames, _ = _delivery(ws, _Agent(fail=True))
    assert await delivery.deliver(_due(ws)) == SENT
    assert frames[0]["content"][0]["body"] == "Reminder: Dentist (Today, 3:00 PM)"
    [line] = [r for r in caplog.records if "couldn't word" in r.getMessage()]
    assert line.levelno == logging.WARNING


async def test_a_plain_reminder_is_sent_with_no_ai_call(ws: Path) -> None:
    agent = _Agent()
    delivery, frames, _ = _delivery(ws, agent)
    await delivery.deliver(_due(ws, wording=False))
    assert agent.instructions == [] and frames[0]["content"][0]["body"].startswith("Reminder: Dentist")


async def test_delivery_reaches_the_core_chat_always_and_whatsapp_by_the_persons_choice(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.domain.people import add_person, update_person

    owner = add_person(ws, name="Michel", whatsapp="+20 100 000 0000", role_id="owner")
    with sqlite3.connect(str(data_db_path(ws))) as conn:  # the seeded chat user is the owner's
        conn.execute("UPDATE users SET person_id = ? WHERE id = ?", (owner.person_id, get_default_user_id(ws)))
        conn.commit()
    delivery, frames, channels = _delivery(ws, _Agent())
    event = Event(**{**_due(ws).__dict__, "for_person": owner.person_id})
    monkeypatch.setattr(speak_module.switchboard, "mode", lambda system: switchboard.REAL)
    assert await delivery.deliver(event) == SENT
    assert channels.calls == [{"to": "201000000000", "text": "Hey! The dentist is in an hour.",
                               "message_id": event.sending_id}] and len(frames) == 1
    assert _kept(ws)[0]["metadata"]["sent_to"] == ["whatsapp", "app"]
    # No reminders on WhatsApp, their choice: the core's chat only
    update_person(ws, owner.person_id, whatsapp_reminders=False)
    other = Event(**{**event.__dict__, "sending_id": "reminder:8:x"})
    assert await delivery.deliver(other) == SENT
    assert len(channels.calls) == 1 and len(frames) == 2
    # A test environment's WhatsApp off changes nothing for the core's chat
    update_person(ws, owner.person_id, whatsapp_reminders=True)
    monkeypatch.setattr(speak_module.switchboard, "mode", lambda system: switchboard.OFF)
    third = Event(**{**event.__dict__, "sending_id": "reminder:9:x"})
    assert await delivery.deliver(third) == SENT
    assert [k["id"] for k in _kept(ws)] == [event.sending_id, other.sending_id, third.sending_id]


async def test_delivery_fails_when_the_core_chat_cant_keep_it_and_nothing_else_took_it(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from hirocli.domain import message_store

    async def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    caplog.set_level(logging.WARNING, logger="DELIVERY")
    monkeypatch.setattr(message_store, "save_message", refuse)
    delivery, _frames, _ = _delivery(ws, _Agent())
    assert await delivery.deliver(_due(ws)) == FAILED
    assert any(r.levelno == logging.WARNING and "couldn't keep it" in r.getMessage() for r in caplog.records)


async def test_an_event_keeps_its_facts_in_the_waiting_list() -> None:
    event = _check_in(3, pressing="strong", loses_value_at=datetime(2026, 12, 6, 7, 0).astimezone())
    assert Event.from_json(event.to_json()) == event


async def test_what_hiro_says_on_his_own_sets_the_conversations_memory_extraction_job(ws: Path) -> None:
    """Read once the conversation is quiet, so the days Hiro spoke of a thing count even with no answer (Mind B)."""
    import asyncio

    from hirocli.domain.memory_ingest_cursor import get_read_to, save_purpose
    from hirocli.services.memory.extraction_jobs import PART

    delivery, _frames, _channels = _delivery(ws, _Agent())
    assert await delivery.deliver(_due(ws)) == SENT
    [kept] = _kept(ws)
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conversation = conn.execute("SELECT channel_id FROM messages WHERE external_id = ?", (kept["id"],)).fetchone()[0]
    job = await asyncio.to_thread(wake_ups.get, ws, PART, save_purpose(conversation))
    assert job is not None and job.at > utc_now()  # when the conversation will have been quiet
    # its first bookmark is just before the reminder: the reminder itself is read
    assert (await asyncio.to_thread(get_read_to, ws, conversation))["last_read_id"] != kept["id"]
