"""The rest of reminders (Hiro Row 1 - Mind A, phase 7): repeating reminders, the quiet ones Hiro keeps, a place or a
person through what the person says, several due in one message, and the aspects.

- A repeating reminder is brought up at its next time (its date). Once that time is behind it (sent, done, skipped,
  or already past when it got its time) code moves it to the one after, recorded; after its last time it ends. Done
  is for this time; one counted from when it was done moves only when it is done. A rule code can't read is one
  WARNING line, and the reminder stays where it is.
- A reminder Hiro kept on its own is never brought up at its time: it comes up only as a check-in, which never calls
  it a reminder; Hiro is told to keep it quietly.
- A person's reminders due at one moment go as one event, each recorded; the scheduler's side-by-side wake-ups of that
  moment send one message, and a failed one is tried again for all of them at once.
- What time does to a reminder is its own: a due reminder stops being worth sending after its ``stays_worth``.
- Find matches a place either way round.

Delivery is a stand-in that answers what each test scripts: nothing is worded or sent.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import reminders as store
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.reminders import KEEPER, Aspects, Repeat, ReminderFields, check_in_purpose, due_purpose, next_time
from hirocli.domain import wake_ups
from hirocli.runtime.delivery import INSTRUCTION
from hirocli.runtime.event_hub import DELIVERY, FAILED, SENT, Event, EventHub
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.services.reminders import agent, service
from hirocli.services.reminders.agent import AgentAnswer
from hirocli.services.reminders.keeper import ITEMS, ReminderKeeper, check_in_event, due_event
from hirocli.domain.preferences.models_limits import LimitsPreferences

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)
PARTS = {"morning": "06:00", "afternoon": "12:00", "evening": "17:00", "night": "21:00"}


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


def _keeper(ws: Path) -> tuple[ReminderKeeper, _Delivery]:
    hub = EventHub(gate=PermissionGate(ws, lambda: OPEN), workspace_path=ws)
    delivery = _Delivery()
    hub.route(DELIVERY, delivery)
    return ReminderKeeper(ws, hub), delivery


def _local(day: date, clock: str) -> datetime:
    """A wall-clock moment of the house, as UTC."""
    hour, minute = (int(x) for x in clock.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(UTC)


def _today() -> date:
    return datetime.now().astimezone().date()


def _add(ws: Path, title: str = "Pill", **kw: Any) -> store.Reminder:
    fields = ReminderFields(title=title, prompt=kw.pop("prompt", f"{title}."), **kw)
    return store.add(ws, get_default_user_id(ws), fields, by_whom="hiro")


def _records(ws: Path, rid: int, what: str) -> list[store.ReminderRecord]:
    return [r for r in store.records(ws, rid) if r.what == what]


def _wake(ws: Path, purpose: str) -> datetime | None:
    found = wake_ups.get(ws, KEEPER, purpose)
    return found.at if found else None


def _back_date(ws: Path, rid: int, when: datetime) -> None:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE reminders SET updated_at = ? WHERE id = ?", (utc_iso(when), rid))
        conn.commit()
    store.plan_sendings(ws, rid)


def _due_soon(minutes: int) -> tuple[str, str, datetime]:
    """(date, time, the moment) ``minutes`` from now, on the minute."""
    moment = (utc_now() + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    return local.date().isoformat(), local.strftime("%H:%M"), moment


# -- the rule: a repeat's next time (pure) ---------------------------------------------------------------------------


def _next(date_: str, time_: str, after: datetime, **repeat: Any) -> tuple[str, str] | None:
    r = ReminderFields(title="x", prompt="x", date=date_, time=time_, repeat=Repeat(**repeat))
    return next_time(r, PARTS, after)


def test_the_next_time_of_each_rhythm() -> None:
    tue = date(2026, 12, 8)  # a Tuesday
    at = _local(tue, "08:00")
    assert _next("2026-12-08", "08:00", at, unit="day") == ("2026-12-09", "08:00")
    assert _next("2026-12-08", "07:00", _local(tue, "07:00"), unit="hour", every=8) == ("2026-12-08", "15:00")
    assert _next("2026-12-08", "23:00", _local(tue, "23:00"), unit="hour", every=8) == ("2026-12-09", "07:00")
    # Every two weeks, on Tuesday and Thursday: Thursday this week, then Tuesday in two weeks
    assert _next("2026-12-08", "08:00", at, unit="week", every=2, weekdays=["tue", "thu"]) == ("2026-12-10", "08:00")
    assert _next("2026-12-10", "08:00", _local(date(2026, 12, 10), "08:00"), unit="week", every=2,
                 weekdays=["tue", "thu"]) == ("2026-12-22", "08:00")
    assert _next("2026-12-08", "08:00", at, unit="week") == ("2026-12-15", "08:00")
    assert _next("2027-01-31", "09:00", _local(date(2027, 1, 31), "09:00"), unit="month", month_day=-1) == \
        ("2027-02-28", "09:00")
    assert _next("2026-12-04", "09:00", _local(date(2026, 12, 4), "09:00"), unit="month",
                 month_weekday="1 fri") == ("2027-01-01", "09:00")
    assert _next("2028-02-29", "", _local(date(2028, 2, 29), "06:00"), unit="year") == ("2029-02-28", "")


def test_the_next_time_after_hiro_was_off_is_the_first_one_ahead() -> None:
    assert _next("2026-12-01", "08:00", _local(date(2026, 12, 8), "09:30"), unit="day") == ("2026-12-09", "08:00")


def test_skipped_dates_a_start_and_an_end_shape_the_next_time() -> None:
    at = _local(date(2026, 12, 8), "08:00")
    assert _next("2026-12-08", "08:00", at, unit="day", skip=["2026-12-09"]) == ("2026-12-10", "08:00")
    assert _next("2026-12-08", "08:00", at, unit="day", starts="2026-12-20") == ("2026-12-20", "08:00")
    assert _next("2026-12-08", "08:00", at, unit="day", ends_on="2026-12-08") is None
    r = ReminderFields(title="x", prompt="x", date="2026-12-08", time="08:00", repeat=Repeat(unit="day", ends_after=3))
    assert next_time(r, PARTS, at, came_round=1) == ("2026-12-09", "08:00")
    assert next_time(r, PARTS, at, came_round=2) is None


def test_a_loose_count_in_a_week_has_no_time_code_can_place() -> None:
    r = ReminderFields(title="Exercise", prompt="x", date="2026-12-08", repeat=Repeat(unit="week", times_per_week=3))
    assert store.its_time(r, PARTS) is None and next_time(r, PARTS, utc_now()) is None


def test_a_monthly_repeat_keeps_its_dates_day_unless_it_counts_from_when_it_was_done() -> None:
    by_date = ReminderFields(title="Rent", prompt="x", date="2026-12-31", repeat=Repeat(unit="month"))
    assert by_date.repeat is not None and by_date.repeat.month_day == 31
    by_done = ReminderFields(title="Filter", prompt="x", date="2026-12-31",
                             repeat=Repeat(unit="month", every=3, counted_from="done"))
    assert by_done.repeat is not None and by_done.repeat.month_day is None


# -- repeating reminders in the store --------------------------------------------------------------------------------


def test_a_repeating_reminder_is_brought_up_then_moves_to_its_next_time(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, date=tomorrow.isoformat(), time="08:00", repeat=Repeat(unit="day"))
    moment = _local(tomorrow, "08:00")
    assert _wake(ws, due_purpose(r.id)) == moment
    store.record_sending(ws, r.id, "sent", moment)
    moved = store.get(ws, r.id)
    assert moved is not None and moved.status == "open"
    assert moved.date == (tomorrow + timedelta(days=1)).isoformat()
    assert _wake(ws, due_purpose(r.id)) == _local(tomorrow + timedelta(days=1), "08:00")
    [record] = _records(ws, r.id, "next_time")
    assert record.moment == store.stamp(moment) and store.history_words(record).startswith("Moved to its next time: ")


def test_a_repeat_written_with_a_past_date_starts_at_its_next_time_and_sends_nothing_past(ws: Path) -> None:
    r = _add(ws, date=(_today() - timedelta(days=3)).isoformat(), time="00:01", repeat=Repeat(unit="day"))
    kept = store.get(ws, r.id)
    assert kept is not None and kept.date == (_today() + timedelta(days=1)).isoformat()
    assert _wake(ws, due_purpose(r.id)) == _local(_today() + timedelta(days=1), "00:01")


def test_one_due_while_hiro_was_off_is_settled_once_then_moves_to_the_first_time_ahead(ws: Path) -> None:
    start = _today() - timedelta(days=3)
    r = _add(ws, date=start.isoformat(), time="08:00", repeat=Repeat(unit="day"))
    with sqlite3.connect(str(data_db_path(ws))) as conn:  # as it was before Hiro went off
        conn.execute("UPDATE reminders SET date = ? WHERE id = ?", (start.isoformat(), r.id))
        conn.execute("DELETE FROM reminder_records WHERE reminder_id = ? AND what = 'next_time'", (r.id,))
        conn.commit()
    _back_date(ws, r.id, _local(start, "08:00") - timedelta(days=1))
    keeper, delivery = _keeper(ws)
    asyncio.run(keeper.bring_up(r.id))
    assert delivery.events == []  # three days late: it lost its value
    assert len(_records(ws, r.id, "not_sent")) == 1
    ahead = _today() if datetime.now().astimezone().strftime("%H:%M") < "08:00" else _today() + timedelta(days=1)
    moved = store.get(ws, r.id)
    assert moved is not None and moved.date == ahead.isoformat() and len(_records(ws, r.id, "next_time")) == 1


def test_done_just_before_its_time_is_for_the_coming_one(ws: Path) -> None:
    day, clock, moment = _due_soon(10)
    r = _add(ws, date=day, time=clock, repeat=Repeat(unit="day"))
    done = store.close(ws, r.id, "done", by_whom="hiro")
    assert done.status == "open" and done.date == (moment + timedelta(days=1)).astimezone().date().isoformat()
    [record] = _records(ws, r.id, "done_once")
    assert record.moment == store.stamp(moment) and store.history_words(record).startswith("Done for this time: ")
    # A kept record names the day: "Today" would be wrong when read tomorrow
    assert "Today" not in record.detail and record.detail == store.day_words(moment)
    assert "Today" not in _records(ws, r.id, "next_time")[0].detail
    assert _wake(ws, due_purpose(r.id)) == moment + timedelta(days=1)


def test_done_just_after_it_was_brought_up_is_for_that_one(ws: Path) -> None:
    day, clock, moment = _due_soon(10)
    r = _add(ws, date=day, time=clock, repeat=Repeat(unit="day"))
    store.record_sending(ws, r.id, "sent", moment)
    store.close(ws, r.id, "done", by_whom="hiro")
    after = store.get(ws, r.id)
    assert after is not None and after.date == (moment + timedelta(days=1)).astimezone().date().isoformat()
    assert [x.moment for x in _records(ws, r.id, "done_once")] == [store.stamp(moment)]
    assert len(_records(ws, r.id, "next_time")) == 1  # it didn't move on again


def test_done_late_at_night_is_for_the_time_brought_up_that_day_not_the_coming_one(ws: Path) -> None:
    """Mind A review: "took my pill earlier" at 12:31 AM closed the coming 8 AM pill, the nearer one, and left the
    one brought up that day with no done. Outside the coming time's part of its day, the last one is done."""
    coming = (utc_now() + timedelta(hours=12)).replace(second=0, microsecond=0)
    local = coming.astimezone()
    r = _add(ws, date=local.date().isoformat(), time=local.strftime("%H:%M"), repeat=Repeat(unit="day"))
    earlier = coming - timedelta(days=1)
    with sqlite3.connect(str(data_db_path(ws))) as conn:  # as the keeper leaves it when it moved on from that one
        conn.execute("INSERT INTO reminder_records (reminder_id, what, moment, by_whom, detail, created_at) "
                     "VALUES (?, 'next_time', ?, 'keeper', '', ?)", (r.id, store.stamp(earlier), utc_iso(utc_now())))
        conn.commit()
    store.close(ws, r.id, "done", by_whom="hiro")
    assert [x.moment for x in _records(ws, r.id, "done_once")] == [store.stamp(earlier)]


