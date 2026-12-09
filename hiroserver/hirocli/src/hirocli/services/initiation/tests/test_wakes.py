"""Hiro starts a conversation by himself (Hiro Row 1 - Mind B, phase 6): the time trigger, its wakes and the
initiation turn.

- One repeating wake per person is planned on the job table, at the set frequency; none while the feature is off.
- A wake asks the gate first: when Hiro may start nothing for the person now, it ends there with the gate's words and
  no AI call.
- The initiation turn answers speak or stay quiet. Quiet sends nothing and keeps its reason. Speak sends one message
  to the hub as "Hiro wants to talk", with its stamp (the skill or none, the intent, why now) and the moment it loses
  its value; the gate judges it as every event.
- A skill is taken up by naming it: the turn is asked once more, with the skill's text, and writes the message.
- Switched off, a wake does nothing: no AI call, nothing sent, nothing kept.
- A failed AI call sends nothing and never fails the job: the next wake comes at its time.
- Every wake is kept for the Events page; one that reached the turn is the story ``core.initiation``.

The turn's model is a stand-in that answers what each test scripts, and delivery is a stand-in: nothing beyond this
computer is reached.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_now

from hirocli.domain import mind_events, mind_records, skill_records, wake_ups
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.message_store import _sync_save
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime.delivery import STAMP, TEXT, USER
from hirocli.runtime.event_hub import DELIVERY, HIRO_WANTS_TO_TALK, SENT, Event, EventHub
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.runtime.scheduler import JobRun
from hirocli.services.initiation import turn, wakes
from hirocli.services.initiation.turn import Decision, last_starts
from hirocli.services.initiation.wakes import PART, Initiation, purpose_of, worth
from hirocli.services.skills.registry import Skill

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)
HOUR = timedelta(hours=1)
ABOUT_YOU = Skill(id="about_you", name="About you", when="you want to know the person better",
                  text="Ask the one thing a friend would be curious about next.")


class _FakeModel:
    """The turn's model: answers each call with the next scripted answer (or raises it), and keeps what it was sent."""

    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.sent: list[str] = []

    async def ainvoke(self, messages: list[Any]) -> Any:
        self.sent.append(messages[-1].content)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return {"raw": None, "parsed": answer, "parsing_error": None}


class _Route:
    """Delivery's stand-in: keeps each event and answers sent."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> str:
        self.events.append(event)
        return SENT


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> _FakeModel:
    fake = _FakeModel()
    monkeypatch.setattr(turn, "_model", lambda _path: (fake, "fake:model", ""))
    return fake


def _part(ws: Path, limits: LimitsPreferences = OPEN) -> tuple[Initiation, _Route]:
    gate = PermissionGate(ws, lambda: limits)
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    return Initiation(ws, hub, gate, lambda: prefs), route


def _wake(ws: Path, part: Initiation) -> None:
    """The owner's wake, planned and run now."""
    user = get_default_user_id(ws)
    wakes.plan(ws, on=True, every=HOUR)
    job = wake_ups.get(ws, PART, purpose_of(user))
    assert job is not None
    asyncio.run(part.run_job(JobRun(ws, job)))


def _kept(ws: Path) -> list[dict[str, Any]]:
    return mind_events.wakes_of_day(ws, mind_events.house_today())


def _quiet_now() -> LimitsPreferences:
    now = utc_now()
    return OPEN.model_copy(update={"quiet_from": (now - HOUR).astimezone().strftime("%H:%M"),
                                   "quiet_to": (now + HOUR).astimezone().strftime("%H:%M")})


def _speak(**kw: Any) -> Decision:
    return Decision(speak=True, message=kw.pop("message", "How did the interview go?"),
                    intent=kw.pop("intent", "Ask about the interview"),
                    why_now=kw.pop("why_now", "It was this morning"), **kw)


# -- the wakes on the job table ----------------------------------------------------------------------------------------


def test_one_repeating_wake_is_planned_for_the_owner_and_none_while_switched_off(ws: Path) -> None:
    user = get_default_user_id(ws)
    assert wakes.plan(ws, on=True, every=HOUR) == 1
    job = wake_ups.get(ws, PART, purpose_of(user))
    assert job is not None and job.every_s == 3600 and job.what == "Wake for the owner"
    assert wakes.plan(ws, on=True, every=HOUR) == 1
    assert wake_ups.get(ws, PART, purpose_of(user)).at == job.at  # type: ignore[union-attr]  # it keeps its time
    wakes.plan(ws, on=True, every=2 * HOUR)
    assert wake_ups.get(ws, PART, purpose_of(user)).every_s == 7200  # type: ignore[union-attr]
    assert wakes.plan(ws, on=False, every=HOUR) == 0
    assert wake_ups.of_part(ws, PART) == []


