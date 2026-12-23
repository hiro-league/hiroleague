"""The system looks after the reminders (Hiro Row 1 - Mind A, phase 5): the reminder keeper and the next look.

- Each person's next-look wake-up follows their reminders, written with every change: the earliest next look of their
  open reminders Hiro follows up, gone when they have none.
- A next look is given what the person and Hiro said since the oldest of its reminders last reached the person, once for
  them all; one line says that none has reached them, or that nothing was said since.
- A next look reads only the reminders whose look has arrived, in one call of the reminder agent, and keeps what it
  decided for each of its four outcomes: nothing yet, a check-in planned, the reminder rewritten, closed.
- A reminder's fields follow a change the reminder agent reads (the exam turns into "how did it go?"), with no
  conversation turn: none of the character's reasoning is spent on it.
- An edit the person made while the agent thought wins.
- The failure path: the agent's call failing is one WARNING line, nothing changes, and each look moves to the next look
  moment.
- The look is the story ``core.reminder_look``, titled with how many it read and what it set.
- A setting changed on the page brings the next look to the next moment, so the words are brought in line.

The reminder agent's model is a stand-in (a paid provider): it answers what each test scripts.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from hirocli.domain import reminders as store
from hirocli.domain import wake_ups
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.message_store import _sync_save
from hirocli.domain.reminders import KEEPER, ReminderFields, look_purpose, next_moment
from hirocli.domain.said import CHECK_IN, MISSED_NOTICE, REMINDER, REPLY, SAID_KEY, Kind
from hirocli.services.reminders import agent
from hirocli.services.reminders.agent import LookAnswer, LookItem
from hirocli.services.reminders.keeper import ReminderKeeper


class _FakeModel:
    """The reminder agent's model: answers each call with the next scripted answer (or raises it), and keeps what it
    was sent and the answer form it was asked for."""

    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.sent: list[list[Any]] = []
        self.schemas: list[type] = []

    async def ainvoke(self, messages: list[Any]) -> Any:
        self.sent.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return {"raw": None, "parsed": answer, "parsing_error": None}


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> _FakeModel:
    fake = _FakeModel()

    def structured(_path: Path, schema: type) -> tuple[_FakeModel, str, str]:
        fake.schemas.append(schema)
        return fake, "fake:model", ""

    monkeypatch.setattr(agent, "_structured_model", structured)
    return fake


def _house(moment: datetime) -> str:
    """A moment as the agent writes it: the house's time, to the minute."""
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _fields(title: str = "Exam", **kw: Any) -> ReminderFields:
    return ReminderFields(title=title, prompt=kw.pop("prompt", f"{title}."), **kw)


def _due(ws: Path, title: str = "Exam", ago: timedelta = timedelta(hours=1), **kw: Any) -> store.Reminder:
    """A reminder of the owner whose next look arrived ``ago``."""
    return store.add(ws, get_default_user_id(ws), _fields(title, next_look=utc_iso(utc_now() - ago), **kw),
                     by_whom="hiro")


def _look(ws: Path) -> None:
    asyncio.run(ReminderKeeper(ws).look(get_default_user_id(ws)))


def test_a_persons_look_wake_up_follows_their_reminders(ws: Path) -> None:
    user = get_default_user_id(ws)
    later = utc_now().replace(second=0, microsecond=0) + timedelta(days=3)
    sooner = later - timedelta(days=1)
    a = store.add(ws, user, _fields("Filter", next_look=utc_iso(later)), by_whom="hiro")
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == later  # type: ignore[union-attr]
    b = store.add(ws, user, _fields("Exam", next_look=utc_iso(sooner)), by_whom="hiro")
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == sooner  # type: ignore[union-attr]  # the earliest
    store.add(ws, user, _fields("Plain", next_look=utc_iso(sooner - timedelta(hours=5)), follow_up=False),
              by_whom="hiro")
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == sooner  # type: ignore[union-attr]  # a plain one: no look
    store.close(ws, b.id, "done", by_whom="hiro")
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == later  # type: ignore[union-attr]
    store.delete(ws, a.id)
    assert wake_ups.get(ws, KEEPER, look_purpose(user)) is None


