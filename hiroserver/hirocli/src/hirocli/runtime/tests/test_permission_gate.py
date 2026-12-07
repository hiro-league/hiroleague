"""The permission gate's rules (Hiro Row 1 - Mind A, phase 6): in order, the first answer decides, and each reads an
event's facts and the limits, never its kind by name.

- An event that lost its value is dropped; a moment the person chose passes; strong importance passes. Both only for
  what the person asked for or agreed to: what Hiro thought of by itself (an implicit reminder) is held to the limits.
- Each of the six limits holds a moment Hiro chose: Hiro starts nothing (drop), quiet hours, the gap, the most in a day,
  the most unanswered, the most spent (wait, until the moment the rule ends).
- A person's message passes on its facts alone: nothing is read for it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.runtime.event_hub import CHOSEN_BY_HIRO, DUE_REMINDER, PERSON_MESSAGE, REMINDER_CHECK_IN, Event
from hirocli.domain.said import SAID_KEY, USE_STARTED
from hirocli.runtime.permission_gate import (
    DROP,
    NO_RULE,
    PASS,
    WAIT,
    NeedsCounts,
    PermissionGate,
    house_day_start,
    quiet_until,
)

# No limit at all, so a test turns on only the one it is about
OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _gate(ws: Path, **limits: object) -> PermissionGate:
    chosen = OPEN.model_copy(update=limits)
    return PermissionGate(ws, lambda: chosen)


def _check_in(**facts: object) -> Event:
    return REMINDER_CHECK_IN.event(for_person="", sending_id="check_in:1:x", carries={}, **facts)


def _local(hour: int, minute: int = 0, *, days: int = 0) -> datetime:
    day = datetime.now().astimezone().date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()


def _started(ws: Path, at: datetime, *, answered: bool = False) -> None:
    """A message Hiro started in the owner's General conversation at ``at`` (and the owner's answer after it)."""
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        channel = conn.execute("SELECT id FROM channels WHERE user_id = ?", (get_default_user_id(ws),)).fetchone()[0]
        n = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        conn.execute("INSERT INTO messages (external_id, channel_id, sender_type, sender_id, content_type, body, "
                     "metadata, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (f"s{n}", channel, "agent", "server", "text", "hi", json.dumps({SAID_KEY: {"kind": "reminder", "by": "hiro", "started": True}}),
                      utc_iso(at)))
        if answered:
            conn.execute("INSERT INTO messages (external_id, channel_id, sender_type, sender_id, content_type, body, "
                         "metadata, created_at) VALUES (?,?,?,?,?,?,?,?)",
                         (f"a{n}", channel, "user", "me", "text", "ok", "{}", utc_iso(at + timedelta(minutes=1))))


def test_a_persons_message_passes_on_its_facts_with_nothing_read(ws: Path) -> None:
    gate = PermissionGate(ws, lambda: pytest.fail("a person's message reads no setting"))
    verdict = gate.judge(PERSON_MESSAGE.event(for_person="p", sending_id="m"), utc_now(), may_read=False)
    assert (verdict.answer, verdict.rule) == (PASS, "person_chose")


def test_a_due_reminder_passes_in_quiet_hours_and_at_every_limit(ws: Path) -> None:
    now = utc_now()
    gate = _gate(ws, starts_nothing=True, quiet_from=_local(0).strftime("%H:%M"), quiet_to="23:59")
    verdict = gate.judge(DUE_REMINDER.event(for_person="", sending_id="d"), now)
    assert (verdict.answer, verdict.rule) == (PASS, "person_chose")


def test_an_implicit_reminder_is_held_to_the_limits_even_at_its_own_time(ws: Path) -> None:
    gate = _gate(ws, starts_nothing=True)
    verdict = gate.judge(DUE_REMINDER.event(for_person="", sending_id="d", explicit=False), utc_now())
    assert (verdict.answer, verdict.rule) == (DROP, "starts_nothing")


def test_an_event_that_lost_its_value_is_dropped_first(ws: Path) -> None:
    now = utc_now()
    event = DUE_REMINDER.event(for_person="", sending_id="d", loses_value_at=now - timedelta(minutes=1))
    verdict = _gate(ws).judge(event, now)
    assert (verdict.answer, verdict.rule) == (DROP, "still_worth_sending")


def test_strong_importance_passes_where_a_limit_would_hold(ws: Path) -> None:
    gate = _gate(ws, starts_nothing=True)
    assert gate.judge(_check_in(pressing="strong"), utc_now()).rule == "strong_importance"
    assert gate.judge(_check_in(pressing="medium"), utc_now()).answer == DROP


def test_strong_importance_passes_nothing_hiro_thought_of_by_itself(ws: Path) -> None:
    verdict = _gate(ws, starts_nothing=True).judge(_check_in(pressing="strong", explicit=False), utc_now())
    assert (verdict.answer, verdict.rule) == (DROP, "starts_nothing")


def test_explicit_survives_the_waiting_list() -> None:
    event = _check_in(pressing="strong", explicit=False)
    assert Event.from_json(event.to_json()).explicit is False


def test_hiro_starts_nothing_drops_a_check_in(ws: Path) -> None:
    verdict = _gate(ws, starts_nothing=True).judge(_check_in(), utc_now())
    assert (verdict.answer, verdict.rule) == (DROP, "starts_nothing")


def test_quiet_hours_hold_a_check_in_until_they_end(ws: Path) -> None:
    now = utc_now()
    start = (now - timedelta(hours=1)).astimezone().strftime("%H:%M")
    end = (now + timedelta(hours=1)).astimezone().strftime("%H:%M")
    verdict = _gate(ws, quiet_from=start, quiet_to=end).judge(_check_in(), now)
    assert (verdict.answer, verdict.rule) == (WAIT, "quiet_hours")
    assert verdict.until is not None and timedelta(minutes=58) < verdict.until - now <= timedelta(hours=1)
    assert "quiet hours, until" in verdict.words


def test_quiet_hours_across_midnight() -> None:
    assert quiet_until(_local(23, 30), "23:00", "07:00") == _local(7, days=1)
    assert quiet_until(_local(6, 0), "23:00", "07:00") == _local(7)
    assert quiet_until(_local(12, 0), "23:00", "07:00") is None
    assert quiet_until(_local(12, 0), "07:00", "07:00") is None  # the same time: no quiet hours


def test_the_gap_holds_a_check_in_until_it_has_passed(ws: Path) -> None:
    now = utc_now()
    _started(ws, now - timedelta(hours=1))
    verdict = _gate(ws, gap_hours=4).judge(_check_in(), now)
    assert (verdict.answer, verdict.rule) == (WAIT, "gap")
    assert verdict.until is not None and abs((verdict.until - (now + timedelta(hours=3))).total_seconds()) < 2
    assert _gate(ws, gap_hours=0.5).judge(_check_in(), now) == NO_RULE


def test_the_most_in_a_day_holds_a_check_in_until_the_next_day(ws: Path) -> None:
    now = utc_now()
    for minutes in (3, 2, 1):
        _started(ws, now - timedelta(minutes=minutes), answered=True)
    if house_day_start(now - timedelta(minutes=3)) != house_day_start(now):
        pytest.skip("run just after midnight: the messages fall on yesterday")
    verdict = _gate(ws, most_per_day=3).judge(_check_in(), now)
    assert (verdict.answer, verdict.rule) == (WAIT, "most_per_day")
    assert verdict.until == house_day_start(now + timedelta(days=1))
    assert _gate(ws, most_per_day=4).judge(_check_in(), now) == NO_RULE


def test_the_most_unanswered_counts_only_those_with_no_answer(ws: Path) -> None:
    now = utc_now()
    _started(ws, now - timedelta(minutes=5), answered=True)
    _started(ws, now - timedelta(minutes=4))
    _started(ws, now - timedelta(minutes=3))
    if house_day_start(now - timedelta(minutes=5)) != house_day_start(now):
        pytest.skip("run just after midnight: the messages fall on yesterday")
    assert _gate(ws, most_unanswered=2).judge(_check_in(), now).rule == "most_unanswered"
    assert _gate(ws, most_unanswered=3).judge(_check_in(), now) == NO_RULE


def test_the_most_spent_reads_the_wording_spent_for_that_person(ws: Path) -> None:
    from hirocli.services.ai_usage.store import UsageCall, record

    now = utc_now()
    record(ws, UsageCall(kind="question", source="hiro", use=USE_STARTED, person_id="", cost=0.15), now)
    record(ws, UsageCall(kind="question", source="hiro", use="chat", person_id="", cost=5.0), now)  # not Hiro starting
    assert _gate(ws, most_spent=0.20).judge(_check_in(), now) == NO_RULE
    record(ws, UsageCall(kind="question", source="hiro", use=USE_STARTED, person_id="", cost=0.10), now)
    verdict = _gate(ws, most_spent=0.20).judge(_check_in(), now)
    assert (verdict.answer, verdict.rule) == (WAIT, "most_spent")
    assert "$0.25 spent today" in verdict.words


def test_the_first_answer_decides(ws: Path) -> None:
    now = utc_now()
    start = (now - timedelta(hours=1)).astimezone().strftime("%H:%M")
    end = (now + timedelta(hours=1)).astimezone().strftime("%H:%M")
    # Hiro starts nothing comes before quiet hours: dropped, not held
    assert _gate(ws, starts_nothing=True, quiet_from=start, quiet_to=end).judge(_check_in(), now).rule == \
        "starts_nothing"


def test_a_rule_reads_facts_never_the_kind(ws: Path) -> None:
    """A due reminder with Hiro's moment is judged as a check-in: the rules read who chose the moment, not the kind."""
    gate = _gate(ws, starts_nothing=True)
    as_hiros = Event(kind=DUE_REMINDER.name, for_person="", chosen_by=CHOSEN_BY_HIRO, sending_id="d")
    assert gate.judge(as_hiros, utc_now()).rule == "starts_nothing"


