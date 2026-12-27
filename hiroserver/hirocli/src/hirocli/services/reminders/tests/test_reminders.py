"""Plain reminders (Hiro Row 1 - Mind A, phase 4): the reminders tool, the reminder agent and the store.

- Add waits for the reminder agent and keeps what it decided: each of its four answers (added, already there,
  changed, not sure); not sure and a failed call write nothing. Its prompt is the shared part and the note's; it
  reads of each reminder only the fields that hold something, and none that only a next look acts on.
- A time already past is refused by code, for a reminder that happens once.
- Change rewrites the reminder through the agent; done and cancel close it by code; find matches by words, dates and
  a person, each as one short line.
- A person's reminders are reached by that person only, on Hiro's path (the tool adapter, held to the turn's person)
  as through the commands.
- The failure path: the agent's AI call failing is one WARNING line, with its fields, and nothing is kept.

The reminder agent's model is a stand-in (a paid provider): it answers what each test scripts.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES

from hirocli.domain import reminders as store
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.reminders import Reminder, ReminderFields, house_to_utc
from hirocli.services.reminders import agent, service
from hirocli.services.reminders.agent import AgentAnswer
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.reminders import ReminderFindTool, ReminderKeepTool
from hirocli.tools.rights import Acting, acting_as


class _FakeModel:
    """The reminder agent's model: answers each call with the next scripted answer (or raises it), and keeps what it
    was sent."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.sent: list[list[Any]] = []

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
    monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (fake, "fake:model", ""))
    return fake


def _today() -> date:
    return datetime.now().astimezone().date()  # the house's day, as the code reads it


def _future(days: int = 3) -> str:
    return (_today() + timedelta(days=days)).isoformat()


def _fields(title: str = "Dentist", **kw: Any) -> ReminderFields:
    return ReminderFields(title=title, prompt=kw.pop("prompt", f"{title}, at the clinic."), **kw)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _add(ws: Path, user: int, note: str = "Remind me about the dentist", **kw: Any) -> service.NoteResult:
    return _run(service.add_note(ws, user, person="Misho", note=note, by_whom="hiro", **kw))


# -- the store -------------------------------------------------------------------------------------------------------


def test_a_reminder_keeps_its_words_and_fields_and_each_change_is_recorded(ws: Path) -> None:
    user = get_default_user_id(ws)
    kept = store.add(ws, user, _fields(date=_future(), time="15:00", early_alerts=[60, 1440],
                                       repeat={"unit": "month", "every": 3}, importance="strong",
                                       next_look="2030-01-02 08:00"), by_whom="hiro", detail="the note")
    again = store.get(ws, kept.id)
    assert again is not None and again.time == "15:00" and again.early_alerts == [1440, 60]
    assert again.repeat is not None and again.repeat.every == 3 and again.importance == "strong"
    assert again.next_look.endswith("Z")  # a moment with no zone is the house's, kept in UTC
    store.close(ws, kept.id, "dropped", by_whom="hiro")  # cancelled (done, for a repeating one, is for this time)
    assert [(r.what, r.by_whom) for r in store.records(ws, kept.id)] == [("added", "hiro"), ("dropped", "hiro")]
    assert store.delete(ws, kept.id) and store.records(ws, kept.id) == []  # its records go with it


def test_a_field_that_isnt_a_date_or_a_time_is_refused() -> None:
    with pytest.raises(ValueError):
        _fields(date="2026-02-30")
    with pytest.raises(ValueError):
        _fields(time="25:00")


def test_the_reminders_a_note_is_compared_with_are_the_nearest_to_its_day(ws: Path) -> None:
    user = get_default_user_id(ws)
    for days, title in ((1, "Soon"), (10, "Later"), (40, "Far")):
        store.add(ws, user, _fields(title, date=_future(days)), by_whom="hiro")
    store.add(ws, user, _fields("Someday"), by_whom="hiro")
    around = _today() + timedelta(days=9)
    assert [r.title for r in store.nearest_open(ws, user, around, 2)] == ["Later", "Soon"]
    assert [r.title for r in store.nearest_open(ws, user, around, 2, dated=False)] == ["Someday", "Later"]