def test_a_moments_part_of_the_day_is_the_night_before_until_the_morning_starts() -> None:
    from hirocli.domain.reminders import _part_at

    parts = {"morning": "06:00", "afternoon": "12:00", "evening": "17:00", "night": "21:00"}
    day = datetime(2026, 12, 7).astimezone()
    assert _part_at(day.replace(hour=0, minute=31), parts) == ("2026-12-06", "night")
    assert _part_at(day.replace(hour=7, minute=50), parts) == _part_at(day.replace(hour=8), parts) == ("2026-12-07",
                                                                                                         "morning")
    assert _part_at(day.replace(hour=21), parts) == ("2026-12-07", "night")


def test_one_counted_from_when_it_was_done_waits_for_done(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, "AC filter", date=tomorrow.isoformat(), time="10:00",
             repeat=Repeat(unit="month", every=3, counted_from="done"))
    store.record_sending(ws, r.id, "sent", _local(tomorrow, "10:00"))
    waiting = store.get(ws, r.id)
    assert waiting is not None and waiting.date == tomorrow.isoformat()  # sent, not done: it stays, overdue
    store.close(ws, r.id, "done", by_whom="hiro")
    moved = store.get(ws, r.id)
    expected = store._months_on(_today(), 3, _today().day)
    assert moved is not None and moved.date == expected.isoformat() and moved.status == "open"


