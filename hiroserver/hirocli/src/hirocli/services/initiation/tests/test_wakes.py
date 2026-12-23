"""Hiro starts a conversation by himself (Hiro Row 1 - Mind B, phase 6): the time trigger and its wakes.

- One repeating wake per person is planned on the job table, at the set frequency; none while the feature is off.
- A wake asks the gate first: when Hiro may start nothing for the person now, it ends there with the gate's words and
  no AI call.
- The initiation turn answers speak or stay quiet. Quiet sends nothing and keeps its reason. Speak sends one message
  to the hub as "Hiro wants to talk", with its stamp (the skill or none, the intent, why now) and the moment it loses
  its value; the gate judges it as every event.
- A message the turn wrote with a skill carries the skill in its stamp, and the skill keeps that it started it.
- Switched off, a wake does nothing: no AI call, nothing sent, nothing kept.
- Phase 8: a wake is planned and run only for a person the owner switched on. A person switched off has no wake; one
  still in the table does nothing, and a message the gate still held for them is dropped. The feature's one switch is
  over every person's.
- A turn that gave no decision sends nothing and never fails the job: the next wake comes at its time.
- Every wake is kept for the Events page; one that reached the turn is the story ``core.initiation``.

The initiation turn is a stand-in that answers what each test scripts (the turn itself, a graph of Hiro's, is tested
in ``runtime/tests/test_initiation_turn.py``), and delivery is a stand-in: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import mind_events, mind_records, skill_records, skill_uses, wake_ups
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.message_store import _sync_save
from hirocli.domain.preferences import load_preferences
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime.delivery import STAMP, TEXT, USER
from hirocli.runtime.delivery import EXPRESSION
from hirocli.runtime.event_hub import DELIVERY, HIRO_WANTS_TO_TALK, SENT, Event, EventHub
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.runtime.scheduler import JobRun
from hirocli.services.initiation import wakes
from hirocli.services.initiation.turn import Answer, Ask, Decision, InitiationError
from hirocli.services.initiation.wakes import PART, Initiation, purpose_of, worth
from hirocli.services.skills.registry import Skill

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)
HOUR = timedelta(hours=1)
ABOUT_YOU = Skill(id="about_you", name="About you", when="you want to know the person better",
                  text="Ask the one thing a friend would be curious about next.")
NOTHING_SHOWN: dict[str, Any] = {"last_talked": "", "about": [], "mind": [], "skills": [], "starts": [], "recent": []}


class _FakeTurn:
    """The initiation turn's stand-in: answers each wake with the next scripted decision or answer (or raises it), and
    keeps what it was asked."""

    def __init__(self) -> None:
        self.answers: list[Any] = []
        self.asks: list[Ask] = []

    async def __call__(self, ask: Ask) -> Answer:
        self.asks.append(ask)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, Answer):
            return answer
        return Answer(decision=answer, character="Hiro", shown=dict(NOTHING_SHOWN))


class _Route:
    """Delivery's stand-in: keeps each event and answers sent; with ``saves_in``, a workspace, it saves the message in
    the person's chat as delivery does."""

    def __init__(self) -> None:
        self.saves_in: Path | None = None
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> str:
        self.events.append(event)
        if self.saves_in is not None:
            _saved(self.saves_in, event)
        return SENT


def _saved(ws: Path, event: Event) -> None:
    channel, _ = wakes._conversation(ws, get_default_user_id(ws))
    _sync_save(ws, external_id=event.sending_id, channel_id=int(channel.id), user_id=None, sender_type="agent",
               sender_id="hiro", content_type="text", body=event.carries[TEXT],
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": event.carries[STAMP]}},
               created_at=utc_iso(utc_now()))


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


@pytest.fixture
def model() -> _FakeTurn:
    return _FakeTurn()


def _part(ws: Path, turn: Any, limits: LimitsPreferences = OPEN) -> tuple[Initiation, _Route]:
    gate = PermissionGate(ws, lambda: limits)
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    return Initiation(ws, hub, gate, lambda: prefs, turn), route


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