def test_the_keepers_start_plans_looks_for_reminders_kept_before_it(ws: Path) -> None:
    user = get_default_user_id(ws)
    at = utc_now().replace(second=0, microsecond=0) + timedelta(days=2)
    store.add(ws, user, _fields(next_look=utc_iso(at)), by_whom="hiro")
    wake_ups.remove(ws, KEEPER, look_purpose(user))  # as a reminder phase 4 kept has none
    wake_ups.set_job(ws, KEEPER, look_purpose(999), utc_now())  # one left for a person with no reminder
    asyncio.run(ReminderKeeper(ws).prepare())
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == at  # type: ignore[union-attr]
    assert wake_ups.get(ws, KEEPER, look_purpose(999)) is None


def test_a_look_reads_only_the_reminders_whose_look_has_arrived(ws: Path, model: _FakeModel) -> None:
    due = _due(ws, "Exam")
    not_yet = store.add(ws, get_default_user_id(ws), _fields("Filter", next_look=utc_iso(utc_now() + timedelta(days=2))),
                        by_whom="hiro")
    following = next_moment(utc_now()) + timedelta(days=1)
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=due.id, outcome="nothing_yet",
                                                        next_look=_house(following))]))
    _look(ws)
    assert model.schemas == [LookAnswer]
    told = model.sent[0][1].content
    assert f'"id": {due.id}' in told and f'"id": {not_yet.id}' not in told
    assert "Moments for a next look: 08:00, 13:00, 19:00" in told and '"record": [' in told
    after = store.get(ws, due.id)
    assert after is not None and parse_iso8601_utc(after.next_look) == following.replace(second=0, microsecond=0)
    assert [r.what for r in store.records(ws, due.id)] == ["added"]  # nothing yet: nothing recorded


# -- what was said since the reminders reached the person ----------------------------------------------------------------


def _message(ws: Path, external_id: str, words: str, at: datetime, kind: Kind | None = None, **marks: Any) -> None:
    """A message kept in the owner's conversation: theirs, or Hiro's of a ``kind``."""
    user = get_default_user_id(ws)
    _sync_save(ws, external_id=external_id, channel_id=int(person_conversation(ws, user).id), user_id=user,
               sender_type="agent" if kind else "user", sender_id="hiro" if kind else "owner", content_type="text",
               body=words, metadata={**({SAID_KEY: {"kind": kind.name}} if kind else {}), **marks}, created_at=utc_iso(at))


def _reached(ws: Path, reminders: list[store.Reminder], at: datetime, monkeypatch: pytest.MonkeyPatch,
             kind: Kind = REMINDER, recorded: timedelta = timedelta(seconds=9)) -> None:
    """One message brought ``reminders`` up at ``at``: kept in the conversation, then recorded once the send answered."""
    moment = at.replace(microsecond=0)
    _message(ws, store.sending_id(kind.name, [r.id for r in reminders], store.stamp(moment)), "Don't forget!", at, kind)
    with monkeypatch.context() as clock:
        clock.setattr(store, "utc_now", lambda: at + recorded)
        for r in reminders:
            store.record_sending(ws, r.id, "sent", moment)


def _told(ws: Path, model: _FakeModel) -> str:
    """What the agent was told of the conversation at a look: all that follows the reminders."""
    model.answers.append(LookAnswer(reminders=[]))
    _look(ws)
    return str(model.sent[-1][1].content).split("}\n\n")[-1]


def _words(at: datetime) -> str:
    return at.astimezone().strftime("%A %Y-%m-%d %H:%M")


