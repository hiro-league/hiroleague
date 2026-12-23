"""Hiro speaks first for a due reminder (Hiro Row 1 - Mind A, phase 6): the reminder keeper brings a reminder up at its
moments, through the event hub and the permission gate, to delivery.

- A reminder's sending wake-ups follow its fields: its earliest early alert, then its time; a check-in the agent
  planned; none once it is closed. A moment already past when it got its time is never sent.
- A due reminder is sent by code at its time with no AI call of its own, and always passes the gate, at any hour; a
  check-in is held to the limits (in the gate's waiting list, never in the reminder), unless its importance is strong.
- The same moment of the same reminder is never sent twice; a send that fails is tried again after a wait that grows,
  then recorded failed.
- A reminder due while Hiro was off is sent when it is back, and the character is told when it was due and the time
  now (no fixed rule says "late"); one that lost its value is not sent, and its record says so.
- Each is the story ``core.reminder_due``, titled with the reminder, the person and what became of it.

Delivery is a stand-in that answers what each test scripts: nothing is worded or sent.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation import story
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import held_events, wake_ups
from hirocli.domain import reminders as store
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.domain.reminders import KEEPER, ReminderFields, check_in_purpose, due_purpose
from hirocli.runtime.delivery import INSTRUCTION, TEXT
from hirocli.runtime.event_hub import DELIVERY, DUE_REMINDER, FAILED, REMINDER_CHECK_IN, SENT, Event, EventHub
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.runtime.preferences_runtime import preferences_runtime_for
from hirocli.services.reminders.keeper import MOST_TRIES, ReminderKeeper, due_event

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)


def _quiet_now() -> LimitsPreferences:
    now = utc_now()
    return OPEN.model_copy(update={"quiet_from": (now - timedelta(hours=1)).astimezone().strftime("%H:%M"),
                                   "quiet_to": (now + timedelta(hours=1)).astimezone().strftime("%H:%M")})


class _Limits:
    def __init__(self, value: LimitsPreferences) -> None:
        self.value = value

    def __call__(self) -> LimitsPreferences:
        return self.value


class _Delivery:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.answers: list[str] = []

    async def __call__(self, event: Event) -> str:
        self.events.append(event)
        return self.answers.pop(0) if self.answers else SENT


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _keeper(ws: Path, limits: LimitsPreferences = OPEN) -> tuple[ReminderKeeper, _Delivery, _Limits, EventHub]:
    chosen = _Limits(limits)
    hub = EventHub(gate=PermissionGate(ws, chosen), workspace_path=ws)
    delivery = _Delivery()
    hub.route(DELIVERY, delivery)
    return ReminderKeeper(ws, hub), delivery, chosen, hub


def _at(days: int, clock: str) -> tuple[str, str, datetime]:
    """(date, time, the moment in UTC) ``days`` from today at ``clock``, the house's time."""
    day = datetime.now().astimezone().date() + timedelta(days=days)
    hour, minute = (int(x) for x in clock.split(":"))
    return day.isoformat(), clock, datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(UTC)


def _add(ws: Path, title: str = "Dentist", **kw: Any) -> store.Reminder:
    fields = ReminderFields(title=title, prompt=kw.pop("prompt", f"{title}, at the clinic."), **kw)
    return store.add(ws, get_default_user_id(ws), fields, by_whom="hiro")


def _wake(ws: Path, purpose: str) -> datetime | None:
    found = wake_ups.get(ws, KEEPER, purpose)
    return found.at if found else None


def _records(ws: Path, rid: int, what: str) -> list[store.ReminderRecord]:
    return [r for r in store.records(ws, rid) if r.what == what]


def _back_date(ws: Path, rid: int, when: datetime) -> None:
    """The reminder got its time at ``when`` (a moment since then is still to send), its wake-ups set again."""
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE reminders SET updated_at = ? WHERE id = ?", (utc_iso(when), rid))
        conn.commit()
    store.plan_sendings(ws, rid)


def test_the_wake_ups_follow_the_alerts_then_its_time_then_go(ws: Path) -> None:
    date, time, moment = _at(2, "15:00")
    r = _add(ws, date=date, time=time, early_alerts=[60])
    assert _wake(ws, due_purpose(r.id)) == moment - timedelta(hours=1)
    store.record_sending(ws, r.id, "sent", moment - timedelta(hours=1))
    assert _wake(ws, due_purpose(r.id)) == moment
    store.close(ws, r.id, "done", by_whom="hiro")
    assert _wake(ws, due_purpose(r.id)) is None