def test_on_the_loop_a_rule_that_reads_counts_asks_to_be_judged_off_it(ws: Path) -> None:
    with pytest.raises(NeedsCounts):
        _gate(ws, gap_hours=4).judge(_check_in(), utc_now(), may_read=False)


def test_no_rule_lets_it_pass(ws: Path) -> None:
    assert _gate(ws).judge(_check_in(), utc_now()) == NO_RULE


def test_a_judgment_keeps_every_rule_it_read_in_order_with_its_answer(ws: Path) -> None:
    """The Events page shows each rule the gate read: nothing to say until the one that decides, which comes last."""
    now = utc_now()
    start = (now - timedelta(hours=1)).astimezone().strftime("%H:%M")
    end = (now + timedelta(hours=1)).astimezone().strftime("%H:%M")
    verdict = _gate(ws, quiet_from=start, quiet_to=end).judge(_check_in(), now)
    assert [(c.rule, c.answer) for c in verdict.checks] == [
        ("still_worth_sending", "next"), ("house_notice", "next"), ("person_chose", "next"),
        ("strong_importance", "next"),
        ("starts_nothing", "next"), ("quiet_hours", WAIT)]
    assert verdict.checks[-1].words == verdict.words and verdict.label == "Quiet hours"
    passed = _gate(ws).judge(_check_in(), now)
    assert passed == NO_RULE and passed.checks[-1].label == "No rule held it" and len(passed.checks) == 11
    mine = _gate(ws).judge(PERSON_MESSAGE.event(for_person="p", sending_id="m"), now, may_read=False)
    assert [(c.label, c.answer) for c in mine.checks] == [("Still worth sending", "next"),
                                                           ("A notice of the house", "next"),
                                                           ("A moment the person chose", PASS)]