def test_a_look_is_given_once_what_both_said_since_the_oldest_reminder_reached_the_person(
    ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    plumber, bill, idea = _due(ws, "Plumber"), _due(ws, "Bill"), _due(ws, "Idea")
    oldest = utc_now() - timedelta(hours=30)
    _message(ws, "m-0", "Good morning", oldest - timedelta(hours=1))
    _reached(ws, [plumber], oldest, monkeypatch)
    # Written while the send was still answering: kept before the record of it, and said since all the same
    _message(ws, "m-1", "I'm on it,\ncalling him now", oldest + timedelta(seconds=4))
    _message(ws, "r-1", "Great", oldest + timedelta(seconds=20), REPLY, in_reply_to="m-1")
    _reached(ws, [bill], oldest + timedelta(hours=20), monkeypatch)
    _message(ws, "n-1", "I was off for a while", oldest + timedelta(hours=21), MISSED_NOTICE)
    _message(ws, "m-2", "", oldest + timedelta(hours=22), pictures=["A paid electricity bill"])
    said = _told(ws, model)
    assert said.splitlines() == [
        f"What was said since {_words(oldest)}, when the oldest of these reminders reached the owner:",
        f"[{_words(oldest + timedelta(seconds=4))}] the owner: I'm on it, calling him now",
        f"[{_words(oldest + timedelta(seconds=20))}] Hiro: Great",
        f"[{_words(oldest + timedelta(hours=20))}] Hiro: Don't forget!",
        f"[{_words(oldest + timedelta(hours=22))}] the owner: [A picture: A paid electricity bill]",
    ]
    assert str(model.sent[0][1].content).count("What was said since") == 1
    assert f'"id": {idea.id}' in model.sent[0][1].content  # one that never reached them is read with the others


def test_a_look_starts_from_the_last_time_each_reminder_reached_the_person(
    ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    pills, water = _due(ws, "Pills"), _due(ws, "Water")
    now = utc_now()
    _reached(ws, [pills, water], now - timedelta(days=3), monkeypatch)
    _message(ws, "m-1", "Took them", now - timedelta(days=2, hours=23))
    _reached(ws, [water, pills], now - timedelta(days=1), monkeypatch, kind=CHECK_IN)  # one message for the two
    _message(ws, "m-2", "Not yet", now - timedelta(hours=20))
    assert _told(ws, model).splitlines() == [
        f"What was said since {_words(now - timedelta(days=1))}, when the oldest of these reminders reached the owner:",
        f"[{_words(now - timedelta(hours=20))}] the owner: Not yet"]


def test_a_look_says_when_nothing_was_said_since(ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    exam = _due(ws, "Exam")
    _message(ws, "m-0", "Good morning", utc_now() - timedelta(hours=9))
    _reached(ws, [exam], utc_now() - timedelta(hours=8), monkeypatch)
    assert _told(ws, model) == "Nothing has been said since these reminders reached the owner."


def test_a_look_says_when_none_of_its_reminders_has_reached_the_person(ws: Path, model: _FakeModel) -> None:
    exam = _due(ws, "Exam")
    _message(ws, "m-0", "Good morning", utc_now() - timedelta(minutes=9))
    store.record_sending(ws, exam.id, "held", utc_now())  # held at the gate: they never saw it
    assert _told(ws, model) == "None of these reminders has reached the owner yet."


def test_a_reminder_whose_message_is_gone_counts_from_its_record(ws: Path, model: _FakeModel) -> None:
    exam = _due(ws, "Exam")
    store.record_sending(ws, exam.id, "sent", utc_now() - timedelta(hours=1))
    _message(ws, "m-1", "It went well", utc_now() + timedelta(seconds=2))
    assert _told(ws, model).splitlines()[-1].endswith("] the owner: It went well")


def test_a_look_with_nothing_due_calls_no_ai(ws: Path, model: _FakeModel) -> None:
    store.add(ws, get_default_user_id(ws), _fields(next_look=utc_iso(utc_now() + timedelta(days=1))), by_whom="hiro")
    _look(ws)
    assert model.sent == []


def test_a_check_in_planned_is_kept_with_its_moment_and_words(ws: Path, model: _FakeModel) -> None:
    bill = _due(ws, "Electricity bill", deadline=(utc_now().astimezone().date() + timedelta(days=1)).isoformat())
    at = utc_now() + timedelta(hours=3)
    model.answers.append(LookAnswer(reminders=[LookItem(
        reminder_id=bill.id, outcome="check_in", check_in_at=_house(at), check_in_note="The bill is due tomorrow: paid?",
        next_look=_house(at + timedelta(days=1)), why="the deadline is tomorrow")]))
    _look(ws)
    after = store.get(ws, bill.id)
    assert after is not None and after.check_in_note == "The bill is due tomorrow: paid?"
    assert parse_iso8601_utc(after.check_in_at) == at.replace(second=0, microsecond=0)
    record = store.records(ws, bill.id)[-1]
    assert (record.what, record.by_whom, record.moment) == ("check_in", "agent", after.check_in_at)
    assert store.history_words(record) == "A check-in planned by the reminder agent, looking again"


def test_a_check_in_with_no_next_look_has_one_after_it_only_when_the_person_asked(ws: Path, model: _FakeModel) -> None:
    """A fix: with no next look, a reminder whose check-in went out was never read again and stayed open for good."""
    asked, own = _due(ws, "Electricity bill"), _due(ws, "Jana's play", asked_by="hiro")
    at = (utc_now() + timedelta(hours=30)).replace(second=0, microsecond=0)
    model.answers.append(LookAnswer(reminders=[
        LookItem(reminder_id=r.id, outcome="check_in", check_in_at=_house(at), check_in_note="How is it?")
        for r in (asked, own)]))
    _look(ws)
    after, mine = store.get(ws, asked.id), store.get(ws, own.id)
    assert after is not None and parse_iso8601_utc(after.next_look) == next_moment(at)  # after the check-in, not now
    assert mine is not None and mine.next_look == "" and mine.status == "open"  # it closes with its check-in


def test_the_next_look_the_agent_sets_comes_after_the_check_in_it_plans(ws: Path, model: _FakeModel) -> None:
    """A fix: a check-in and the next look were both planned for 7 PM, and the look planned the same question again."""
    at = (utc_now() + timedelta(hours=30)).replace(second=0, microsecond=0)
    looks = {"Same moment": at, "Before it": at - timedelta(hours=5), "Past": utc_now() - timedelta(hours=5),
             "After it": at + timedelta(days=2)}
    kept = {title: _due(ws, title, asked_by="hiro") for title in looks}
    model.answers.append(LookAnswer(reminders=[
        LookItem(reminder_id=kept[title].id, outcome="check_in", check_in_at=_house(at), check_in_note="How is it?",
                 next_look=_house(look)) for title, look in looks.items()]))
    _look(ws)
    after = {title: store.get(ws, r.id).next_look for title, r in kept.items()}  # type: ignore[union-attr]
    first = utc_iso(next_moment(at))
    assert after == {"Same moment": first, "Before it": first, "Past": first, "After it": utc_iso(at + timedelta(days=2))}


def test_a_reminders_fields_follow_what_time_changed_with_no_conversation_turn(ws: Path, model: _FakeModel) -> None:
    exam = _due(ws, "Mark's exam", prompt="Mark's maths exam on Monday morning; ask how it went after.",
                date=(utc_now().astimezone().date() - timedelta(days=1)).isoformat(), about_person="Mark")
    rewritten = ReminderFields(title="How did Mark's exam go?", prompt="Mark had his maths exam yesterday: ask him how "
                               "it went.", about_person="Mark", importance="medium",
                               next_look=_house(utc_now() + timedelta(days=2)))
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=exam.id, outcome="changed", reminder=rewritten,
                                                        why="the exam has passed")]))
    _look(ws)
    after = store.get(ws, exam.id)
    assert after is not None and after.title == "How did Mark's exam go?" and after.date == ""
    assert after.status == "open" and not after.words_behind
    record = store.records(ws, exam.id)[-1]
    assert (record.what, record.by_whom, record.detail) == ("changed", "agent", "the exam has passed")
    assert len(model.sent) == 1  # the reminder agent's one call: no chat turn, no character
    # The prompt is the shared part and the next look's: never the note's instructions
    instructions = model.sent[0][0].content
    assert "## Writing a reminder" in instructions and "## At a next look" in instructions
    assert "## A note from Hiro" not in instructions