def test_the_agent_reads_only_the_fields_that_hold_something_and_a_note_leaves_out_what_only_a_look_acts_on() -> None:
    kept = Reminder(id=4, user_id=1, title="Pill", prompt="Take the pill at 8.", time="08:00", importance="strong",
                    next_look="2030-01-02 08:00", words_behind=True, check_in_note="Did you take it?",
                    check_in_at=house_to_utc("2030-01-02 09:00"), created_at="2029-12-01T10:00:00Z")
    note = agent._reminder_view(kept, look=False)
    assert note == {"id": 4, "title": "Pill", "prompt": "Take the pill at 8.", "time": "08:00",
                    "importance": "strong", "next_look": "2030-01-02 08:00"}  # its moments in the house's time
    look = agent._reminder_view(kept, look=True)
    assert look["words_behind"] is True and look["check_in_at"] == "2030-01-02 09:00"
    assert "status" not in look and "created_at" not in look and "follow_up" not in look  # at its default


# -- add: the agent's four answers -------------------------------------------------------------------------------------


def test_added_keeps_the_reminder_the_agent_wrote(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    model.answers.append(AgentAnswer(outcome="added", reminder=_fields(date=_future(), time="15:00")))
    result = _add(ws, user, date_hint=_future())
    assert result.outcome == "added" and result.reminder is not None
    assert store.get(ws, result.reminder["id"]) is not None
    sent = model.sent[0][1].content
    assert "The person: Misho" in sent and "What Hiro asks: add" in sent and "Remind me about the dentist" in sent
    # The prompt is the shared part and the note's: never the next look's instructions
    instructions = model.sent[0][0].content
    assert "## Writing a reminder" in instructions and "## A note from Hiro" in instructions
    assert "## At a next look" not in instructions


def test_already_there_keeps_nothing_new(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    have = store.add(ws, user, _fields(date=_future()), by_whom="hiro")
    model.answers.append(AgentAnswer(outcome="already_there", reminder_id=have.id))
    result = _add(ws, user)
    assert result.outcome == "already_there" and result.reminder is not None and result.reminder["id"] == have.id
    assert len(store.of_user(ws, user)) == 1
    assert f'"id": {have.id}' in model.sent[0][1].content  # the agent was shown the reminder it named


def test_changed_rewrites_the_reminder_the_person_had(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    have = store.add(ws, user, _fields(date=_future(), time="15:00"), by_whom="hiro")
    model.answers.append(AgentAnswer(outcome="changed", reminder_id=have.id,
                                     reminder=_fields(date=_future(4), time="10:00")))
    result = _add(ws, user, note="The dentist moved to Friday at 10")
    assert result.outcome == "changed"
    again = store.get(ws, have.id)
    assert again is not None and again.time == "10:00" and len(store.of_user(ws, user)) == 1
    assert [r.what for r in store.records(ws, have.id)] == ["added", "changed"]


def test_not_sure_writes_nothing_and_hands_hiro_the_question(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    have = store.add(ws, user, _fields(date=_future()), by_whom="hiro")
    model.answers.append(AgentAnswer(outcome="not_sure", reminder_id=have.id, question="Is this the same dentist visit?"))
    result = _add(ws, user)
    assert result.outcome == "not_sure" and result.question == "Is this the same dentist visit?"
    assert [r.what for r in store.records(ws, have.id)] == ["added"]


def test_an_answer_naming_a_reminder_it_wasnt_shown_is_not_used(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    model.answers.append(AgentAnswer(outcome="changed", reminder_id=999, reminder=_fields(date=_future())))
    assert _add(ws, user).outcome == "not_kept"
    assert store.of_user(ws, user) == []


def test_a_time_already_past_is_refused_and_nothing_is_kept(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    yesterday = (_today() - timedelta(days=1)).isoformat()
    model.answers.append(AgentAnswer(outcome="added", reminder=_fields(date=yesterday, time="09:00")))
    result = _add(ws, user)
    assert result.outcome == "not_kept" and "already passed" in result.message
    assert store.of_user(ws, user) == []


def test_already_past_is_a_rule_of_the_day_and_the_time() -> None:
    now = datetime(2026, 12, 5, 14, 30).astimezone()
    assert service.already_past(_fields(date="2026-12-05", time="14:00"), now)
    assert not service.already_past(_fields(date="2026-12-05", time="15:00"), now)
    assert not service.already_past(_fields(date="2026-12-05"), now)
    assert service.already_past(_fields(date="2026-12-04"), now)
    assert not service.already_past(_fields(date="2026-12-04", repeat={"unit": "month"}), now)


# -- the failure path ------------------------------------------------------------------------------------------------


def test_a_failed_ai_call_keeps_nothing_and_is_one_warning_line(ws: Path, model: _FakeModel,
                                                                caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="REMINDERS.AGENT")
    user = get_default_user_id(ws)
    model.answers.append(ConnectionError("provider down"))
    result = _add(ws, user)
    assert result.outcome == "not_kept" and "nothing was kept" in result.message
    assert "provider down" not in result.message  # never the exception's text to a person
    assert store.of_user(ws, user) == []
    lines = [r for r in caplog.records if r.name == "REMINDERS.AGENT" and "AI call failed" in r.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING
    fields = getattr(lines[0], ATTRIBUTES)
    assert fields["command"] == "add" and fields["model"] == "fake:model" and fields["error_type"] == "ConnectionError"


def test_no_ai_set_up_keeps_nothing_and_says_so(ws: Path) -> None:
    # The real model lookup: a test workspace is in no registry, so the agent has no AI
    result = _add(ws, get_default_user_id(ws))
    assert result.outcome == "not_kept" and "Reminders are off" in result.message


# -- change, close, find -----------------------------------------------------------------------------------------------


def test_change_rewrites_one_reminder_through_the_agent(ws: Path, model: _FakeModel) -> None:
    user = get_default_user_id(ws)
    have = store.add(ws, user, _fields(date=_future(), time="15:00"), by_whom="hiro")
    model.answers.append(AgentAnswer(outcome="changed", reminder_id=have.id, reminder=_fields(date=_future(), time="16:30")))
    result = _run(service.change_note(ws, user, have.id, person="Misho", note="Make it 4:30 PM", by_whom="hiro"))
    assert result.outcome == "changed" and store.get(ws, have.id).time == "16:30"  # type: ignore[union-attr]
    assert f"What Hiro asks: change the reminder with id {have.id}" in model.sent[0][1].content


def test_done_closes_a_reminder_by_code_and_twice_is_refused(ws: Path) -> None:
    user = get_default_user_id(ws)
    bill = store.add(ws, user, _fields("Pay the electricity bill", date=_future()), by_whom="hiro")
    closed = service.close_reminder(ws, user, bill.id, "done", by_whom="hiro")
    assert closed.outcome == "changed" and closed.message.startswith("Done:")
    assert store.get(ws, bill.id).status == "done"  # type: ignore[union-attr]
    assert service.close_reminder(ws, user, bill.id, "done", by_whom="hiro").outcome == "not_kept"


def test_find_matches_words_dates_and_a_person_each_as_one_short_line(ws: Path) -> None:
    user = get_default_user_id(ws)
    store.add(ws, user, _fields("Dentist", date=_future(2), time="15:00"), by_whom="hiro")
    store.add(ws, user, _fields("Ask Karim for the book", about_person="Karim"), by_whom="hiro")
    gone = store.add(ws, user, _fields("Old bill", date=_future(1)), by_whom="hiro")
    store.close(ws, gone.id, "done", by_whom="hiro")
    assert [r.title for r in store.find(ws, user, words="dentist")] == ["Dentist"]
    assert [r.title for r in store.find(ws, user, about_person="karim")] == ["Ask Karim for the book"]
    assert [r.title for r in store.find(ws, user, date_from=_future(1), date_to=_future(5))] == ["Dentist"]
    assert [r.title for r in store.find(ws, user, state="closed")] == ["Old bill"]
    line = service.find_reminders(ws, user, words="dentist").lines[0]
    assert line.startswith("#") and "Dentist" in line and "3:00 PM" in line and line.endswith("open")


# -- a person's own reminders only -----------------------------------------------------------------------------------


def _person(ws: Path, user_id: int, name: str) -> Acting:
    return Acting(person_id=f"p-{name}", name=name, user_id=user_id, owner=False, workspace_path=ws,
                  roles={"adult": ["reminders.see:own", "reminders.change:own"]})


def _chat_user(ws: Path, name: str) -> int:
    from hirocli.domain.data_store import chat_user_id

    return chat_user_id(ws, f"p-{name}", owner=False)


def test_hiro_keeps_a_reminder_for_the_turns_person_and_finds_only_theirs(ws: Path, model: _FakeModel) -> None:
    mark, lina = _chat_user(ws, "mark"), _chat_user(ws, "lina")
    store.add(ws, lina, _fields("Lina's dentist", date=_future()), by_whom="hiro")
    model.answers.append(AgentAnswer(outcome="added", reminder=_fields("Mark's exam", date=_future())))
    with acting_as(_person(ws, mark, "Mark")):
        kept = _run(to_langchain(ReminderKeepTool()).ainvoke({"action": "add", "note": "Remind me of my exam"}))
        found = _run(to_langchain(ReminderFindTool()).ainvoke({}))
    assert kept.outcome == "added" and [r.title for r in store.of_user(ws, mark)] == ["Mark's exam"]
    assert "The person: Mark" in model.sent[0][1].content
    assert "Lina's dentist" not in model.sent[0][1].content  # the agent reads only the person's own
    assert len(found.lines) == 1 and "Mark's exam" in found.lines[0]


def test_another_persons_reminder_answers_as_missing(ws: Path) -> None:
    mark, lina = _chat_user(ws, "mark"), _chat_user(ws, "lina")
    theirs = store.add(ws, lina, _fields("Lina's dentist", date=_future()), by_whom="hiro")
    with acting_as(_person(ws, mark, "Mark")):
        result = _run(to_langchain(ReminderKeepTool()).ainvoke({"action": "done", "reminder_id": theirs.id}))
    assert result.outcome == "not_kept" and "no reminder" in result.message
    assert store.get(ws, theirs.id).status == "open"  # type: ignore[union-attr]


def test_keep_says_in_words_what_an_action_lacks(ws: Path) -> None:
    keep = to_langchain(ReminderKeepTool())
    with acting_as(_person(ws, _chat_user(ws, "mark"), "Mark")):
        wrong = _run(keep.ainvoke({"action": "snooze", "reminder_id": 1}))
        no_note = _run(keep.ainvoke({"action": "add"}))
        no_id = _run(keep.ainvoke({"action": "cancel"}))
    assert wrong.outcome == "not_kept" and "add, change, done or cancel" in wrong.message
    assert no_note.outcome == "not_kept" and "needs a note" in no_note.message
    assert no_id.outcome == "not_kept" and "needs the reminder's id" in no_id.message


def test_a_person_without_the_right_is_never_offered_the_reminders_tool(ws: Path) -> None:
    from hirocli.tools.rights import may_use

    nobody = Acting(person_id="p-x", name="X", user_id=9, owner=False, workspace_path=ws, roles={"kid": []})
    assert not may_use(nobody, ReminderKeepTool()) and not may_use(nobody, ReminderFindTool())


# -- the page: list and edit ---------------------------------------------------------------------------------------


@pytest.fixture
def the_owner_on_the_page():
    """The admin's page runs as its signed-in person (Ground B phase 11): here the owner, whose chat user is the
    seeded one."""
    from hirocli.domain.callers import OWNER_AT_THIS_MACHINE, acting

    with acting(OWNER_AT_THIS_MACHINE):
        yield


def test_the_page_with_nobody_signed_in_reads_no_ones_reminders(ws: Path) -> None:
    """Ground B phase 11: a call with no turn and no caller read the owner's reminders; it is refused now."""
    from hirocli.domain.callers import NoCaller
    from hirocli.tools.reminders import ReminderListTool

    with pytest.raises(NoCaller):
        ReminderListTool().execute(workspace_path=ws)


def test_the_page_lists_the_persons_own_reminders_with_their_history_and_not_hiros_quiet_ones(ws: Path, the_owner_on_the_page: None) -> None:
    from hirocli.tools.reminders import ReminderListTool

    user = get_default_user_id(ws)
    kept = store.add(ws, user, _fields(date=_future()), by_whom="hiro")
    store.add(ws, user, _fields("How did the exam go", asked_by="hiro"), by_whom="hiro")
    listed = ReminderListTool().execute(workspace_path=ws).reminders
    assert [r["title"] for r in listed] == ["Dentist"]
    assert listed[0]["id"] == kept.id and listed[0]["history"][0]["text"] == "Kept by Hiro, from your conversation"


def test_the_page_can_ask_for_hiros_own_too_and_an_edit_leaves_it_hiros(ws: Path, the_owner_on_the_page: None) -> None:
    from hirocli.tools.reminders import ReminderEditTool, ReminderListTool

    user = get_default_user_id(ws)
    store.add(ws, user, _fields(date=_future()), by_whom="hiro")
    own = store.add(ws, user, _fields("How did the exam go", asked_by="hiro"), by_whom="hiro")
    listed = {r["title"]: r for r in ReminderListTool().execute(with_hiros=True, workspace_path=ws).reminders}
    assert {title: r["asked_by"] for title, r in listed.items()} == {"Dentist": "person", "How did the exam go": "hiro"}

    saved = ReminderEditTool().execute(own.id, listed["How did the exam go"], "dropped", workspace_path=ws).reminder
    assert saved is not None and (saved["asked_by"], saved["status"]) == ("hiro", "dropped")


def test_a_setting_changed_on_the_page_marks_the_words_behind_and_new_words_clear_it(ws: Path, the_owner_on_the_page: None) -> None:
    from hirocli.tools.reminders import ReminderEditTool

    user = get_default_user_id(ws)
    kept = store.add(ws, user, _fields(date=_future(), time="15:00"), by_whom="hiro")
    edit = ReminderEditTool()
    moved = edit.execute(kept.id, {**kept.model_dump(), "time": "16:00"}, "open", workspace_path=ws)
    assert moved.outcome == "changed" and moved.reminder is not None and moved.reminder["words_behind"] is True
    rewritten = edit.execute(kept.id, {**moved.reminder, "prompt": "Dentist at 4 PM."}, "open", workspace_path=ws)
    assert rewritten.reminder is not None and rewritten.reminder["words_behind"] is False
    done = edit.execute(kept.id, rewritten.reminder, "done", workspace_path=ws)
    assert done.reminder is not None and done.reminder["status"] == "done" and done.reminder["closed_at"]
    assert [h["text"] for h in done.reminder["history"]][-1] == "Marked done on this page"
    again = edit.execute(kept.id, done.reminder, "open", workspace_path=ws)
    assert again.reminder is not None and again.reminder["closed_at"] == ""
    assert again.reminder["history"][-1]["text"] == "Opened again on this page"


def test_an_edit_the_page_cant_save_says_why_in_words(ws: Path, the_owner_on_the_page: None) -> None:
    from hirocli.tools.reminders import ReminderEditTool

    user = get_default_user_id(ws)
    kept = store.add(ws, user, _fields(date=_future()), by_whom="hiro")
    bad = ReminderEditTool().execute(kept.id, {**kept.model_dump(), "time": "25:00"}, "open", workspace_path=ws)
    assert bad.outcome == "not_kept" and bad.message.startswith("Not saved: time")
    theirs = _chat_user(ws, "lina")
    other = store.add(ws, theirs, _fields("Lina's", date=_future()), by_whom="hiro")
    refused = ReminderEditTool().execute(other.id, other.model_dump(), "done", workspace_path=ws)
    assert refused.outcome == "not_kept" and store.get(ws, other.id).status == "open"  # type: ignore[union-attr]
