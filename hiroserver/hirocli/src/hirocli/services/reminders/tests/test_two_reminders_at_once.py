"""Two reminders asked for in one message are judged at the same time, and the same one is never kept twice.

The reminder agent's model is a stand-in (a paid provider) that answers a note only once every note it waits for has
reached it: with the notes run in turn, these tests would never end (each has a time limit).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain import reminders as store
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.reminders import Reminder, ReminderFields
from hirocli.services.reminders import agent, service
from hirocli.services.reminders.agent import AgentAnswer

DAY = (datetime.now().astimezone().date() + timedelta(days=3)).isoformat()


class _MeetingModel:
    """Answers each note from its script, the first ``together`` calls only once all of them have arrived."""

    def __init__(self, together: int, answers: dict[str, list[Any]]) -> None:
        self.together, self.answers = together, answers
        self.sent: list[str] = []
        self.all_here = asyncio.Event()

    async def ainvoke(self, messages: list[Any]) -> Any:
        text = messages[1].content
        self.sent.append(text)
        if len(self.sent) >= self.together:
            self.all_here.set()
        await self.all_here.wait()
        note = next(n for n in self.answers if f"The note:\n{n}\n" in text)
        answer = self.answers[note].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return {"raw": None, "parsed": answer, "parsing_error": None}


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _fields(title: str, time: str = "", **kw: Any) -> ReminderFields:
    return ReminderFields(title=title, prompt=f"{title}.", date=kw.pop("date", DAY), time=time, **kw)


def _new(title: str, time: str) -> AgentAnswer:
    return AgentAnswer(outcome="added", reminder=_fields(title, time))


def _add_both(ws: Path, monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[Any]]
              ) -> tuple[list[service.NoteResult], _MeetingModel]:
    user = get_default_user_id(ws)

    async def both() -> tuple[list[service.NoteResult], _MeetingModel]:
        model = _MeetingModel(len(answers), answers)
        monkeypatch.setattr(agent, "_structured_model", lambda _path, _schema: (model, "fake:model", ""))
        async with asyncio.timeout(20):
            return list(await asyncio.gather(*(
                service.add_note(ws, user, person="Misho", note=n, by_whom="hiro") for n in answers))), model

    return asyncio.run(both())


def _kept(ws: Path) -> list[tuple[str, str]]:
    return sorted((r.title, r.time) for r in store.of_user(ws, get_default_user_id(ws), ["open"]))


def test_two_at_different_times_are_both_kept_with_one_call_each(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    results, model = _add_both(ws, monkeypatch, {
        "The vitamin at 10 AM": [_new("Vitamin", "10:00")], "The vitamin at 9 PM": [_new("Vitamin", "21:00")]})
    assert [r.outcome for r in results] == ["added", "added"] and len(model.sent) == 2
    assert _kept(ws) == [("Vitamin", "10:00"), ("Vitamin", "21:00")]


def test_the_same_reminder_asked_for_twice_is_kept_once(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    there = AgentAnswer(outcome="already_there", reminder_id=1)
    results, model = _add_both(ws, monkeypatch, {
        "Pay the CIB card": [_new("Pay the CIB card", "14:00"), there],
        "The CIB card payment": [_new("CIB card payment", "14:00"), there]})
    assert sorted(r.outcome for r in results) == ["added", "already_there"]
    assert len(model.sent) == 3 and "CIB card" in model.sent[2].split("Their open reminders")[1]  # shown the first
    assert len(_kept(ws)) == 1


def test_two_things_at_the_same_moment_are_both_kept(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    results, model = _add_both(ws, monkeypatch, {
        "Pay the card": [_new("Pay the card", "14:00")] * 2, "Call Karim": [_new("Call Karim", "14:00")] * 2})
    assert [r.outcome for r in results] == ["added", "added"] and len(model.sent) == 3
    assert _kept(ws) == [("Call Karim", "14:00"), ("Pay the card", "14:00")]


def test_two_notes_that_change_the_same_reminder_dont_lose_the_first_change(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    have = store.add(ws, get_default_user_id(ws), _fields("Dentist", "15:00"), by_whom="hiro")

    def changed(**kw: Any) -> AgentAnswer:
        return AgentAnswer(outcome="changed", reminder_id=have.id, reminder=_fields("Dentist", **kw))

    both = changed(time="16:00", place="the clinic")
    results, model = _add_both(ws, monkeypatch, {
        "The dentist is at 4": [changed(time="16:00"), both],
        "The dentist is at the clinic": [changed(time="15:00", place="the clinic"), both]})
    assert [r.outcome for r in results] == ["changed", "changed"] and len(model.sent) == 3
    now = store.get(ws, have.id)
    assert now is not None and (now.time, now.place) == ("16:00", "the clinic")


def test_when_the_second_look_fails_the_first_stays_and_the_second_says_nothing_was_kept(
    ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    gone = RuntimeError("the provider is away")
    results, _model = _add_both(ws, monkeypatch, {
        "Pay the card": [_new("Pay the card", "14:00"), gone], "The card": [_new("The card", "14:00"), gone]})
    assert sorted(r.outcome for r in results) == ["added", "not_kept"] and len(_kept(ws)) == 1
    assert next(r for r in results if r.outcome == "not_kept").message == (
        "The reminder agent couldn't be reached, so nothing was kept.")
    assert [r.levelno for r in caplog.records if "AI call failed" in r.getMessage()] == [logging.WARNING]
    assert len(service._saving) == 0  # nobody left waiting


def test_what_an_answer_may_be_about() -> None:
    def saved(id_: int, **kw: Any) -> Reminder:
        return Reminder(id=id_, user_id=1, **_fields("Saved", **kw).model_dump())

    meanwhile = [saved(1, time="14:00"), saved(2, time="21:00"), saved(3), saved(4, date="")]
    assert [r.id for r in service._met(_new("New", "14:00"), meanwhile)] == [1, 3]  # a day with no time meets any
    assert [r.id for r in service._met(AgentAnswer(outcome="already_there", reminder_id=2), meanwhile)] == [2]
    assert service._met(AgentAnswer(outcome="not_sure"), meanwhile) == []