def test_after_its_last_time_a_repeat_ends(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, "Antibiotics", date=tomorrow.isoformat(), time="08:00", repeat=Repeat(unit="day", ends_after=2))
    store.record_sending(ws, r.id, "sent", _local(tomorrow, "08:00"))
    store.record_sending(ws, r.id, "sent", _local(tomorrow + timedelta(days=1), "08:00"))
    ended = store.get(ws, r.id)
    assert ended is not None and ended.status == "done" and ended.closed_at
    [record] = _records(ws, r.id, "ended")
    assert store.history_words(record) == "Ended: its last time passed"
    assert _wake(ws, due_purpose(r.id)) is None


def test_skipping_its_coming_time_moves_it_on(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, "Bins", date=tomorrow.isoformat(), time="20:00", repeat=Repeat(unit="day"))
    fields = ReminderFields.model_validate(r.model_dump(include=set(ReminderFields.model_fields)))
    fields.repeat = Repeat(unit="day", skip=[tomorrow.isoformat()])
    moved = store.change(ws, r.id, fields, by_whom="hiro")
    assert moved.date == (tomorrow + timedelta(days=1)).isoformat()


def test_ticking_a_repeating_reminder_on_the_page_is_done_for_this_time(ws: Path) -> None:
    day, clock, moment = _due_soon(10)
    r = _add(ws, date=day, time=clock, repeat=Repeat(unit="day"))
    fields = ReminderFields.model_validate(r.model_dump(include=set(ReminderFields.model_fields)))
    saved = store.edit(ws, r.id, fields, "done", by_whom="page")
    assert saved.status == "open" and saved.date == (moment + timedelta(days=1)).astimezone().date().isoformat()
    assert [x.by_whom for x in _records(ws, r.id, "done_once")] == ["page"] and _records(ws, r.id, "done") == []