def test_a_rewritten_reminder_takes_its_next_look_from_the_item_and_the_answer_form_rides_only_in_json_mode(
    ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    exam = _due(ws, "Mark's exam")
    later = utc_now() + timedelta(days=2)
    rewritten = ReminderFields(title="How did Mark's exam go?", prompt="Ask Mark how his exam went.")
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=exam.id, outcome="changed", reminder=rewritten,
                                                        next_look=_house(later), why="the exam has passed")]))
    # JSON mode (DeepSeek thinking) never sends the answer's form: the words that say it end the agent's text
    monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (model, "fake:model", "\n\nTHE FORM"))
    _look(ws)
    after = store.get(ws, exam.id)
    assert after is not None and after.next_look == utc_iso(parse_iso8601_utc(store.house_to_utc(_house(later))))
    assert str(model.sent[-1][-1].content).endswith("THE FORM")


def test_a_rewritten_reminder_with_no_next_look_is_read_again_at_the_next_moment(ws: Path, model: _FakeModel) -> None:
    exam = _due(ws, "Mark's exam")
    rewritten = ReminderFields(title="How did Mark's exam go?", prompt="Ask Mark how his exam went.")
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=exam.id, outcome="changed", reminder=rewritten)]))
    _look(ws)
    after = store.get(ws, exam.id)
    assert after is not None and parse_iso8601_utc(after.next_look) == next_moment(utc_now())