def test_a_day_with_no_time_is_brought_up_when_its_part_of_the_day_starts(ws: Path) -> None:
    date, _, morning = _at(3, "06:00")
    _, _, evening = _at(3, "17:00")
    assert _wake(ws, due_purpose(_add(ws, "Bill", date=date).id)) == morning
    assert _wake(ws, due_purpose(_add(ws, "Call", date=date, part_of_day="evening").id)) == evening
    preferences_runtime_for(ws).change(lambda p: setattr(p.reminders.parts_of_day, "morning", "08:30"))
    later = _add(ws, "Milk", date=date)
    assert _wake(ws, due_purpose(later.id)) == _at(3, "08:30")[2]


def test_no_wake_up_for_a_moment_already_past_nor_for_no_date(ws: Path) -> None:
    date, time, _ = _at(-1, "10:00")
    assert _wake(ws, due_purpose(_add(ws, "Past", date=date, time=time).id)) is None
    assert _wake(ws, due_purpose(_add(ws, "Someday").id)) is None


def test_a_due_reminder_is_sent_at_its_time_in_quiet_hours_with_its_story(
        ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    date, time, moment = _at(1, "15:00")
    r = _add(ws, date=date, time=time, early_alerts=[60])
    keeper, delivery, _, _ = _keeper(ws, _quiet_now())
    with story.begin("scheduler.wake"):
        asyncio.run(keeper.bring_up(r.id, now=moment - timedelta(minutes=59)))
    [event] = delivery.events
    assert event.kind == DUE_REMINDER.name and event.wants_wording and event.pressing == "medium"
    assert event.carries[TEXT] == f"Reminder: Dentist, in 1 hour ({store.when_words(r)})"
    assert event.sending_id == f"reminder:{r.id}:{store.stamp(moment - timedelta(hours=1))}"
    assert [x.moment for x in _records(ws, r.id, "sent")] == [store.stamp(moment - timedelta(hours=1))]
    assert _wake(ws, due_purpose(r.id)) == moment
    named = [x for x in caplog.records if getattr(x, ATTRIBUTES, {}).get("story.name") == "core.reminder_due"]
    assert named and getattr(named[0], ATTRIBUTES)["story.title"] == "Early alert: Dentist for the owner"
    assert any(getattr(x, ATTRIBUTES, {}).get("story.title") == "Early alert: Dentist for the owner: sent"
               for x in caplog.records)


def test_the_same_moment_is_never_sent_twice(ws: Path) -> None:
    date, time, moment = _at(1, "15:00")
    r = _add(ws, date=date, time=time)
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.bring_up(r.id, now=moment + timedelta(seconds=5)))
    asyncio.run(keeper.bring_up(r.id, now=moment + timedelta(seconds=6)))  # run again, as after a stop
    assert len(delivery.events) == 1 and len(_records(ws, r.id, "sent")) == 1
    assert _wake(ws, due_purpose(r.id)) is None


def test_a_plain_reminder_and_wording_off_ask_for_no_wording(ws: Path) -> None:
    date, time, moment = _at(1, "15:00")
    plain = _add(ws, "Bins", date=date, time=time, follow_up=False)
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.bring_up(plain.id, now=moment))
    preferences_runtime_for(ws).change(lambda p: setattr(p.reminders, "wording", False))
    other = _add(ws, "Plants", date=date, time=time)
    asyncio.run(keeper.bring_up(other.id, now=moment))
    assert [e.wants_wording for e in delivery.events] == [False, False]


def test_a_reminder_hiro_kept_by_itself_goes_to_the_gate_as_implicit(ws: Path) -> None:
    date, time, moment = _at(1, "15:00")
    asked = _add(ws, "Rent", date=date, time=time)
    kept = _add(ws, "Results", date=date, time=time, asked_by="hiro")
    events = [due_event([(r, store.Moment(at=moment, alert_min=0))], utc_now(), person="", wording=True)
              for r in (asked, kept)]
    assert [e.explicit for e in events] == [True, False]


