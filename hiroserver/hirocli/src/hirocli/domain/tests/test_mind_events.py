"""The Events page's records and reads (Hiro Row 1 - Mind A): domain/mind_records.py and domain/mind_events.py.

- An event's row is kept once per sending id: a retry or a review adds its judgements and steps, keeps its first moment
  and story, and a field it leaves out stays as it was.
- A part after the gate adds its step and how the event ended; an outcome already said isn't overwritten by the hub's.
  The turn's AI calls are written again when its memory step ends.
- Each table keeps 30 days: a write removes what is older.
- A record that can't be written is one WARNING line with the reason, and the part goes on.
- The reads: a day is the house's; the events of a day newest first, named for their person; what the gate holds now,
  with or without a record; the wake-ups that ran (and, today, what waits), with what each set off, a repeating
  reminder's coming back as its reminder does; the look rounds.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import dated_datetime, utc_now

from hirocli.domain import held_events, mind_events, mind_records, wake_ups
from hirocli.domain import reminders as reminder_store
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.mind_records import EventRecord, Woken


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _noon(day: date) -> datetime:
    """Noon of a house's day."""
    return datetime.combine(day, time(12)).astimezone()


def _verdict(answer: str = "pass", until: datetime | None = None) -> SimpleNamespace:
    checks = (SimpleNamespace(rule="person_chose", label="A moment the person chose", answer=answer, words="why"),)
    return SimpleNamespace(answer=answer, until=until, checks=checks)


def _event(at: datetime, sending_id: str = "s1", **kw: object) -> EventRecord:
    fields: dict = {"kind": "due_reminder", "kind_label": "Due reminder", "verdict": mind_records.PASSED,
                    "rule": "A moment the person chose", "words": "the person chose its moment", "route": "delivery",
                    "about": "Dentist", "story_id": "story-1",
                    "judgements": [mind_records.judgement(at, _verdict(), "story-1")],
                    "steps": [mind_records.step(mind_records.HUB, at, 1, [("Kind", "Due reminder")], [])]}
    fields.update(kw)
    return EventRecord(at=at, sending_id=sending_id, **fields)  # type: ignore[arg-type]