def test_a_rule_that_cant_be_read_is_one_warning_and_the_reminder_stays(ws: Path,
                                                                        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="REMINDERS")
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, "Book club", date=tomorrow.isoformat(), time="19:00",
             repeat=Repeat(unit="month", month_weekday="first friday"))
    store.record_sending(ws, r.id, "sent", _local(tomorrow, "19:00"))
    stays = store.get(ws, r.id)
    assert stays is not None and stays.date == tomorrow.isoformat() and stays.status == "open"
    [line] = [x for x in caplog.records if "next time can't be worked out" in x.getMessage()]
    assert line.levelno == logging.WARNING
    assert getattr(line, ATTRIBUTES)["reminder_id"] == r.id and "error" in getattr(line, ATTRIBUTES)


# -- the quiet ones Hiro keeps -----------------------------------------------------------------------------------------


class _FakeModel:
    def __init__(self, answer: AgentAnswer) -> None:
        self.answer = answer

    async def ainvoke(self, messages: list[Any]) -> Any:
        return {"raw": None, "parsed": self.answer, "parsing_error": None}


def test_hiro_keeps_its_own_idea_quietly_with_a_next_look_and_never_brings_it_up_at_its_time(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tomorrow = (_today() + timedelta(days=1)).isoformat()
    quiet = ReminderFields(title="Results", prompt="Worried about the results tomorrow at 10 AM.", date=tomorrow,
                           time="10:00", about_person="Jana", asked_by="hiro")
    fake = _FakeModel(AgentAnswer(outcome="added", reminder=quiet))
    monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (fake, "fake:model", ""))
    result = asyncio.run(service.add_note(ws, get_default_user_id(ws), person="Misho", note="My own idea",
                                          by_whom="hiro"))
    assert result.outcome == "added" and result.reminder is not None
    rid = int(result.reminder["id"])
    kept = store.get(ws, rid)
    assert kept is not None and kept.next_look  # it comes up only from a next look
    assert _wake(ws, due_purpose(rid)) is None
    # Michel's words: nowhere the time nothing is sent at, nor when it comes back (Hiro announced both)
    assert result.message == (f"Kept quietly, as a note to yourself. (#{rid} Results · about Jana · open · your own, the "
                              "person never asked for it)")
    assert "10" not in str({k: v for k, v in result.reminder.items() if not k.endswith("_at")})
    assert not {"date", "time", "prompt", "aspects", "next_look"} & set(result.reminder)
    assert (kept.time, kept.prompt) == ("10:00", quiet.prompt)  # the reminder itself is whole