def test_a_send_that_fails_is_tried_again_then_recorded_failed(ws: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="REMINDERS.KEEPER")
    date, time, moment = _at(1, "15:00")
    r = _add(ws, date=date, time=time)
    keeper, delivery, _, _ = _keeper(ws)
    delivery.answers = [FAILED] * MOST_TRIES
    asyncio.run(keeper.bring_up(r.id, now=moment))
    again = _wake(ws, due_purpose(r.id))
    assert again is not None and timedelta(seconds=50) < again - utc_now() <= timedelta(minutes=1)
    assert len(_records(ws, r.id, "tried")) == 1 and _records(ws, r.id, "failed") == []
    for _ in range(MOST_TRIES - 1):
        asyncio.run(keeper.bring_up(r.id, now=moment))
    assert len(delivery.events) == MOST_TRIES
    assert [x.detail for x in _records(ws, r.id, "failed")] == [f"tried {MOST_TRIES} times"]
    assert _wake(ws, due_purpose(r.id)) is None
    assert any(x.levelno == logging.WARNING and "recorded failed" in x.getMessage() for x in caplog.records)
    assert store.history_words(_records(ws, r.id, "failed")[0]) == f"Not sent: the message failed: tried {MOST_TRIES} " \
                                                                     "times"


def test_a_reminder_due_while_hiro_was_off_tells_the_character_when_it_was_due(ws: Path) -> None:
    now = utc_now()
    moment = (now - timedelta(hours=1)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    r = _add(ws, date=local.date().isoformat(), time=local.strftime("%H:%M"))
    _back_date(ws, r.id, moment - timedelta(days=1))
    assert _wake(ws, due_purpose(r.id)) == moment  # passed while off: it runs once, at start
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.bring_up(r.id))
    carries = delivery.events[0].carries
    assert "late" not in carries[TEXT]  # the plain words give its time; the character judges a delay
    assert "It was due at" in carries[INSTRUCTION] and "it is now" in carries[INSTRUCTION]
    assert "due at Today" not in carries[INSTRUCTION]  # the character copied "Today, 2:04 AM" into its message
    assert len(_records(ws, r.id, "sent")) == 1


def test_one_that_lost_its_value_is_not_sent_and_its_record_says_so(ws: Path) -> None:
    moment = (utc_now() - timedelta(hours=13)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    r = _add(ws, date=local.date().isoformat(), time=local.strftime("%H:%M"))
    _back_date(ws, r.id, moment - timedelta(days=1))
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.bring_up(r.id))
    assert delivery.events == []
    [record] = _records(ws, r.id, "not_sent")
    assert "it lost its value" in record.detail and store.history_words(record).startswith("Not sent: it lost")
    assert _wake(ws, due_purpose(r.id)) is None


def _with_check_in(ws: Path, importance: str = "medium", next_look: str = "",
                   ahead: timedelta = timedelta(hours=2), **kw: Any) -> tuple[store.Reminder, datetime]:
    date, time, _ = _at(3, "15:00")
    r = _add(ws, date=date, time=time, importance=importance, **kw)
    at = (utc_now() + ahead).replace(microsecond=0)
    kept = store.apply_look(ws, r, "check_in", check_in_at=utc_iso(at), check_in_note="Did you book the taxi?",
                            next_look=next_look)
    assert kept is not None
    return kept, at


def test_a_check_in_in_quiet_hours_waits_in_the_gates_list_then_is_sent(ws: Path) -> None:
    r, at = _with_check_in(ws)
    assert _wake(ws, check_in_purpose(r.id)) == at
    keeper, delivery, limits, hub = _keeper(ws, _quiet_now())
    asyncio.run(keeper.check_in(r.id, now=at))
    assert delivery.events == []
    [held] = _records(ws, r.id, "held")
    assert "quiet hours" in held.detail and _wake(ws, check_in_purpose(r.id)) is None
    [waiting] = held_events.held(ws)
    assert waiting.kind == REMINDER_CHECK_IN.name and store.get(ws, r.id).check_in_at  # nothing moved to the reminder
    limits.value = OPEN  # quiet hours over: the review lets it pass, and the keeper is told
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE held_events SET review_at = '2000-01-01T00:00:00Z'")
        conn.commit()
    asyncio.run(hub.review("review"))
    [event] = delivery.events
    assert event.carries[TEXT] == "Did you book the taxi?" and event.chosen_by == "hiro"
    assert [x.moment for x in _records(ws, r.id, "sent")] == [store.stamp(at)]