def test_a_wake_the_gate_refuses_ends_with_no_ai_call(ws: Path, model: _FakeTurn,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    part, route = _part(ws, model, _quiet_now())
    _wake(ws, part)
    assert model.asks == [] and route.events == []
    [kept] = _kept(ws)
    assert kept["ended"] == "held" and kept["words"].startswith("held by the gate, ")
    assert kept["gate"]["verdict"] == "wait" and kept["shown"] is None and kept["decision"] is None
    assert any(c["rule"] == "quiet_hours" and c["answer"] == "wait" for c in kept["gate"]["checks"])
    # A quiet tick: no story is named for it
    assert not any((getattr(r, ATTRIBUTES, {}) or {}).get("story.name") for r in caplog.records)


def test_hiro_stays_quiet_with_his_reason_and_nothing_is_sent(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(Decision(speak=False, silence_reason="We talked an hour ago"))
    part, route = _part(ws, model)
    _wake(ws, part)
    assert route.events == []
    # The turn is asked for the owner, in their conversation with Hiro, under the wake's own id
    [ask] = model.asks
    user = get_default_user_id(ws)
    assert (ask.user_id, ask.owner, ask.person) == (user, True, "the owner")
    assert ask.channel_id == int(wakes._conversation(ws, user)[0].id) and ask.wake_id.startswith(f"{user}-")
    [kept] = _kept(ws)
    assert kept["ended"] == "quiet" and kept["words"] == "stayed quiet"
    assert kept["decision"] == {"speak": False, "skill": "", "intent": "", "why_now": "",
                                "silence_reason": "We talked an hour ago"}
    assert kept["shown"]["about"] == [] and kept["message"] is None


def test_speak_with_no_message_is_quiet(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(Decision(speak=True, message="  "))
    part, route = _part(ws, model)
    _wake(ws, part)
    assert route.events == [] and _kept(ws)[0]["ended"] == "quiet"
    assert _kept(ws)[0]["decision"]["silence_reason"] == "it wrote no message"


def test_one_stamped_message_goes_to_the_hub_as_hiro_wants_to_talk(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(_speak(worth_hours=6))
    part, route = _part(ws, model)
    before = utc_now()
    _wake(ws, part)
    [event] = route.events
    assert event.kind == HIRO_WANTS_TO_TALK.name and event.explicit is False
    assert event.carries[TEXT] == "How did the interview go?"
    assert event.carries[USER] == get_default_user_id(ws)
    assert event.carries[STAMP] == {"skill": "", "skill_name": "", "intent": "Ask about the interview", "asks": "",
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


def test_a_wake_run_again_sends_its_message_under_the_same_id(ws: Path, model: _FakeTurn) -> None:
    model.answers += [_speak(), _speak()]
    part, route = _part(ws, model)
    user = get_default_user_id(ws)
    wakes.plan(ws, on=True, every=HOUR)
    job = wake_ups.get(ws, PART, purpose_of(user))
    assert job is not None
    asyncio.run(part.run_job(JobRun(ws, job)))
    asyncio.run(part.run_job(JobRun(ws, job)))  # a stop cut it off: the same job, run again
    assert len({e.sending_id for e in route.events}) == 1


def test_a_message_written_with_a_skill_opens_its_use_and_keeps_its_question(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(Answer(decision=_speak(message="What do you do on a free Saturday?",
                                                intent="get to know him", asks="his  weekends"),
                                skill=ABOUT_YOU, character="Hiro", shown=dict(NOTHING_SHOWN)))
    part, route = _part(ws, model)
    route.saves_in = ws
    _wake(ws, part)
    [event] = route.events
    assert event.carries[STAMP]["skill"] == "about_you" and event.carries[STAMP]["skill_name"] == "About you"
    [kept] = _kept(ws)
    assert kept["words"] == "started a conversation (About you): sent" and kept["decision"]["skill"] == "About you"
    # From the message on the skill is in use, and what it asked waits for an answer
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    [use] = skill_uses.open_in(ws, int(channel.id))
    assert (use.skill, use.by_hiro, use.read_at) == ("about_you", True, event.sending_id)
    [entry] = skill_records.entries(ws, user, channel.character_id, "about_you")
    assert (entry.what, entry.open) == ("his weekends", True)


def test_a_question_asked_with_no_skill_is_about_yous_and_opens_no_use(ws: Path, model: _FakeTurn) -> None:
    model.answers += [_speak(asks="how the interview went")]
    part, route = _part(ws, model)
    route.saves_in = ws
    _wake(ws, part)
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    assert [(e.skill, e.what) for e in skill_records.entries(ws, user, channel.character_id)] == [
        ("about_you", "how the interview went")]
    assert skill_uses.open_in(ws, int(channel.id)) == []


def test_a_first_message_whose_record_a_stop_cut_off_has_it_kept_at_the_next_start(
        ws: Path, model: _FakeTurn, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    model.answers.append(Answer(decision=_speak(asks="his weekends"), skill=ABOUT_YOU, character="Hiro",
                                shown=dict(NOTHING_SHOWN)))
    part, route = _part(ws, model)
    keep = wakes.uses.keep_start

    def cut(*_args: Any) -> None:
        raise OSError("the core stopped")

    monkeypatch.setattr(wakes.uses, "keep_start", cut)
    route.saves_in = ws
    _wake(ws, part)
    monkeypatch.setattr(wakes.uses, "keep_start", keep)
    assert any(r.levelno == logging.ERROR and "first message did for a skill" in r.getMessage() for r in caplog.records)
    user = get_default_user_id(ws)
    channel, _ = wakes._conversation(ws, user)
    assert _kept(ws)[0]["words"].endswith(": sent") and skill_uses.open_in(ws, int(channel.id)) == []

    for _start in range(2):  # a later start finds it kept and changes nothing
        asyncio.run(part.catch_up())
        assert [u.read_at for u in skill_uses.of_person(ws, user, channel.character_id)] == [route.events[0].sending_id]
        assert [e.what for e in skill_records.entries(ws, user, channel.character_id)] == ["his weekends"]


def test_switched_off_a_wake_does_nothing(ws: Path, model: _FakeTurn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.switched_off", lambda _path, feature: feature == "initiation")
    model.answers.append(_speak())
    part, route = _part(ws, model)
    _wake(ws, part)
    assert model.asks == [] and route.events == [] and _kept(ws) == []
    asyncio.run(part.prepare())
    assert wake_ups.of_part(ws, PART) == []  # and none is planned


def test_a_turn_that_failed_sends_nothing_and_the_wake_is_kept_failed(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(InitiationError("The initiation turn's AI couldn't be reached, so nothing was sent."))
    part, route = _part(ws, model)
    _wake(ws, part)  # never raises: the next wake comes at its time
    assert route.events == []
    [kept] = _kept(ws)
    assert kept["ended"] == "failed" and kept["words"].startswith("failed: ") and kept["character"] == "Hiro"
    assert kept["shown"] is None  # it failed before it was shown anything


def test_a_turn_that_failed_after_its_context_keeps_what_it_was_shown(ws: Path, model: _FakeTurn) -> None:
    shown = {**NOTHING_SHOWN, "mind": ["Interview on Thursday"]}
    model.answers.append(InitiationError("The initiation turn's AI couldn't be reached, so nothing was sent.",
                                         shown=shown))
    part, _ = _part(ws, model)
    _wake(ws, part)
    [kept] = _kept(ws)
    assert kept["ended"] == "failed" and kept["shown"]["mind"] == ["Interview on Thursday"]


def test_a_turn_that_waits_leaves_the_wake_not_run(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(InitiationError("The initiation turn is off: it has no AI profile whose provider is set up.",
                                         waits=True))
    part, route = _part(ws, model)
    _wake(ws, part)
    [kept] = _kept(ws)
    assert route.events == [] and kept["ended"] == "not_run" and "no AI profile" in kept["words"]


def test_a_wake_that_reaches_the_turn_is_the_initiation_story_titled_with_what_hiro_did(
        ws: Path, model: _FakeTurn, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    model.answers.append(Decision(speak=False, silence_reason="Nothing new"))
    part, _route = _part(ws, model)
    _wake(ws, part)
    fields = [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]
    named = [f for f in fields if f.get("story.name") == "core.initiation"]
    assert named and named[0]["story.kind"] == "round"
    assert "the owner: stayed quiet" in {f.get("story.title") for f in named}
    assert len(_kept(ws)[0]["story_id"]) == 32


# -- what the turn was shown, on the wake's record -----------------------------------------------------------------------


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


def test_the_wake_keeps_what_the_turn_was_shown(ws: Path, model: _FakeTurn) -> None:
    shown = {**NOTHING_SHOWN, "about": [{"group": "Work", "facts": ["He is a teacher"]}], "mind": ["An interview"],
             "starts": [{"at": "2026-12-08T09:00:00+00:00", "words": "How was the dinner?", "answered": True}],
             "recent": [{"who": "the owner", "at": "2026-12-08T09:05:00+00:00", "words": "Lovely, thanks"}]}
    model.answers.append(Answer(decision=_speak(), character="Hiro", shown=shown))
    part, _route = _part(ws, model)
    _wake(ws, part)
    assert _kept(ws)[0]["shown"] == shown and _kept(ws)[0]["character"] == "Hiro"
    # The turn's step on the event's record counts what it was shown
    [recorded] = mind_events.events_of_day(ws, mind_events.house_today())
    step = next(s for s in recorded["steps"] if s["part"] == mind_records.INITIATION)
    assert "1 fact(s), 1 item(s) on their mind, 0 skill(s), 1 last start(s)" in str(step)


# -- the Events page's wake, with what became of its message ------------------------------------------------------------


def test_a_sent_message_shows_when_it_left_and_the_persons_answer(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(_speak())
    part, route = _part(ws, model)
    _wake(ws, part)
    assert _kept(ws)[0]["ended"] == "not_sent"  # delivery's stand-in kept nothing in the chat
    sending_id = route.events[0].sending_id
    _started(ws, sending_id, "How did the interview go?", minutes_ago=0)
    assert _kept(ws)[0]["ended"] == "sent" and _kept(ws)[0]["answer"] is None
    _answer(ws, "u9", "Really well!", minutes_ago=-1)
    kept = _kept(ws)[0]
    assert kept["answer"]["text"] == "Really well!" and kept["message"]["sent_at"]
    assert kept["message"]["event_id"] == sending_id and kept["message"]["held"] is None


def test_a_message_the_gate_holds_at_sending_shows_the_rule_that_holds_it(ws: Path) -> None:
    limits = [OPEN]

    async def then_quiet_hours(_ask: Ask) -> Answer:
        limits[0] = _quiet_now()  # quiet hours began while the turn thought
        return Answer(decision=_speak(), character="Hiro", shown=dict(NOTHING_SHOWN))

    gate = PermissionGate(ws, lambda: limits[0])
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    part = Initiation(ws, hub, gate, lambda: prefs, then_quiet_hours)
    _wake(ws, part)
    assert route.events == []
    kept = _kept(ws)[0]
    assert kept["ended"] == "message_held" and kept["words"] == "started a conversation: held at the gate"
    assert kept["message"]["held"]["rule"] == "Quiet hours" and kept["message"]["held"]["until"]


def test_switched_off_a_start_the_gate_held_is_dropped_at_its_review(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.domain import held_events

    limits = [OPEN]

    async def then_quiet_hours(_ask: Ask) -> Answer:
        limits[0] = _quiet_now()
        return Answer(decision=_speak(), character="Hiro", shown=dict(NOTHING_SHOWN))

    gate = PermissionGate(ws, lambda: limits[0])
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    part = Initiation(ws, hub, gate, lambda: prefs, then_quiet_hours)
    settled: list[tuple[str, str]] = []

    async def told(_event: Event, what: str, words: str) -> None:
        settled.append((what, words))

    hub.on_settled(HIRO_WANTS_TO_TALK.name, told)
    _wake(ws, part)
    assert len(held_events.held(ws)) == 1
    # The owner switches initiation off, the quiet hours end, and the review comes
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.switched_off", lambda _path, feature: feature == "initiation")
    limits[0] = OPEN
    held_events.review_now(ws)
    asyncio.run(hub.review("review"))
    assert route.events == [] and held_events.held(ws) == []  # nothing Hiro started is sent
    assert settled == [("dropped", "Initiation is switched off")]


def test_switched_off_an_event_of_the_feature_is_dropped_on_arrival(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.runtime.preferences_runtime.switched_off", lambda _path, feature: feature == "initiation")
    hub = EventHub(gate=PermissionGate(ws, lambda: OPEN), workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    event = wakes.start_event(person_id="", user_id=get_default_user_id(ws), decision=_speak(), skill=None,
                              sending_id="start:1:x", now=utc_now())
    outcome = asyncio.run(hub.receive(event))
    assert outcome.what == "dropped" and outcome.words == "Initiation is switched off" and route.events == []


# -- each person in the family (phase 8) ------------------------------------------------------------------------------


def _family(ws: Path) -> tuple[Any, Any, Any]:
    """Michel the owner, and two kids: Maro, whom the owner switched on, and Yara, left off."""
    from hirocli.domain.people import add_person, update_person

    michel = add_person(ws, name="Michel", role_id="owner")
    maro = add_person(ws, name="Maro", role_id="kid")
    yara = add_person(ws, name="Yara", role_id="kid")
    return michel, update_person(ws, maro.person_id, hiro_writes_first=True), yara


def _user_of(ws: Path, person: Any) -> int:
    from hirocli.domain.people import list_people
    from hirocli.domain.talkers import chat_user_for

    user = chat_user_for(ws, person, list_people(ws))
    assert user is not None
    return user


def _run(ws: Path, part: Initiation, user: int) -> None:
    job = wake_ups.get(ws, PART, purpose_of(user))
    assert job is not None
    asyncio.run(part.run_job(JobRun(ws, job)))


def test_a_wake_is_planned_only_for_the_people_the_owner_switched_on(ws: Path) -> None:
    from hirocli.domain.people import update_person

    michel, maro, yara = _family(ws)
    assert wakes.plan(ws, on=True, every=HOUR) == 2
    planned = {job.purpose: job.what for job in wake_ups.of_part(ws, PART)}
    assert planned == {purpose_of(_user_of(ws, michel)): "Wake for Michel",
                       purpose_of(_user_of(ws, maro)): "Wake for Maro"}
    # The owner switches Maro off and Yara on: Maro's wake is dropped, Michel's keeps its time
    at = wake_ups.get(ws, PART, purpose_of(_user_of(ws, michel))).at  # type: ignore[union-attr]
    update_person(ws, maro.person_id, hiro_writes_first=False)
    update_person(ws, yara.person_id, hiro_writes_first=True)
    assert wakes.plan(ws, on=True, every=HOUR) == 2
    assert {job.what for job in wake_ups.of_part(ws, PART)} == {"Wake for Michel", "Wake for Yara"}
    assert wake_ups.get(ws, PART, purpose_of(_user_of(ws, michel))).at == at  # type: ignore[union-attr]
    # The feature's one switch is over every person's
    assert wakes.plan(ws, on=False, every=HOUR) == 0 and wake_ups.of_part(ws, PART) == []


def test_a_person_switched_on_gets_a_first_message_and_one_switched_off_gets_none(ws: Path, model: _FakeTurn) -> None:
    _michel, maro, yara = _family(ws)
    part, route = _part(ws, model)
    wakes.plan(ws, on=True, every=HOUR)
    model.answers.append(_speak(message="How was the match, Maro?"))
    _run(ws, part, _user_of(ws, maro))
    [event] = route.events
    assert event.for_person == maro.person_id and event.carries[TEXT] == "How was the match, Maro?"
    assert [ask.person for ask in model.asks] == ["Maro"] and model.asks[0].owner is False
    assert wake_ups.get(ws, PART, purpose_of(_user_of(ws, yara))) is None  # no wake for Yara
    assert [w["person"] for w in _kept(ws)] == ["Maro"]


def test_a_wake_still_in_the_table_for_a_person_switched_off_does_nothing(ws: Path, model: _FakeTurn) -> None:
    from hirocli.domain.people import update_person

    _michel, maro, _yara = _family(ws)
    part, route = _part(ws, model)
    wakes.plan(ws, on=True, every=HOUR)
    user = _user_of(ws, maro)
    update_person(ws, maro.person_id, hiro_writes_first=False)  # switched off, and no plan came yet
    model.answers.append(_speak())
    _run(ws, part, user)
    assert model.asks == [] and route.events == [] and _kept(ws) == []  # no AI call, no message, no record


def test_the_family_list_changing_plans_the_wakes_again(ws: Path, model: _FakeTurn) -> None:
    from hirocli.domain.events import DomainEvent, DomainEventType
    from hirocli.domain.people import update_person

    _michel, maro, _yara = _family(ws)
    part, _route = _part(ws, model)
    asyncio.run(part.prepare())
    assert wake_ups.get(ws, PART, purpose_of(_user_of(ws, maro))) is not None
    update_person(ws, maro.person_id, hiro_writes_first=False)
    changed = DomainEvent(type=DomainEventType.PEOPLE_CHANGED, workspace_path=ws, payload={"what": "person_updated"})
    asyncio.run(part.people_changed(changed))
    assert wake_ups.get(ws, PART, purpose_of(_user_of(ws, maro))) is None  # the wake planned for them is dropped
    elsewhere = DomainEvent(type=DomainEventType.PEOPLE_CHANGED, workspace_path=ws / "other", payload={})
    update_person(ws, maro.person_id, hiro_writes_first=True)
    asyncio.run(part.people_changed(elsewhere))
    assert wake_ups.get(ws, PART, purpose_of(_user_of(ws, maro))) is None  # another workspace's list is not ours


def test_a_start_the_gate_held_for_a_person_then_switched_off_is_dropped_at_its_review(ws: Path) -> None:
    from hirocli.domain import held_events
    from hirocli.domain.people import update_person

    _michel, maro, _yara = _family(ws)
    limits = [OPEN]

    async def then_quiet_hours(_ask: Ask) -> Answer:
        limits[0] = _quiet_now()
        return Answer(decision=_speak(), character="Hiro", shown=dict(NOTHING_SHOWN))

    gate = PermissionGate(ws, lambda: limits[0])
    hub = EventHub(gate=gate, workspace_path=ws)
    route = _Route()
    hub.route(DELIVERY, route)
    prefs = load_preferences(ws)
    part = Initiation(ws, hub, gate, lambda: prefs, then_quiet_hours)
    wakes.plan(ws, on=True, every=HOUR)
    _run(ws, part, _user_of(ws, maro))
    assert len(held_events.held(ws)) == 1
    # The owner switches Maro off, the quiet hours end, and the review comes
    update_person(ws, maro.person_id, hiro_writes_first=False)
    limits[0] = OPEN
    held_events.review_now(ws)
    asyncio.run(hub.review("review"))
    assert route.events == [] and held_events.held(ws) == []
    # The Conversation journeys page says why it was dropped
    assert "Hiro may not write to Maro first" in str(mind_events.events_of_day(ws, mind_events.house_today()))


# -- the owner's note --------------------------------------------------------------------------------------------------


def test_the_owners_note_is_kept_with_its_wake(ws: Path, model: _FakeTurn) -> None:
    model.answers.append(Decision(speak=False, silence_reason="Nothing new"))
    part, _route = _part(ws, model)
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


def test_wakes_are_kept_the_days_the_setting_says(ws: Path) -> None:
    def kept(ago: timedelta, days: int) -> None:
        mind_records.wake_ended(ws, mind_records.WakeRecord(
            at=utc_now() - ago, user_id=1, character_id="hiro", person="the owner", character="Hiro", every_s=3600,
            ended=mind_records.WAKE_QUIET), kept_days=days)

    def count() -> int:
        from hiro_commons.sqlite import opened

        from hirocli.domain.data_store import data_db_path

        with opened(data_db_path(ws)) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM initiation_wakes").fetchone()[0])

    kept(timedelta(days=20), 30)
    kept(timedelta(days=5), 30)
    assert count() == 2
    kept(timedelta(0), 10)  # the setting lowered: the wake older than 10 days goes at the next write
    assert count() == 2
    kept(timedelta(0), 1)
    assert count() == 2  # the one from 5 days ago goes; the two from today stay



# -- Hiro Row 1 - Body: the feeling of a conversation Hiro starts --------------------------------------------------------


def test_a_starts_event_carries_the_feeling_its_decision_named() -> None:
    event = wakes.start_event(person_id="", user_id=1, decision=_speak(feeling="concerned", strength=0.6),
                              skill=None, sending_id="start:1:x", now=utc_now())
    assert event.carries[EXPRESSION] == {"feeling": "concerned", "strength": 0.6, "by": "mind"}


@pytest.mark.parametrize("feeling", ["", "grumpy"])
def test_a_decision_with_no_feeling_of_the_list_carries_none(feeling: str) -> None:
    event = wakes.start_event(person_id="", user_id=1, decision=_speak(feeling=feeling), skill=None,
                              sending_id="start:1:x", now=utc_now())
    assert EXPRESSION not in event.carries