def test_every_answer_about_hiros_own_idea_leaves_its_time_out(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    user, tomorrow = get_default_user_id(ws), (_today() + timedelta(days=1)).isoformat()
    mine = _add(ws, "Results", prompt="Results at 10 AM.", date=tomorrow, time="10:00", asked_by="hiro")
    rewritten = ReminderFields(title="Results", prompt="Results at 11 AM.", date=tomorrow, time="11:00", asked_by="hiro")

    def note(answer: AgentAnswer, *, change: bool = False) -> service.NoteResult:
        monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (_FakeModel(answer), "fake:model", ""))
        return asyncio.run(service.change_note(ws, user, mine.id, person="Misho", note="n", by_whom="hiro") if change
                           else service.add_note(ws, user, person="Misho", note="n", by_whom="hiro"))

    unsure = AgentAnswer(outcome="not_sure", reminder_id=mine.id, question="Is it the same?")
    changed = AgentAnswer(outcome="changed", reminder_id=mine.id, reminder=rewritten)
    answers = [note(AgentAnswer(outcome="already_there", reminder_id=mine.id)), note(unsure), note(changed),
               note(unsure, change=True), note(changed, change=True),
               service.close_reminder(ws, user, mine.id, "done", by_whom="hiro")]
    assert [a.outcome for a in answers] == ["already_there", "not_sure", "changed", "not_sure", "changed", "changed"]
    for answer in answers:
        assert answer.reminder is not None
        assert not {"date", "time", "prompt", "aspects", "next_look"} & set(answer.reminder)
        assert ":00 AM" not in answer.message