def test_a_message_stays_worth_sending_between_an_hour_and_three_days() -> None:
    assert worth(0) == timedelta(hours=12)
    assert worth(0.1) == HOUR
    assert worth(6) == timedelta(hours=6)
    assert worth(500) == timedelta(days=3)


# -- one wake ----------------------------------------------------------------------------------------------------------


def test_a_wake_the_gate_refuses_ends_with_no_ai_call(ws: Path, model: _FakeModel,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    part, route = _part(ws, _quiet_now())
    _wake(ws, part)
    assert model.sent == [] and route.events == []
    [kept] = _kept(ws)
    assert kept["ended"] == "held" and kept["words"].startswith("held by the gate, ")
    assert kept["gate"]["verdict"] == "wait" and kept["shown"] is None and kept["decision"] is None
    assert any(c["rule"] == "quiet_hours" and c["answer"] == "wait" for c in kept["gate"]["checks"])
    # A quiet tick: no story is named for it
    assert not any((getattr(r, ATTRIBUTES, {}) or {}).get("story.name") for r in caplog.records)


def test_hiro_stays_quiet_with_his_reason_and_nothing_is_sent(ws: Path, model: _FakeModel) -> None:
    model.answers.append(Decision(speak=False, reason="We talked an hour ago"))
    part, route = _part(ws)
    _wake(ws, part)
    assert len(model.sent) == 1 and route.events == []
    [kept] = _kept(ws)
    assert kept["ended"] == "quiet" and kept["words"] == "stayed quiet"
    assert kept["decision"] == {"speak": False, "skill": "", "intent": "", "why_now": "",
                                "reason": "We talked an hour ago"}
    assert kept["shown"]["about"] == [] and kept["message"] is None


def test_speak_with_no_message_is_quiet(ws: Path, model: _FakeModel) -> None:
    model.answers.append(Decision(speak=True, message="  "))
    part, route = _part(ws)
    _wake(ws, part)
    assert route.events == [] and _kept(ws)[0]["ended"] == "quiet"
    assert _kept(ws)[0]["decision"]["reason"] == "it wrote no message"


def test_one_stamped_message_goes_to_the_hub_as_hiro_wants_to_talk(ws: Path, model: _FakeModel) -> None:
    model.answers.append(_speak(worth_hours=6))
    part, route = _part(ws)
    before = utc_now()
    _wake(ws, part)
    [event] = route.events
    assert event.kind == HIRO_WANTS_TO_TALK.name and event.explicit is False
    assert event.carries[TEXT] == "How did the interview go?"
    assert event.carries[USER] == get_default_user_id(ws)
    assert event.carries[STAMP] == {"skill": "", "skill_name": "", "intent": "Ask about the interview",
                                    "why": "It was this morning"}
    assert timedelta(hours=5) < event.loses_value_at - before < timedelta(hours=7)
    [kept] = _kept(ws)
    assert kept["words"] == "started a conversation: sent"
    assert kept["message"]["text"] == "How did the interview go?"
    assert kept["decision"]["speak"] is True and kept["decision"]["intent"] == "Ask about the interview"
    # The event's own record holds the time trigger's and the turn's steps, before the gate's and delivery's
    [recorded] = mind_events.events_of_day(ws, mind_events.house_today())
    assert recorded["id"] == event.sending_id and recorded["kind_label"] == "Hiro wants to talk"
    assert [s["part"] for s in recorded["steps"]][:2] == [mind_records.TRIGGER, mind_records.INITIATION]


def test_a_wake_run_again_sends_its_message_under_the_same_id(ws: Path, model: _FakeModel) -> None:
    model.answers += [_speak(), _speak()]
    part, route = _part(ws)
    user = get_default_user_id(ws)
    wakes.plan(ws, on=True, every=HOUR)
    job = wake_ups.get(ws, PART, purpose_of(user))
    assert job is not None
    asyncio.run(part.run_job(JobRun(ws, job)))
    asyncio.run(part.run_job(JobRun(ws, job)))  # a stop cut it off: the same job, run again
    assert len({e.sending_id for e in route.events}) == 1


def test_a_skill_is_taken_up_by_naming_it_and_the_turn_writes_with_its_text(
        ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    read = turn.read

    def with_a_skill(*args: Any, **kw: Any) -> turn.Shown:
        shown = read(*args, **kw)
        return turn.Shown(**{**shown.__dict__, "skills": [ABOUT_YOU], "skill_lines": ["- About you: when curious"]})

    monkeypatch.setattr(turn, "read", with_a_skill)
    model.answers += [Decision(speak=True, skill="about you"),
                      _speak(message="What do you do on a free Saturday?", intent="Ask about his weekends")]
    part, route = _part(ws)
    _wake(ws, part)
    assert len(model.sent) == 2
    assert ABOUT_YOU.text not in model.sent[0] and ABOUT_YOU.text in model.sent[1]
    [event] = route.events
    assert event.carries[STAMP]["skill"] == "about_you" and event.carries[STAMP]["skill_name"] == "About you"
    [kept] = _kept(ws)
    assert kept["words"] == "started a conversation (About you): sent" and kept["decision"]["skill"] == "About you"
    # The skill keeps that it started this with the person
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    [entry] = skill_records.entries(ws, user, channel.character_id, "about_you")
    assert entry.what == "Ask about his weekends"


def test_a_skill_that_isnt_one_sends_the_message_with_no_skill(ws: Path, model: _FakeModel) -> None:
    model.answers.append(_speak(skill="Horoscope"))
    part, route = _part(ws)
    _wake(ws, part)
    assert len(model.sent) == 1 and route.events[0].carries[STAMP]["skill"] == ""


def test_switched_off_a_wake_does_nothing(ws: Path, model: _FakeModel, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.switched_off", lambda _path, feature: feature == "initiation")
    model.answers.append(_speak())
    part, route = _part(ws)
    _wake(ws, part)
    assert model.sent == [] and route.events == [] and _kept(ws) == []
    asyncio.run(part.prepare())
    assert wake_ups.of_part(ws, PART) == []  # and none is planned


def test_a_failed_ai_call_sends_nothing_and_the_wake_is_kept_failed(ws: Path, model: _FakeModel,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    model.answers.append(RuntimeError("the provider is down"))
    part, route = _part(ws)
    _wake(ws, part)  # never raises: the next wake comes at its time
    assert route.events == []
    [kept] = _kept(ws)
    assert kept["ended"] == "failed" and kept["words"].startswith("failed: ")
    warned = [r for r in caplog.records if r.levelno == logging.WARNING and "Initiation" in r.getMessage()]
    assert len(warned) == 1 and (getattr(warned[0], ATTRIBUTES, {}) or {}).get("error_type") == "RuntimeError"


def test_with_no_model_for_the_job_the_wake_is_not_run(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def none(_path: Path) -> Any:
        raise turn.InitiationError("The initiation turn is off: it has no AI profile whose provider is set up.",
                                   waits=True)

    monkeypatch.setattr(turn, "_model", none)
    part, route = _part(ws)
    _wake(ws, part)
    [kept] = _kept(ws)
    assert route.events == [] and kept["ended"] == "not_run" and "no AI profile" in kept["words"]


def test_a_wake_that_reaches_the_turn_is_the_initiation_story_titled_with_what_hiro_did(
        ws: Path, model: _FakeModel, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    model.answers.append(Decision(speak=False, reason="Nothing new"))
    part, _route = _part(ws)
    _wake(ws, part)
    fields = [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]
    named = [f for f in fields if f.get("story.name") == "core.initiation"]
    assert named and named[0]["story.kind"] == "round"
    assert "the owner: stayed quiet" in {f.get("story.title") for f in named}
    assert len(_kept(ws)[0]["story_id"]) == 32


# -- what the turn is shown ----------------------------------------------------------------------------------------------


def _started(ws: Path, ext: str, words: str, *, minutes_ago: float, stamp: dict[str, Any] | None = None) -> None:
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    _sync_save(ws, external_id=ext, channel_id=int(channel.id), user_id=None, sender_type="agent", sender_id="x",
               content_type="text", body=words,
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": stamp or {}}},
               created_at=(utc_now() - timedelta(minutes=minutes_ago)).isoformat())


def _answer(ws: Path, ext: str, words: str, *, minutes_ago: float) -> None:
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    _sync_save(ws, external_id=ext, channel_id=int(channel.id), user_id=None, sender_type="user", sender_id="x",
               content_type="text", body=words, metadata=None,
               created_at=(utc_now() - timedelta(minutes=minutes_ago)).isoformat())


def test_the_turn_is_shown_its_last_starts_and_whether_each_was_answered(ws: Path, model: _FakeModel) -> None:
    _started(ws, "s1", "How was the dinner?", minutes_ago=300, stamp={"intent": "Ask about the dinner"})
    _answer(ws, "u1", "Lovely, thanks", minutes_ago=290)
    _started(ws, "s2", "Good luck tomorrow", minutes_ago=60)
    model.answers.append(Decision(speak=False, reason="The last one has no answer yet"))
    part, _route = _part(ws)
    _wake(ws, part)
    assert '"How was the dinner?" · answered' in model.sent[0]
    assert '"Good luck tomorrow" · no answer' in model.sent[0]
    shown = _kept(ws)[0]["shown"]
    assert [(s["words"], s["answered"]) for s in shown["starts"]] == [("How was the dinner?", True),
                                                                     ("Good luck tomorrow", False)]
    assert [r["words"] for r in shown["recent"]] == ["How was the dinner?", "Lovely, thanks", "Good luck tomorrow"]


def test_the_last_starts_are_the_newest_few() -> None:
    rows = [{"sender_type": "agent", "body": f"start {n}", "created_at": f"2026-01-0{n}T10:00:00Z",
             "metadata": {SAID_KEY: {"kind": STARTED.name}}} for n in range(1, 8)]
    assert [s.words for s in last_starts(rows, most=3)] == ["start 5", "start 6", "start 7"]


# -- the Events page's wake, with what became of its message ------------------------------------------------------------


def test_a_sent_message_shows_when_it_left_and_the_persons_answer(ws: Path, model: _FakeModel) -> None:
    model.answers.append(_speak())
    part, route = _part(ws)
    _wake(ws, part)
    assert _kept(ws)[0]["ended"] == "not_sent"  # delivery's stand-in kept nothing in the chat
    sending_id = route.events[0].sending_id
    _started(ws, sending_id, "How did the interview go?", minutes_ago=0)
    assert _kept(ws)[0]["ended"] == "sent" and _kept(ws)[0]["answer"] is None
    _answer(ws, "u9", "Really well!", minutes_ago=-1)
    kept = _kept(ws)[0]
    assert kept["answer"]["text"] == "Really well!" and kept["message"]["sent_at"]
    assert kept["message"]["event_id"] == sending_id and kept["message"]["held"] is None


def test_a_message_the_gate_holds_at_sending_shows_the_rule_that_holds_it(ws: Path, model: _FakeModel) -> None:
    model.answers.append(_speak())
    limits = [OPEN]
    gate = PermissionGate(ws, lambda: limits[0])
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    part = Initiation(ws, hub, gate, lambda: prefs)
    decide = turn.decide

    async def then_quiet_hours(*args: Any, **kw: Any) -> Decision:
        decision = await decide(*args, **kw)
        limits[0] = _quiet_now()  # quiet hours began while the turn thought
        return decision

    turn.decide, restore = then_quiet_hours, decide  # type: ignore[assignment]
    try:
        _wake(ws, part)
    finally:
        turn.decide = restore  # type: ignore[assignment]
    assert route.events == []
    kept = _kept(ws)[0]
    assert kept["ended"] == "message_held" and kept["words"] == "started a conversation: held at the gate"
    assert kept["message"]["held"]["rule"] == "Quiet hours" and kept["message"]["held"]["until"]


# -- the owner's note --------------------------------------------------------------------------------------------------


def test_the_owners_note_is_kept_with_its_wake(ws: Path, model: _FakeModel) -> None:
    model.answers.append(Decision(speak=False, reason="Nothing new"))
    part, _route = _part(ws)
    _wake(ws, part)
    record_id = _kept(ws)[0]["record_id"]
    assert _kept(ws)[0]["note"] == {"verdict": "", "words": ""}
    mind_records.set_note(ws, "wake", record_id, "wrong", "  He should have  asked about the exam ")
    assert _kept(ws)[0]["note"] == {"verdict": "wrong", "words": "He should have asked about the exam"}
    with pytest.raises(mind_records.NoteError, match="right or wrong"):
        mind_records.set_note(ws, "wake", record_id, "maybe", "")
    with pytest.raises(mind_records.NoteError, match="no longer kept"):
        mind_records.set_note(ws, "wake", record_id + 99, "right", "")
    with pytest.raises(mind_records.NoteError, match="wake, run"):
        mind_records.set_note(ws, "look", record_id, "right", "")