def test_a_strong_check_in_passes_in_quiet_hours(ws: Path) -> None:
    r, at = _with_check_in(ws, importance="strong")
    keeper, delivery, _, _ = _keeper(ws, _quiet_now())
    asyncio.run(keeper.check_in(r.id, now=at))
    assert len(delivery.events) == 1 and len(_records(ws, r.id, "sent")) == 1


# -- what a check-in leaves behind --------------------------------------------------------------------------------------


def _closed(ws: Path, r: store.Reminder) -> bool:
    """Whether the keeper closed it as done: its state, its one record, and nothing of it left to wake for."""
    now = store.get(ws, r.id)
    assert now is not None
    done = [x.by_whom for x in _records(ws, r.id, "done")]
    assert done == (["keeper"] if now.status == "done" else []) and bool(now.closed_at) == (now.status == "done")
    return now.status == "done" and _wake(ws, check_in_purpose(r.id)) is None and _wake(ws, due_purpose(r.id)) is None


def _review(ws: Path, hub: EventHub) -> None:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE held_events SET review_at = '2000-01-01T00:00:00Z'")
        conn.commit()
    asyncio.run(hub.review("review"))


def test_hiros_own_idea_closes_once_its_check_in_was_sent(ws: Path) -> None:
    """A fix: with no next look nothing read it again, and it stayed open for good."""
    r, at = _with_check_in(ws, asked_by="hiro")
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.check_in(r.id, now=at))
    assert len(delivery.events) == 1 and len(_records(ws, r.id, "sent")) == 1 and _closed(ws, r)


def test_hiros_own_idea_closes_when_its_check_in_never_went_out(ws: Path) -> None:
    # Hiro was off at its moment, and it lost its value meanwhile
    lost, _ = _with_check_in(ws, asked_by="hiro", ahead=-store.CHECK_IN_KEEPS_VALUE - timedelta(minutes=1))
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.check_in(lost.id))
    assert delivery.events == [] and len(_records(ws, lost.id, "not_sent")) == 1 and _closed(ws, lost)
    # A message that fails is tried again: it closes with the last try, not before
    failing, at = _with_check_in(ws, asked_by="hiro")
    delivery.answers = [FAILED] * MOST_TRIES
    for _ in range(MOST_TRIES):
        assert not _closed(ws, failing)
        asyncio.run(keeper.check_in(failing.id, now=at + timedelta(hours=1)))
    assert len(_records(ws, failing.id, "failed")) == 1 and _closed(ws, failing)


def test_hiros_own_idea_stays_open_while_the_gate_holds_its_check_in(ws: Path) -> None:
    r, at = _with_check_in(ws, asked_by="hiro")
    keeper, delivery, limits, hub = _keeper(ws, _quiet_now())
    asyncio.run(keeper.check_in(r.id, now=at))
    assert len(_records(ws, r.id, "held")) == 1 and not _closed(ws, r)  # it may still be sent
    limits.value = OPEN
    _review(ws, hub)
    assert len(delivery.events) == 1 and _closed(ws, r)


def test_a_check_in_never_closes_what_the_person_asked_for_nor_what_has_a_next_look(ws: Path) -> None:
    keeper, delivery, _, _ = _keeper(ws)
    asked, at = _with_check_in(ws)
    asyncio.run(keeper.check_in(asked.id, now=at))
    read_again, at = _with_check_in(ws, asked_by="hiro", next_look=utc_iso(at + timedelta(days=2)))
    asyncio.run(keeper.check_in(read_again.id, now=at))
    assert len(delivery.events) == 2
    assert [store.get(ws, r.id).status for r in (asked, read_again)] == ["open", "open"]  # type: ignore[union-attr]
    # One whose check-in moved: the old moment's record says nothing of the new one
    moved, at = _with_check_in(ws, asked_by="hiro")
    store.record_sending(ws, moved.id, "sent", at - timedelta(days=1))
    assert not _closed(ws, moved)


def test_the_wake_ups_are_set_again_at_start(ws: Path) -> None:
    date, time, moment = _at(1, "15:00")
    r = _add(ws, date=date, time=time)
    wake_ups.remove(ws, KEEPER, due_purpose(r.id))
    asyncio.run(ReminderKeeper(ws).prepare())
    assert _wake(ws, due_purpose(r.id)) == moment