def test_the_keep_tool_says_what_hiros_own_idea_is() -> None:
    """Michel's words (the real-AI week): Hiro told a person of its own idea, and promised a nudge that never came;
    then it offered a reminder nobody asked for."""
    from hirocli.tools.reminders import ReminderKeepTool

    said = ReminderKeepTool.description
    assert ("action=add when they ask to be reminded of something; you may also add one on your own when "
            "something they said is worth coming back to later, and say so in the note: it is a "
            "note to yourself, kept quietly, and it comes back to you as a moment to ask them about it. "
            "action=change") in said
    assert said.endswith("When it is something they asked for, tell them the result as the answer gives it: nothing kept "
                         "is never said as set.")
    assert ReminderKeepTool.params["note"].description.endswith(
        "put it in the note, and when they asked for the reminder, say lightly in your reply that you chose it, so they "
        "can change it.")


# -- the ones Hiro follows up ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("fields", "day", "clock"), [
    # The first look moment after its time: the same day, or the next morning
    ({"date": 1, "time": "10:00"}, 1, "13:00"),
    ({"date": 1, "time": "08:00"}, 1, "13:00"),
    ({"date": 1, "time": "19:30"}, 2, "08:00"),
    ({"date": 1, "part_of_day": "afternoon"}, 1, "13:00"),
    ({"date": 1, "part_of_day": "evening"}, 1, "19:00"),
    ({"date": 1, "time": "10:00", "repeat": Repeat(unit="week")}, 1, "13:00"),
    # A date is a time to follow up after, whoever it is about (the case that failed)
    ({"date": 1, "time": "10:00", "about_person": "Suzy"}, 1, "13:00"),
    # One the agent gave stays; a plain one, and one with no date that waits for a person or a place, get none
    ({"date": 1, "time": "10:00", "follow_up": False}, None, ""),
    ({"about_person": "Karim"}, None, ""),
    ({"place": "the pharmacy"}, None, ""),
])
def test_a_reminder_hiro_follows_up_is_read_again_after_its_time(ws: Path, fields: dict[str, Any], day: int | None,
                                                                 clock: str) -> None:
    """A fix: the agent kept a reminder to follow up with no next look, and nothing ever read it again."""
    if "date" in fields:
        fields = {**fields, "date": (_today() + timedelta(days=fields["date"])).isoformat()}
    given = store.with_next_look(ws, ReminderFields(title="Cake", prompt="Order the cake.", **fields), utc_now())
    assert given.next_look == ("" if day is None else utc_iso(_local(_today() + timedelta(days=day), clock)))


def test_one_with_no_date_is_read_again_at_the_next_moment_and_a_look_the_agent_gave_stays(ws: Path) -> None:
    now = utc_now()
    someday = ReminderFields(title="Paint", prompt="Paint the kitchen someday.")
    assert store.with_next_look(ws, someday, now).next_look == utc_iso(store.next_moment(now))
    chosen = someday.model_copy(update={"next_look": "2030-01-02T06:00:00Z"})
    assert store.with_next_look(ws, chosen, now) == chosen


