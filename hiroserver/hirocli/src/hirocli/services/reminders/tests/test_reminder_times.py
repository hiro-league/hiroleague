"""Each time a reminder came round, what became of it, and the page's ticks (``domain/reminders.py``: ``times_of`` and
``mark``), with the emoji that shows what a reminder is about.

- One that happens once has one time, and its answer is its status. A repeating one has each time it moved on from,
  each with an answer of its own, and the one coming.
- Marking its coming time moves it on; taking that back brings it back to that time, and it is brought up at it again.
- An early alert, a date only passed over and a check-in are no times of their own.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.timestamps import parse_iso8601_utc, utc_now

from hirocli.domain import reminders as store
from hirocli.domain import wake_ups
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.reminders import KEEPER, Reminder, ReminderError, ReminderFields, ReminderRecord, Repeat, due_purpose

PARTS = {"morning": "06:00", "afternoon": "12:00", "evening": "17:00", "night": "21:00"}
DAILY = Repeat(unit="day")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _local(day: date, clock: str) -> datetime:
    hour, minute = (int(x) for x in clock.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(UTC)


def _today() -> date:
    return datetime.now().astimezone().date()


def _soon(minutes: int = 10) -> tuple[dict[str, str], datetime]:
    """The date and time ``minutes`` from now as fields, and the moment."""
    moment = (utc_now() + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    local = moment.astimezone()
    return {"date": local.date().isoformat(), "time": local.strftime("%H:%M")}, moment


def _add(ws: Path, title: str = "Pill", **kw: Any) -> Reminder:
    return store.add(ws, get_default_user_id(ws), ReminderFields(title=title, prompt=f"{title}.", **kw), by_whom="hiro")


def _states(ws: Path, rid: int) -> list[tuple[str, str]]:
    r = store.get(ws, rid)
    assert r is not None
    return [(t.at, t.state) for t in store.times(ws, r, store.records(ws, rid))]


def _whats(ws: Path, rid: int) -> list[str]:
    return [r.what for r in store.records(ws, rid)]


# -- the times (pure) ------------------------------------------------------------------------------------------------

DAY = date(2026, 6, 12)
NOW = _local(DAY, "20:00")


def _once(**kw: Any) -> Reminder:
    return Reminder(**{"id": 1, "user_id": 1, "title": "Dentist", "prompt": "Dentist.", **kw})


def _one(r: Reminder) -> tuple[str, bool, str]:
    [t] = store.times_of(r, [], PARTS, NOW)
    return t.at, t.all_day, t.state


def test_one_that_happens_once_has_its_own_time_and_its_status_is_the_answer() -> None:
    at = store.stamp(_local(DAY, "19:00"))
    assert _one(_once(date="2026-06-12", time="19:00")) == (at, False, "unmarked")
    assert _one(_once(date="2026-06-12", time="19:00", status="done")) == (at, False, "done")
    assert _one(_once(date="2026-06-12", time="19:00", status="dropped")) == (at, False, "missed")
    assert _one(_once(date="2026-06-13", time="19:00"))[2] == "coming"
    assert store.times_of(_once(date="2026-06-13", status="paused"), [], PARTS, NOW) == []


def test_a_day_with_no_time_a_deadline_alone_and_no_day_at_all() -> None:
    assert _one(_once(date="2026-06-13"))[1:] == (True, "coming")
    assert _one(_once(date="2026-06-13", part_of_day="evening")) == (store.stamp(_local(date(2026, 6, 13), "17:00")), False,
                                                                     "coming")
    assert _one(_once(deadline="2026-06-15"))[1:] == (True, "coming")
    assert store.times_of(_once(), [], PARTS, NOW) == []
    assert _one(_once(status="done", closed_at="2026-06-12T09:10:11.500Z")) == ("2026-06-12T09:10:11Z", False, "done")


def _record(what: str, day: int, clock: str = "09:00") -> ReminderRecord:
    return ReminderRecord(id=0, reminder_id=1, what=what, moment=store.stamp(_local(date(2026, 6, day), clock)))


def test_a_repeating_one_has_each_time_it_moved_on_from_and_the_one_coming() -> None:
    history = [
        _record("next_time", 8),  # already gone when it was written: only passed over
        _record("sent", 10, "08:00"),  # an early alert
        _record("sent", 10), _record("next_time", 10), _record("done_once", 10),
        _record("not_sent", 11), _record("next_time", 11),
        _record("sent", 11, "13:00"),  # a check-in
        _record("sent", 12), _record("next_time", 12), _record("missed_once", 12),
    ]
    r = _once(date="2026-06-13", time="09:00", repeat=DAILY)
    found = [(parse_iso8601_utc(t.at).astimezone().day, t.state) for t in store.times_of(r, history, PARTS, NOW)]
    assert found == [(10, "done"), (11, "unmarked"), (12, "missed"), (13, "coming")]
    for status in ("paused", "dropped", "done"):
        assert len(store.times_of(r.model_copy(update={"status": status}), history, PARTS, NOW)) == 3


# -- marking ---------------------------------------------------------------------------------------------------------


def test_a_past_time_is_answered_changed_and_taken_back_and_the_reminder_stays_where_it_is(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, date=tomorrow.isoformat(), time="08:00", repeat=DAILY)
    moment = _local(tomorrow, "08:00")
    store.record_sending(ws, r.id, "sent", moment)
    ahead = store.get(ws, r.id)
    for answer, what in (("done", "done_once"), ("missed", "missed_once"), ("missed", "missed_once")):
        store.mark(ws, r.id, [moment], answer, by_whom="page")  # type: ignore[arg-type]
        assert _states(ws, r.id)[0] == (store.stamp(moment), answer)
        assert [w for w in _whats(ws, r.id) if w in store.ANSWERS] == [what]  # one answer for a time
    after = store.get(ws, r.id)
    assert after is not None and ahead is not None and after.date == ahead.date


def test_the_coming_time_marked_done_moves_it_on_and_taking_it_back_brings_it_back(ws: Path) -> None:
    when, moment = _soon()
    r = _add(ws, **when, repeat=DAILY)
    moved = store.mark(ws, r.id, [moment], "done", by_whom="page")
    assert (moved.date, moved.status) == ((moment + timedelta(days=1)).astimezone().date().isoformat(), "open")
    assert [s for _, s in _states(ws, r.id)] == ["done", "coming"]
    back = store.mark(ws, r.id, [moment], "unmarked", by_whom="page")
    assert (back.date, back.time) == (when["date"], when["time"])
    assert _states(ws, r.id) == [(store.stamp(moment), "coming")]
    found = wake_ups.get(ws, KEEPER, due_purpose(r.id))
    assert found is not None and found.at == moment  # it is brought up after all
    assert "next_time" not in _whats(ws, r.id)


def test_a_time_done_early_and_taken_back_once_it_has_passed_is_left_unmarked(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    when, moment = _soon()
    r = _add(ws, **when, repeat=DAILY)
    moved = store.mark(ws, r.id, [moment], "done", by_whom="page")
    monkeypatch.setattr(store, "utc_now", lambda: moment + timedelta(minutes=5))
    after = store.mark(ws, r.id, [moment], "unmarked", by_whom="page")
    assert after.date == moved.date
    assert [s for _, s in _states(ws, r.id)] == ["unmarked", "coming"]


def test_the_last_time_of_a_course_ends_it_and_taking_it_back_opens_it_again(ws: Path) -> None:
    when, moment = _soon()
    r = _add(ws, "Antibiotics", **when, repeat=Repeat(unit="day", ends_after=1))
    ended = store.mark(ws, r.id, [moment], "done", by_whom="page")
    assert ended.status == "done" and ended.closed_at and _states(ws, r.id) == [(store.stamp(moment), "done")]
    back = store.mark(ws, r.id, [moment], "unmarked", by_whom="page")
    assert (back.status, back.closed_at) == ("open", "") and _states(ws, r.id) == [(store.stamp(moment), "coming")]


def test_one_counted_from_when_it_was_done_waits_again_when_its_done_is_taken_back(ws: Path) -> None:
    tomorrow = _today() + timedelta(days=1)
    r = _add(ws, "AC filter", date=tomorrow.isoformat(), time="10:00",
             repeat=Repeat(unit="month", every=3, counted_from="done"))
    moment = _local(tomorrow, "10:00")
    store.record_sending(ws, r.id, "sent", moment)
    assert store.mark(ws, r.id, [moment], "done", by_whom="page").date > tomorrow.isoformat()
    assert store.mark(ws, r.id, [moment], "unmarked", by_whom="page").date == tomorrow.isoformat()
    assert store.mark(ws, r.id, [moment], "missed", by_whom="page").date > tomorrow.isoformat()  # it goes round again


def test_one_that_happens_once_is_closed_by_its_tick_and_opened_again(ws: Path) -> None:
    when, moment = _soon()
    r = _add(ws, "Dentist", **when)
    assert store.mark(ws, r.id, [moment], "done", by_whom="page").status == "done"
    missed = store.mark(ws, r.id, [moment], "missed", by_whom="page")
    assert missed.status == "dropped" and missed.closed_at
    back = store.mark(ws, r.id, [moment], "unmarked", by_whom="page")
    assert (back.status, back.closed_at) == ("open", "")
    assert _whats(ws, r.id)[1:] == ["done", "dropped", "reopened"]


def test_said_done_in_a_chat_takes_the_place_of_missed(ws: Path) -> None:
    when, moment = _soon()
    r = _add(ws, **when, repeat=DAILY)
    store.record_sending(ws, r.id, "sent", moment)
    store.mark(ws, r.id, [moment], "missed", by_whom="page")
    store.close(ws, r.id, "done", by_whom="hiro")
    assert _states(ws, r.id)[0] == (store.stamp(moment), "done")


def test_a_time_it_never_had_is_refused_in_words_and_nothing_is_marked(ws: Path) -> None:
    when, moment = _soon()
    r = _add(ws, **when, repeat=DAILY)
    with pytest.raises(ReminderError, match="no longer comes at that time"):
        store.mark(ws, r.id, [moment, moment + timedelta(hours=3)], "done", by_whom="page")
    assert _whats(ws, r.id) == ["added"]
    with pytest.raises(ReminderError, match="doesn't exist"):
        store.mark(ws, 999, [moment], "done", by_whom="page")


# -- the page's tool ---------------------------------------------------------------------------------------------------


@pytest.fixture
def on_the_page(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.tools import reminders as tools

    monkeypatch.setattr(tools, "_who", lambda _acting, path: (get_default_user_id(path), "Michel", "owner"))


def test_the_page_marks_the_times_it_was_given_and_reads_them_back(ws: Path, on_the_page: None) -> None:
    from hirocli.tools.reminders import ReminderListTool, ReminderMarkTool

    when, _ = _soon()
    r = _add(ws, **when, repeat=DAILY)
    [listed] = ReminderListTool().execute(workspace_path=ws).reminders
    [coming] = listed["times"]
    saved = ReminderMarkTool().execute(r.id, [coming["at"]], "done", workspace_path=ws).reminder
    assert saved is not None and [t["state"] for t in saved["times"]] == ["done", "coming"]
    assert any(h["text"].startswith("Done for this time: ") for h in saved["history"])


def test_a_mark_the_page_cant_save_says_why_in_words(ws: Path, on_the_page: None) -> None:
    from hirocli.domain.data_store import chat_user_id
    from hirocli.tools.reminders import ReminderMarkTool

    when, moment = _soon()
    mine = _add(ws, **when)
    theirs = store.add(ws, chat_user_id(ws, "lina", owner=False), ReminderFields(title="Lina's", prompt="Hers.", **when),
                       by_whom="hiro")
    at = store.stamp(moment)
    for rid, times, answer, words in ((mine.id, [at], "perhaps", "The answer is done"), (mine.id, ["soon"], "done", "can't be read"),
                                      (mine.id, [], "done", "no longer comes"), (theirs.id, [at], "done", "no reminder")):
        refused = ReminderMarkTool().execute(rid, times, answer, workspace_path=ws)
        assert refused.outcome == "not_kept" and words in refused.message
    assert store.get(ws, theirs.id).status == "open"  # type: ignore[union-attr]


# -- the emoji ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("given", "kept"), [
    ("💊", "💊"), ("💊 pill", "💊"), ("🎄🎁", "🎄"), ("👨‍👩‍👧", "👨‍👩‍👧"), ("🇪🇬", "🇪🇬"), ("❤️", "❤️"), ("👍🏽", "👍🏽"), ("1️⃣", "1️⃣"), ("™️", "™️"),
    ("pill", ""), ("Pay 3 bills", ""), ("", ""),
])
def test_one_emoji_is_kept_and_anything_else_left_out(given: str, kept: str) -> None:
    assert ReminderFields(title="Pill", prompt="Pill.", emoji=given).emoji == kept


def test_a_rewrite_with_no_emoji_keeps_the_one_it_had_and_one_with_its_own_changes_it(ws: Path) -> None:
    r = _add(ws, emoji="💊")
    plain = ReminderFields(title="Pill", prompt="Pill, at night.")
    assert store.change(ws, r.id, plain, by_whom="hiro").emoji == "💊"
    seen = store.get(ws, r.id)
    assert seen is not None
    looked = store.apply_look(ws, seen, "changed", fields=plain)
    assert looked is not None and looked.emoji == "💊"
    assert store.change(ws, r.id, plain.model_copy(update={"emoji": "🌙"}), by_whom="hiro").emoji == "🌙"


def test_an_emoji_picked_on_the_page_asks_the_agent_for_no_rewrite(ws: Path) -> None:
    r = _add(ws, date=(_today() + timedelta(days=3)).isoformat())
    fields = ReminderFields.model_validate(r.model_dump(include=set(ReminderFields.model_fields)))
    saved = store.edit(ws, r.id, fields.model_copy(update={"emoji": "🦷"}), "open", by_whom="page")
    assert (saved.emoji, saved.words_behind, saved.next_look) == ("🦷", False, r.next_look)
    assert _whats(ws, r.id)[-1] == "changed"
    assert store.edit(ws, r.id, fields, "open", by_whom="page").emoji == ""


def test_hiro_is_not_handed_the_emoji(ws: Path) -> None:
    from hirocli.services.reminders.service import find_reminders

    _add(ws, emoji="💊")
    [found] = find_reminders(ws, get_default_user_id(ws)).reminders
    assert "emoji" not in found