def _rows(ws: Path, table: str) -> list[sqlite3.Row]:
    with sqlite3.connect(data_db_path(ws)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(f"SELECT * FROM {table}").fetchall()  # noqa: S608


# -- records ----------------------------------------------------------------------------------------------------------


def test_a_retry_adds_to_the_events_row_and_keeps_its_first_moment_and_story(ws: Path) -> None:
    first = utc_now() - timedelta(hours=2)
    mind_records.record_event(ws, _event(first, verdict=mind_records.HELD, rule="Quiet hours", words="quiet hours",
                                         route="", outcome="Held: quiet hours"))
    later = utc_now()
    mind_records.record_event(ws, _event(later, verdict=mind_records.PASSED, rule=None, words=None, outcome="",
                                         story_id="story-2"))
    (row,) = _rows(ws, "hub_events")
    assert row["at"] == mind_records.stamp(first) and row["story_id"] == "story-1"
    assert (row["verdict"], row["rule"], row["outcome"]) == ("passed", "Quiet hours", "")
    assert len(json.loads(row["judgements"])) == 2 and len(json.loads(row["steps"])) == 2


def test_a_part_after_the_gate_adds_its_step_and_the_hubs_outcome_never_overwrites_it(ws: Path) -> None:
    now = utc_now()
    mind_records.record_event(ws, _event(now))
    step = mind_records.step(mind_records.DELIVERY, now, 640, [("About", "Dentist")], [("Sent", "the app")],
                             {"model": "m", "tokens_in": 10, "tokens_out": 5, "cost": 0.0001, "calls": 1})
    mind_records.add_step(ws, "s1", step, outcome="Sent to the app, in plain words")
    mind_records.set_outcome(ws, "s1", "Sent")
    mind_records.add_step(ws, "unknown", step)  # no row: nothing
    (row,) = _rows(ws, "hub_events")
    assert row["outcome"] == "Sent to the app, in plain words"
    assert json.loads(row["steps"])[-1]["ai"]["tokens_in"] == 10


def test_a_turns_ai_calls_are_written_again_when_its_memory_step_ends(ws: Path) -> None:
    now = utc_now()
    mind_records.record_event(ws, _event(now))
    reply = {"model": "m", "tokens_in": 100, "tokens_out": 20, "cost": 0.001}
    mind_records.add_step(ws, "s1", mind_records.step(mind_records.TURN, now, 900, [], [], reply))
    with_memory = {**reply, "tokens_in": 4100, "tokens_out": 70}
    mind_records.set_step_ai(ws, "s1", mind_records.TURN, with_memory)
    mind_records.set_step_ai(ws, "unknown", mind_records.TURN, with_memory)  # no row: nothing
    (row,) = _rows(ws, "hub_events")
    turn = [s for s in json.loads(row["steps"]) if s["part"] == mind_records.TURN]
    assert len(turn) == 1 and turn[0]["ai"]["tokens_in"] == 4100


def test_each_table_keeps_thirty_days(ws: Path) -> None:
    old = utc_now() - timedelta(days=mind_records.KEEP_DAYS + 1)
    mind_records.record_event(ws, _event(old, sending_id="old"))
    mind_records.record_event(ws, _event(utc_now(), sending_id="new"))
    assert [r["sending_id"] for r in _rows(ws, "hub_events")] == ["new"]
    for ran in (old, utc_now()):
        mind_records.wake_up_ran(ws, Woken("gate", "review", ran, ran), took_ms=3, outcome="done")
    assert len(_rows(ws, "wake_up_runs")) == 1
    for at in (old, utc_now()):
        mind_records.look_round(ws, at=at, person="the owner", took_ms=5, ai=None, outcome="1 nothing yet",
                                story_id="", items=[])
    assert len(_rows(ws, "look_rounds")) == 1


def test_a_record_that_cant_be_written_is_one_warning_and_the_part_goes_on(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="MIND.RECORDS")

    def broken() -> None:
        raise sqlite3.OperationalError("database is locked")

    assert mind_records.safely("an event", broken) is None
    lines = [r for r in caplog.records if r.name == "MIND.RECORDS"]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING
    assert lines[0].getMessage() == "⚠️ Events page: an event wasn't recorded — OperationalError"
    assert getattr(lines[0], ATTRIBUTES)["error"] == "database is locked"


def test_words_for_people() -> None:
    assert mind_records.repeats_words(0) == "Once"
    assert mind_records.repeats_words(86400) == "Every day"
    assert mind_records.repeats_words(2 * 604800) == "Every 2 weeks"
    assert mind_records.repeats_words(1800) == "Every 30 min"
    assert mind_records.first_words("  Remind me   to renew\nmy passport  ") == "Remind me to renew my passport"
    assert mind_records.first_words("one two three four", 9) == "one two…"
    moment = datetime(2026, 12, 7, 15, 5).astimezone()
    assert dated_datetime(moment).endswith("Dec 7, 3:05 PM") and "Today" not in dated_datetime(utc_now())


def test_the_ai_calls_of_a_part_are_added_up() -> None:
    from hirocli.services.ai_ask.gate import NotedCall

    calls = [NotedCall("openai:gpt", 100, 20, 0.001, "ok"), NotedCall("openai:gpt", 50, 10, 0.0005, "ok")]
    assert mind_records.ai_of(calls) == {"model": "openai:gpt", "calls": 2, "tokens_in": 150, "tokens_out": 30,
                                         "cost": 0.0015}
    assert mind_records.ai_of([]) is None
    # A wake keeps the model and tuning it ran with beside its calls (Mind B phase 9); no call, nothing to keep
    tuning = {"profile": "Chat", "model": "openai:gpt", "temperature": 0.3, "max_tokens": 8192, "thinking": "medium"}
    assert mind_records.with_tuning(mind_records.ai_of(calls), tuning)["tuning"] == tuning
    assert mind_records.with_tuning(None, tuning) is None
    assert "tuning" not in mind_records.with_tuning(mind_records.ai_of(calls), {})


# -- reads --------------------------------------------------------------------------------------------------------------


def test_a_days_events_are_the_houses_day_newest_first_and_named(ws: Path) -> None:
    today = mind_events.house_today()
    yesterday = today - timedelta(days=1)
    mind_records.record_event(ws, _event(_noon(today), sending_id="a", outcome="Sent"))
    mind_records.record_event(ws, _event(_noon(today) + timedelta(hours=1), sending_id="b", route="conversation turn"))
    mind_records.record_event(ws, _event(_noon(yesterday), sending_id="c"))
    mind_records.record_event(ws, _event(datetime.combine(today, time()).astimezone(), sending_id="midnight"))
    events = mind_events.events_of_day(ws, today)
    assert [e["id"] for e in events] == ["b", "a", "midnight"]
    assert events[0]["route"] == "turn" and events[1]["route"] == "delivery"
    assert events[1]["for_whom"] == "The owner"  # no person: the owner, as delivery reads it
    assert events[1]["at"].endswith("Z") and len(events[1]["at"]) == 24  # to the millisecond
    assert events[1]["judgements"][0]["checks"][0]["label"] == "A moment the person chose"
    assert [e["id"] for e in mind_events.events_of_day(ws, yesterday)] == ["c"]


def test_what_the_gate_holds_now_with_its_record_or_without(ws: Path) -> None:
    review = utc_now() + timedelta(hours=3)
    for sid in ("recorded", "older"):
        held_events.hold(ws, sending_id=sid, kind="reminder_check_in", for_person="",
                         event=json.dumps({"carries": {"about": "Drink water"}, "chosen_by": "hiro"}),
                         rule="quiet hours, until Tomorrow, 7:00 AM", review_at=review, loses_value_at=None)
    mind_records.record_event(ws, _event(utc_now(), sending_id="recorded", verdict=mind_records.HELD,
                                         rule="Quiet hours", route=""))
    held = {h["id"]: h for h in mind_events.held_now(ws)}
    assert held["recorded"]["held_by"] == "Quiet hours" and held["recorded"]["kind_label"] == "Due reminder"
    assert held["older"]["held_by"] == "quiet hours, until Tomorrow, 7:00 AM"
    assert (held["older"]["about"], held["older"]["chosen_by"]) == ("Drink water", "hiro")
    assert held["older"]["review_at"] == mind_events._iso(mind_records.stamp(review))


def test_a_jobs_runs_say_what_they_set_off(ws: Path) -> None:
    ran = utc_now() - timedelta(minutes=5)
    mind_records.record_event(ws, _event(ran, sending_id="due", story_id="due-story", outcome="Sent to the app"))
    mind_records.record_event(ws, _event(ran - timedelta(days=1), sending_id="held", story_id="first-story",
                                         judgements=[mind_records.judgement(ran, _verdict("wait"), "review-story")]))
    set_off = mind_events.set_off_since(ws, ran - timedelta(days=7))
    assert set_off("due-story") == "Due reminder: Sent to the app"
    assert set_off("review-story") == "A gate review: 1 held again"
    assert set_off("nothing") == ""


def test_a_reminders_job_says_what_it_is_for_and_comes_back_as_its_reminder_does(ws: Path) -> None:
    user = get_default_user_id(ws)
    plants = reminder_store.add(ws, user, reminder_store.ReminderFields(
        title="Water the plants", prompt="Water them.", date=(utc_now() + timedelta(days=2)).date().isoformat(),
        repeat=reminder_store.Repeat(unit="week", every=2)), by_whom="person")
    # Each due job is set once, for the reminder's next time: the reminder says how it comes back
    wake_ups.set_job(ws, reminder_store.KEEPER, reminder_store.due_purpose(plants.id), utc_now() + timedelta(days=2))
    job = wake_ups.get(ws, reminder_store.KEEPER, reminder_store.due_purpose(plants.id))
    assert job is not None
    details = mind_events.reminder_job_details(ws)(job)
    assert (details.title, details.lines, details.link) == (
        'Due: "Water the plants"', [("For", 'Due: "Water the plants"'), ("Comes back", "Every 2 weeks")], "/reminders")
    wake_ups.set_job(ws, held_events.GATE, held_events.REVIEW, utc_now())
    review = wake_ups.get(ws, held_events.GATE, held_events.REVIEW)
    assert review is not None and mind_events.gate_job_details(ws)(review).title == "Review what the gate holds"


def test_a_days_look_rounds_newest_first(ws: Path) -> None:
    today = mind_events.house_today()
    item = {"reminder_id": 1, "reminder": "Exam", "read": ["Its history"], "outcome": "nothing_yet", "did": "Next look"}
    for hour in (9, 18):
        mind_records.look_round(ws, at=_noon(today).replace(hour=hour), person="the owner", took_ms=2100,
                                ai={"model": "m", "tokens_in": 1, "tokens_out": 2, "cost": 0.0, "calls": 1},
                                outcome="1 nothing yet", story_id=f"look-{hour}", items=[item])
    rounds = mind_events.looks_of_day(ws, today)
    assert [r["story_id"] for r in rounds] == ["look-18", "look-9"]
    assert rounds[0]["items"] == [item] and rounds[0]["ai"]["model"] == "m"


def test_a_span_reads_from_its_first_days_midnight_to_the_end_of_its_last(ws: Path) -> None:
    today = mind_events.house_today()
    for back, sid in ((0, "today"), (2, "two-back"), (3, "three-back")):
        mind_records.record_event(ws, _event(_noon(today - timedelta(days=back)), sending_id=sid))
    # Its first day's midnight belongs to it; the moment before it doesn't
    first = today - timedelta(days=2)
    mind_records.record_event(ws, _event(datetime.combine(first, time()).astimezone(), sending_id="first-midnight"))
    mind_records.record_event(ws, _event(datetime.combine(first, time()).astimezone() - timedelta(milliseconds=1),
                                         sending_id="just-before"))
    span = mind_events.events_of_day(ws, first, today)
    assert [e["id"] for e in span] == ["today", "two-back", "first-midnight"]


def test_a_span_is_asked_as_its_first_and_last_day() -> None:
    assert mind_events.parse_span("2026-12-01", "2026-12-05") == (date(2026, 12, 1), date(2026, 12, 5))
    assert mind_events.parse_span("2026-12-05", None) == (date(2026, 12, 5), date(2026, 12, 5))
    today = mind_events.house_today()
    assert mind_events.parse_span(None, None) == (today, today)
    with pytest.raises(ValueError, match="comes before the first"):
        mind_events.parse_span("2026-12-05", "2026-12-04")
    assert mind_events.parse_span("2026-12-01", "2026-12-31") == (date(2026, 12, 1), date(2026, 12, 31))
    with pytest.raises(ValueError, match="at most 31 days"):
        mind_events.parse_span("2026-12-01", "2027-01-01")
    with pytest.raises(ValueError, match="isn't a day"):
        mind_events.parse_span("2026-12-01", "soon")


def test_a_day_is_asked_as_yyyy_mm_dd() -> None:
    assert mind_events.parse_day("2026-12-05") == date(2026, 12, 5)
    assert mind_events.parse_day(None) == mind_events.house_today()
    with pytest.raises(ValueError, match="isn't a day"):
        mind_events.parse_day("yesterday")