def test_added_or_changed_a_reminder_hiro_follows_up_has_its_look_planned(ws: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    user, tomorrow = get_default_user_id(ws), _today() + timedelta(days=1)
    cake = ReminderFields(title="Cake", prompt="Order Suzy's cake.", about_person="Suzy", date=tomorrow.isoformat(),
                          time="10:00")

    def answers(answer: AgentAnswer) -> None:
        monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (_FakeModel(answer), "fake:model", ""))

    answers(AgentAnswer(outcome="added", reminder=cake))
    added = asyncio.run(service.add_note(ws, user, person="Misho", note="Suzy's cake", by_whom="hiro"))
    assert added.reminder is not None
    kept = int(added.reminder["id"])
    assert _wake(ws, store.look_purpose(user)) == _local(tomorrow, "13:00")
    # Changed, by its id or by a note the agent finds is about it
    answers(AgentAnswer(outcome="changed", reminder_id=kept, reminder=cake.model_copy(update={"time": "14:00"})))
    asyncio.run(service.change_note(ws, user, kept, person="Misho", note="At 2 PM", by_whom="hiro"))
    assert _wake(ws, store.look_purpose(user)) == _local(tomorrow, "19:00")
    answers(AgentAnswer(outcome="changed", reminder_id=kept, reminder=cake.model_copy(update={"time": "20:00"})))
    asyncio.run(service.add_note(ws, user, person="Misho", note="The cake is at 8 PM now", by_whom="hiro"))
    assert _wake(ws, store.look_purpose(user)) == _local(tomorrow + timedelta(days=1), "08:00")


def test_a_check_in_about_hiros_own_idea_never_calls_it_a_reminder(ws: Path) -> None:
    tomorrow = (_today() + timedelta(days=1)).isoformat()
    r = _add(ws, "Results", date=tomorrow, asked_by="hiro")
    event = check_in_event([r], utc_now(), utc_now(), written=None, person="", wording=True)
    assert not event.explicit and "Never call it a reminder" in event.carries[INSTRUCTION]


# -- several due at one moment -----------------------------------------------------------------------------------------