def test_a_reminder_that_is_over_is_closed(ws: Path, model: _FakeModel) -> None:
    sale = _due(ws, "Shoe sale")
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=sale.id, outcome="over", closing="dropped",
                                                        why="the sale ended")]))
    _look(ws)
    after = store.get(ws, sale.id)
    assert after is not None and after.status == "dropped" and after.closed_at
    assert wake_ups.get(ws, KEEPER, look_purpose(get_default_user_id(ws))) is None  # nothing left to look at


def test_an_edit_made_while_the_agent_thought_wins(ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    exam = _due(ws, "Exam")
    real_look = agent.look

    async def look_while_edited(*args: Any, **kwargs: Any) -> LookAnswer:
        answer = await real_look(*args, **kwargs)
        await asyncio.to_thread(store.edit, ws, exam.id, _fields("Exam", prompt="Exam moved to Friday.",
                                                                 next_look=utc_iso(utc_now() + timedelta(days=4))),
                                "open", by_whom="page")
        return answer

    monkeypatch.setattr(agent, "look", look_while_edited)
    model.answers.append(LookAnswer(reminders=[LookItem(reminder_id=exam.id, outcome="over", why="passed")]))
    _look(ws)
    after = store.get(ws, exam.id)
    assert after is not None and after.status == "open" and after.prompt == "Exam moved to Friday."


def test_a_failed_look_changes_nothing_moves_each_look_and_is_one_warning(ws: Path, model: _FakeModel,
                                                                        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="REMINDERS.AGENT")
    exam, bill = _due(ws, "Exam"), _due(ws, "Bill", ago=timedelta(minutes=5))
    model.answers.append(RuntimeError("provider down"))
    _look(ws)
    lines = [r for r in caplog.records if r.name == "REMINDERS.AGENT" and "AI call failed" in r.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING
    fields = getattr(lines[0], ATTRIBUTES)
    assert (fields["command"], fields["error_type"]) == ("look", "RuntimeError")
    soon = next_moment(utc_now())
    for seen in (exam, bill):
        after = store.get(ws, seen.id)
        assert after is not None and after.title == seen.title and after.status == "open"
        assert parse_iso8601_utc(after.next_look) == soon
    assert wake_ups.get(ws, KEEPER, look_purpose(get_default_user_id(ws))).at == soon  # type: ignore[union-attr]


def test_a_reminder_the_agent_left_out_is_read_again_at_the_next_moment(ws: Path, model: _FakeModel) -> None:
    exam, bill = _due(ws, "Exam"), _due(ws, "Bill")
    model.answers.append(LookAnswer(reminders=[
        LookItem(reminder_id=exam.id, outcome="nothing_yet", next_look=_house(utc_now() + timedelta(days=3))),
        LookItem(reminder_id=4242, outcome="over"),  # one it wasn't given: ignored
    ]))
    _look(ws)
    after = store.get(ws, bill.id)
    assert after is not None and parse_iso8601_utc(after.next_look) == next_moment(utc_now())


def test_the_look_is_the_reminder_look_story_titled_with_what_it_set(ws: Path, model: _FakeModel,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    exam, bill = _due(ws, "Exam"), _due(ws, "Bill")
    model.answers.append(LookAnswer(reminders=[
        LookItem(reminder_id=exam.id, outcome="nothing_yet", next_look=_house(utc_now() + timedelta(days=3))),
        LookItem(reminder_id=bill.id, outcome="over", closing="done"),
    ]))
    _look(ws)
    fields = [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]
    named = [f for f in fields if f.get("story.name") == "core.reminder_look"]
    assert named and named[0]["story.kind"] == "round"
    titles = {f.get("story.title") for f in named}
    assert "Reading 2 reminder(s) for the owner" in titles
    assert "2 reminder(s) read for the owner: 1 nothing yet, 1 closed" in titles


def test_a_quiet_look_names_no_story(ws: Path, model: _FakeModel, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    store.add(ws, get_default_user_id(ws), _fields(next_look=utc_iso(utc_now() + timedelta(days=1))), by_whom="hiro")
    _look(ws)
    assert not any((getattr(r, ATTRIBUTES, {}) or {}).get("story.name") for r in caplog.records)


def test_a_setting_changed_on_the_page_brings_the_next_look_to_the_next_moment(ws: Path) -> None:
    user = get_default_user_id(ws)
    far = utc_now() + timedelta(days=20)
    kept = store.add(ws, user, _fields(date=(utc_now().astimezone().date() + timedelta(days=30)).isoformat(),
                                       time="15:00", next_look=utc_iso(far)), by_whom="hiro")
    moved = store.edit(ws, kept.id, kept.model_copy(update={"time": "16:00"}), "open", by_whom="page")
    assert moved.words_behind and parse_iso8601_utc(moved.next_look) == next_moment(utc_now())
    assert wake_ups.get(ws, KEEPER, look_purpose(user)).at == next_moment(utc_now())  # type: ignore[union-attr]
    plain = store.edit(ws, kept.id, moved.model_copy(update={"time": "17:00", "follow_up": False, "next_look": ""}),
                       "open", by_whom="page")
    assert plain.next_look == ""  # a plain reminder has no next look
    assert wake_ups.get(ws, KEEPER, look_purpose(user)) is None


def test_the_next_moment_is_the_first_look_moment_after_now() -> None:
    morning = datetime(2026, 12, 7, 7, 30).astimezone()
    assert next_moment(morning).strftime("%H:%M") == "08:00"
    assert next_moment(morning.replace(hour=8, minute=0)).strftime("%H:%M") == "13:00"
    late = next_moment(morning.replace(hour=21))
    assert (late.day, late.strftime("%H:%M")) == (8, "08:00")


def _rounds(ws: Path) -> list[dict[str, Any]]:
    import json
    import sqlite3

    from hirocli.domain.data_store import data_db_path

    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM look_rounds ORDER BY id").fetchall()
    return [{**dict(r), "items": json.loads(r["items"])} for r in rows]


def test_a_look_round_is_kept_for_the_events_page_with_what_came_of_each(ws: Path, model: _FakeModel) -> None:
    exam, bill, left = _due(ws, "Exam"), _due(ws, "Bill"), _due(ws, "Filter")
    at = utc_now() + timedelta(hours=3)
    model.answers.append(LookAnswer(reminders=[
        LookItem(reminder_id=exam.id, outcome="nothing_yet", next_look=_house(utc_now() + timedelta(days=3))),
        LookItem(reminder_id=bill.id, outcome="check_in", check_in_at=_house(at), check_in_note="Paid the bill?"),
    ]))
    _look(ws)
    [kept] = _rounds(ws)
    assert kept["person"] == "the owner" and len(kept["story_id"]) == 32
    assert kept["outcome"] == "1 looked again later, 1 nothing yet, 1 check-in planned"
    by_title = {i["reminder"]: i for i in kept["items"]}
    assert by_title["Exam"]["outcome"] == "nothing_yet" and by_title["Exam"]["did"].startswith("Next look ")
    assert by_title["Bill"]["did"].endswith(': "Paid the bill?"') and by_title["Bill"]["read"] == list(agent.LOOK_READS)
    assert by_title["Filter"]["outcome"] == "left_out" and left.id == by_title["Filter"]["reminder_id"]


def test_a_failed_look_round_is_kept_as_failed(ws: Path, model: _FakeModel) -> None:
    _due(ws, "Exam")
    model.answers.append(RuntimeError("provider down"))
    _look(ws)
    [kept] = _rounds(ws)
    assert kept["outcome"] == "failed" and [i["outcome"] for i in kept["items"]] == ["not_read"]
    assert kept["items"][0]["did"].startswith("Not read: The reminder agent couldn't be reached")
