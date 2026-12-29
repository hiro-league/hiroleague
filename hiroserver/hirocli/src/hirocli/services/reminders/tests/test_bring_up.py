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
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation import story
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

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
from hirocli.services.reminders import keeper as keeper_module
from hirocli.services.reminders.agent import LookAnswer, LookItem
from hirocli.services.reminders.keeper import MOST_TRIES, ReminderKeeper, _clock_words, due_event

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


# -- a look and a check-in never cross -----------------------------------------------------------------------------------


@pytest.fixture
def looks(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The reminders the reminder agent was given at a look. It plans the same question again for each, as it did."""
    given: list[int] = []

    async def look(_path: Path, *, reminders: list[Any], now: datetime, **_kw: Any) -> LookAnswer:
        given.extend(r.id for r, _ in reminders)
        return LookAnswer(reminders=[LookItem(reminder_id=r.id, outcome="check_in", check_in_note=r.check_in_note,
                                              check_in_at=(now + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"))
                                     for r, _ in reminders])

    monkeypatch.setattr("hirocli.services.reminders.agent.look", look)
    return given


def _look_wake(ws: Path) -> datetime | None:
    return _wake(ws, store.look_purpose(get_default_user_id(ws)))


def test_a_look_and_a_check_in_at_one_moment_send_one_message(ws: Path, looks: list[int]) -> None:
    """A fix: at 7 PM both ran, the look read the reminder before the sending was recorded, and the person was asked the
    same question that evening and again in the morning."""
    at = utc_now().replace(microsecond=0)
    r, _ = _with_check_in(ws, ahead=timedelta(), next_look=utc_iso(at))
    keeper, delivery, _, _ = _keeper(ws)

    async def both() -> None:
        await asyncio.gather(keeper.look(r.user_id), keeper.check_in(r.id))

    asyncio.run(both())
    assert len(delivery.events) == 1 and looks == []
    after = store.get(ws, r.id)
    assert after is not None and _look_wake(ws) == store.next_moment(utc_now())
    assert after.next_look == utc_iso(store.next_moment(utc_now()))
    asyncio.run(keeper.look(r.user_id, now=store.next_moment(utc_now())))
    assert looks == [r.id]  # it comes back, and knows the question went out


def _meanwhile(monkeypatch: pytest.MonkeyPatch, step: str, other: Callable[[], object]) -> threading.Thread:
    """At the store's first ``step``, ``other`` writes from another thread, given time to finish if nothing holds it."""
    real, thread = getattr(store, step), threading.Thread(target=other)

    def stepped(*args: Any) -> Any:
        found = real(*args)
        if thread.ident is None:
            thread.start()
            thread.join(1)
        return found

    monkeypatch.setattr(store, step, stepped)
    return thread


def test_a_look_planned_while_a_sending_is_recorded_never_writes_over_it(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fix: the plan had read the check-in as still on its way, so the look came a day late."""
    at = utc_now().replace(microsecond=0)
    r, _ = _with_check_in(ws, ahead=timedelta(), next_look=utc_iso(at))
    sending = _meanwhile(monkeypatch, "_looks_in", lambda: store.record_sending(ws, r.id, "sent", at))
    store.plan_look(ws, r.user_id)
    sending.join()
    after = store.get(ws, r.id)
    assert after is not None and _look_wake(ws) == parse_iso8601_utc(after.next_look) < at + timedelta(days=1)


def test_a_persons_change_made_while_a_look_is_kept_stays(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _add(ws, follow_up=True, next_look=utc_iso(utc_now()))
    theirs = ReminderFields(title="Dentist", prompt="Dentist, moved to Sunday.")
    change = _meanwhile(monkeypatch, "_to_row", lambda: store.change(ws, r.id, theirs, by_whom="owner"))
    store.apply_look(ws, r, "changed", fields=ReminderFields(title="Dentist", prompt="Dentist, says the agent."))
    change.join()
    after = store.get(ws, r.id)
    assert after is not None and after.prompt == theirs.prompt


def test_a_check_in_the_gate_holds_isnt_planned_again_and_the_look_comes_back_after(ws: Path, looks: list[int]) -> None:
    at = utc_now().replace(microsecond=0)
    r, _ = _with_check_in(ws, ahead=timedelta(), next_look=utc_iso(at))
    keeper, delivery, limits, hub = _keeper(ws, _quiet_now())
    asyncio.run(keeper.check_in(r.id))
    asyncio.run(keeper.look(r.user_id))
    assert len(_records(ws, r.id, "held")) == 1 and looks == [] and delivery.events == []
    # The server restarts while it is held: there is still a look, after the last moment the check-in could be sent
    last = store.next_moment(at + store.CHECK_IN_KEEPS_VALUE)
    wake_ups.remove(ws, KEEPER, store.look_purpose(r.user_id))
    asyncio.run(_keeper(ws)[0].prepare())
    assert _look_wake(ws) == last
    limits.value = OPEN
    _review(ws, hub)
    assert len(delivery.events) == 1 and _look_wake(ws) == store.next_moment(utc_now())
    asyncio.run(keeper.look(r.user_id, now=store.next_moment(utc_now())))
    assert looks == [r.id] and len(delivery.events) == 1


def test_no_look_reads_a_check_in_still_planned_or_tried_again(ws: Path, looks: list[int]) -> None:
    r, at = _with_check_in(ws, next_look=utc_iso(utc_now()))
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.look(r.user_id))  # planned
    delivery.answers = [FAILED] * MOST_TRIES
    for _ in range(MOST_TRIES):
        asyncio.run(keeper.look(r.user_id, now=at + timedelta(hours=1)))
        asyncio.run(keeper.check_in(r.id, now=at + timedelta(hours=1)))
    assert looks == [] and len(_records(ws, r.id, "failed")) == 1
    asyncio.run(keeper.look(r.user_id, now=store.next_moment(at)))
    assert looks == [r.id]


def test_a_check_in_nothing_ever_settles_never_leaves_its_reminder_without_a_look(ws: Path, looks: list[int]) -> None:
    r, at = _with_check_in(ws, next_look=utc_iso(utc_now()))
    store.record_sending(ws, r.id, "held", at)  # and its held message is lost
    keeper, _, _, _ = _keeper(ws)
    last = store.next_moment(at + store.CHECK_IN_KEEPS_VALUE)
    assert _look_wake(ws) == last
    asyncio.run(keeper.look(r.user_id, now=last - timedelta(minutes=1)))
    assert looks == []
    asyncio.run(keeper.look(r.user_id, now=last))
    assert looks == [r.id]


def test_a_next_look_still_ahead_stays_where_it_is_once_the_check_in_is_over(ws: Path) -> None:
    far = (utc_now() + timedelta(days=9)).replace(microsecond=0)
    r, at = _with_check_in(ws, next_look=utc_iso(far))
    asyncio.run(_keeper(ws)[0].check_in(r.id, now=at))
    assert _look_wake(ws) == far


# -- what a check-in is told about the time ------------------------------------------------------------------------------


def _written(ws: Path, r: store.Reminder, when: datetime) -> None:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE reminder_records SET created_at = ? WHERE reminder_id = ? AND what = 'check_in'",
                     (utc_iso(when), r.id))
        conn.commit()


def test_a_check_in_says_when_what_to_ask_was_written_and_the_time_now(ws: Path) -> None:
    """A fix: "how did it go this morning?", written at 8 AM, was said as it stood at 1 PM."""
    r, _ = _with_check_in(ws, asked_by="hiro")
    _, _, morning = _at(1, "08:00")
    _, _, noon = _at(1, "13:00")
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE reminders SET check_in_at = ? WHERE id = ?", (utc_iso(noon), r.id))
        conn.execute("UPDATE reminder_records SET moment = ? WHERE what = 'check_in'", (utc_iso(noon),))
        conn.commit()
    _written(ws, r, morning)
    keeper, delivery, _, _ = _keeper(ws)
    asyncio.run(keeper.check_in(r.id, now=noon))
    told = delivery.events[0].carries[INSTRUCTION]
    assert "\nWhat to ask was written at 8:00 AM; it is now 1:00 PM: say it as it stands now.\nThey did not ask" in told


def test_a_check_in_held_overnight_is_told_as_it_stands_when_it_is_written(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """A fix: one held in the evening still read "(Today, 10:00 AM)" of the day before the next morning."""
    date, time, _ = _at(0, "10:00")
    now = utc_now().replace(microsecond=0)
    r = _add(ws, date=date, time=time)
    store.apply_look(ws, r, "check_in", check_in_at=utc_iso(now), check_in_note="How did it go?")
    keeper, delivery, limits, hub = _keeper(ws, _quiet_now())
    asyncio.run(keeper.check_in(r.id))
    [held] = held_events.held(ws)
    assert "(Today, 10:00 AM)" in Event.from_json(held.event).carries[INSTRUCTION]
    limits.value = OPEN
    later = now + timedelta(days=1)
    monkeypatch.setattr(keeper_module, "utc_now", lambda: later)
    _review(ws, hub)
    told = delivery.events[0].carries[INSTRUCTION]
    written = parse_iso8601_utc(_records(ws, r.id, "check_in")[0].created_at)
    assert "Today" not in told and "What to ask or say: How did it go?" in told
    assert (f"What to ask was written at {_clock_words(written, later)}; it is now {_clock_words(later, later)}: say it "
            "as it stands now.") in told
    assert f"{written.astimezone():%a, %b} {written.astimezone().day}, " in told  # its day, since it isn't today
    # Its words can't be made again: it goes as it was held, and the failure is logged
    limits.value = _quiet_now()
    other, _ = _with_check_in(ws, ahead=timedelta())
    asyncio.run(keeper.check_in(other.id))
    limits.value = OPEN
    monkeypatch.setattr(keeper_module, "_check_in_told", _broken)
    with caplog.at_level(logging.ERROR):
        _review(ws, hub)
    assert len(delivery.events) == 2 and "Did you book the taxi?" in delivery.events[1].carries[INSTRUCTION]
    assert "it goes as it was held" in caplog.text


def _broken(*_: Any) -> tuple[str, str]:
    raise RuntimeError("no words")


def test_the_wake_ups_are_set_again_at_start(ws: Path) -> None:
    date, time, moment = _at(1, "15:00")
    r = _add(ws, date=date, time=time)
    wake_ups.remove(ws, KEEPER, due_purpose(r.id))
    asyncio.run(ReminderKeeper(ws).prepare())
    assert _wake(ws, due_purpose(r.id)) == moment