def test_reminders_due_at_one_moment_go_as_one_message_each_recorded(ws: Path,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    tomorrow = _today() + timedelta(days=1)
    first = _add(ws, "Dentist", date=tomorrow.isoformat(), time="15:00")
    second = _add(ws, "Rent", date=tomorrow.isoformat(), time="15:00", importance="strong")
    moment = _local(tomorrow, "15:00")
    keeper, delivery = _keeper(ws)
    asyncio.run(keeper.bring_up(first.id, now=moment))
    asyncio.run(keeper.bring_up(second.id, now=moment))  # its own wake-up: already sent with the first
    [event] = delivery.events
    assert [i["reminder_id"] for i in event.carries[ITEMS]] == [first.id, second.id]
    assert event.sending_id == f"reminder:{first.id}+{second.id}:{store.stamp(moment)}"
    assert event.pressing == "strong" and "Dentist" in event.carries[INSTRUCTION] and "Rent" in event.carries[INSTRUCTION]
    assert all(len(_records(ws, r.id, "sent")) == 1 for r in (first, second))
    titles = [getattr(x, ATTRIBUTES, {}).get("story.title") for x in caplog.records]
    assert "Due reminders: Dentist, Rent for the owner" in titles
    assert "Due reminders: Dentist, Rent for the owner: sent" in titles


def test_the_wake_ups_of_one_moment_run_side_by_side_and_send_one_message(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    rs = [_add(ws, f"R{i}", date=tomorrow.isoformat(), time="15:00") for i in range(3)]
    moment = _local(tomorrow, "15:00")
    keeper, delivery = _keeper(ws)

    async def all_at_once() -> None:
        await asyncio.gather(*(keeper.bring_up(r.id, now=moment) for r in rs))

    asyncio.run(all_at_once())
    assert len(delivery.events) == 1 and len(delivery.events[0].carries[ITEMS]) == 3


def test_a_failed_message_is_tried_again_for_all_of_them_at_once(ws: Path) -> None:
    moment = (utc_now() - timedelta(hours=1)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    rs = [_add(ws, f"R{i}", date=local.date().isoformat(), time=local.strftime("%H:%M")) for i in range(2)]
    for r in rs:
        _back_date(ws, r.id, moment - timedelta(days=1))
    keeper, delivery = _keeper(ws)
    delivery.answers = [FAILED]
    asyncio.run(keeper.bring_up(rs[0].id))
    asyncio.run(keeper.bring_up(rs[1].id))  # its wake-up was put off with the message: nothing now
    assert len(delivery.events) == 1
    later = [_wake(ws, due_purpose(r.id)) for r in rs]
    assert all(w is not None and w > utc_now() for w in later)


def test_check_ins_planned_for_one_moment_are_said_together(ws: Path) -> None:
    at = (utc_now() + timedelta(hours=2)).replace(microsecond=0)
    future = (_today() + timedelta(days=3)).isoformat()
    rs = []
    for title in ("Exam", "Taxi"):
        r = _add(ws, title, date=future, time="15:00")
        kept = store.apply_look(ws, r, "check_in", check_in_at=utc_iso(at), check_in_note=f"How about the {title}?")
        assert kept is not None
        rs.append(kept)
    assert _wake(ws, check_in_purpose(rs[1].id)) == at
    keeper, delivery = _keeper(ws)
    asyncio.run(keeper.check_in(rs[0].id, now=at))
    [event] = delivery.events
    assert len(event.carries[ITEMS]) == 2 and event.carries["text"] == "How about the Exam? How about the Taxi?"
    assert all(len(_records(ws, r.id, "sent")) == 1 for r in rs)


# -- the aspects: what time does to it ---------------------------------------------------------------------------------


def test_a_due_reminder_stops_being_worth_sending_after_its_own_time(ws: Path) -> None:
    moment = (utc_now() - timedelta(hours=1)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    oven = _add(ws, "Oven", date=local.date().isoformat(), time=local.strftime("%H:%M"), stays_worth=30)
    bill = _add(ws, "Bill", date=local.date().isoformat(), time=local.strftime("%H:%M"), stays_worth=0)
    event = due_event([(oven, store.Moment(at=moment))], utc_now(), person="", wording=True)
    assert event.loses_value_at == moment + timedelta(minutes=30)
    for r in (oven, bill):
        _back_date(ws, r.id, moment - timedelta(days=1))
    keeper, delivery = _keeper(ws)
    asyncio.run(keeper.bring_up(oven.id))
    # One message for both; it still had value for the bill (the house's 12 hours), so it went
    [sent] = delivery.events
    assert len(sent.carries[ITEMS]) == 2
    keeper2, delivery2 = _keeper(ws)
    late = _add(ws, "Oven again", date=local.date().isoformat(), time=local.strftime("%H:%M"), stays_worth=30)
    _back_date(ws, late.id, moment - timedelta(days=1))
    asyncio.run(keeper2.bring_up(late.id))
    assert delivery2.events == [] and len(_records(ws, late.id, "not_sent")) == 1


# -- a place or a person through what the person says -----------------------------------------------------------------


def test_find_matches_a_place_either_way_round(ws: Path) -> None:
    user = get_default_user_id(ws)
    milk = _add(ws, "Buy milk", place="supermarket")
    _add(ws, "Dry-cleaning", place="the dry cleaner")
    _add(ws, "Call mum")
    assert [r.id for r in store.find(ws, user, place="the big supermarket")] == [milk.id]
    assert [r.id for r in store.find(ws, user, place="Supermarket")] == [milk.id]
    assert store.find(ws, user, place="the pharmacy") == []


# -- the aspects, shown -----------------------------------------------------------------------------------------------


def test_the_aspects_are_kept_and_a_page_save_leaves_them_as_they_are(ws: Path) -> None:
    aspects = Aspects(how_early="A day before", done="Done once it is paid", time_does="A late fee after the 25th",
                      importance="Strong: a late fee", asked="Asked for it")
    r = _add(ws, "Electricity bill", date=(_today() + timedelta(days=5)).isoformat(), aspects=aspects)
    kept = store.get(ws, r.id)
    assert kept is not None and kept.aspects == aspects
    fields = ReminderFields.model_validate(kept.model_dump(include=set(ReminderFields.model_fields)))
    saved = store.edit(ws, r.id, fields.model_copy(update={"title": "Pay the electricity bill"}), "open",
                       by_whom="page")
    assert saved.aspects == aspects
    assert _add(ws, "Plain").aspects == Aspects()  # none written yet: kept empty
