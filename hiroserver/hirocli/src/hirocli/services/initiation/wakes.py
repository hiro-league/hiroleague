"""The time trigger (Hiro Row 1 - Mind B): one repeating wake per person on the job table, and what a wake does.

- **A wake is a job** of the part :data:`PART` (``domain/wake_ups.py``), one per person Hiro may write to first,
  repeating at ``initiation.wake_every_min``. :func:`plan` keeps the jobs in step with the people and the frequency;
  it runs at start and when the feature's switch, the frequency or the family list changes.
- **Whom Hiro may write to first is the owner's switch, person by person** (``Person.hiro_writes_first``, read by
  :func:`people_to_wake`), under the feature's one switch. A person switched off has no wake; a wake that still
  arrives for them does nothing, and a message the gate still holds for them is dropped (the hub asks
  :meth:`Initiation.unwanted`). No second scheduler: the runner
  (``runtime/scheduler.py``) wakes it, and a time that passed while the core was off runs once.
- **A wake** (:meth:`Initiation.run_job`):

  1. **The gate first, before any AI call:** would the permission gate let Hiro start anything for this person now?
     When it would hold or drop it (quiet hours, the gap, the day's most, "Hiro starts nothing"), the wake ends
     there, with the gate's words.
  2. **The initiation turn** (``turn.py``: a graph of Hiro's, run by the agent manager) is shown what every turn is
     shown, and answers speak or stay quiet.
  3. **Quiet:** nothing is sent; the wake is kept with the turn's reason for its silence.
  4. **Speak:** the one message goes to the event hub as "Hiro wants to talk", with its stamp (the skill or none, the
     intent, why now) and the moment it loses its value. The gate judges it as it judges every event, and delivery
     sends it through the one outbox. A message the gate holds waits in the gate's list and is settled at a review:
     the hub tells :meth:`Initiation.settled`.

- **Only Hiro starts a conversation:** a wake is for a person's own conversation with the default character.
- **Switched off** (the ledger's ``initiation``, the owner's switch): no wake is planned, and one that still arrives
  does nothing: no AI call, nothing sent.
- **Every wake is kept** for the Events page (``mind_records.wake_ended``), however it ended, for the days
  ``initiation.wakes_kept_days`` says. Its story is
  ``core.initiation``, a round, titled with the person and what Hiro did.
- **When the AI call fails,** nothing is sent and no failure is counted: the next wake comes at its set time.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.one_at_a_time import OneAtATime
from hiro_commons.timestamps import utc_now

from ...domain import mind_records, wake_ups
from ...domain.events import DomainEvent
from ...domain.jobs_view import JobDetails
from ...domain.mind_records import WakeRecord
from ...domain.wake_ups import Job
from ...runtime import stories
from ...domain.expression import expression_of
from ...runtime.delivery import ABOUT, EXPRESSION, STAMP, TEXT, USER, WHY, WRITTEN
from ...runtime.event_hub import DROPPED, FAILED, HELD, HIRO_WANTS_TO_TALK, SENT, Event, EventHub
from ...runtime.permission_gate import PASS, PermissionGate
from ...runtime.scheduler import JobRun
from ..ai_ask.gate import noting_calls
from ..skills import registry, uses
from .turn import Answer, Ask, Decision, InitiationError

log = Logger.get("SVC.INITIATION")

PART = "initiation"
FEATURE = "initiation"
_PURPOSE = "wake-"
WHY_WORDS = "Hiro wants to talk"
# How long a first message stays worth sending when it has to wait: what the turn says, held between these; the
# middle one when it says nothing
LEAST_WORTH = timedelta(hours=1)
MOST_WORTH = timedelta(days=3)
USUAL_WORTH = timedelta(hours=12)

# One wake at a time per person: a wake cut off and run again never overlaps the next one
_wakes = OneAtATime()

# How each outcome of the message reads in the wake's words and the story's title
_BECAME = {SENT: "sent", HELD: "held at the gate", DROPPED: "dropped at the gate", FAILED: "not sent"}


def purpose_of(user_id: int) -> str:
    """The key of a person's wake in the job table, by their chat user."""
    return f"{_PURPOSE}{int(user_id)}"


def user_of(purpose: str) -> int | None:
    """The chat user a wake's key names, or None when it is no wake's key."""
    rest = purpose[len(_PURPOSE):] if purpose.startswith(_PURPOSE) else ""
    return int(rest) if rest.isdigit() else None


def worth(hours: float) -> timedelta:
    """How long a message stays worth sending, from what the turn said, held to the least and the most."""
    if hours <= 0:
        return USUAL_WORTH
    return min(max(timedelta(hours=hours), LEAST_WORTH), MOST_WORTH)


def people_to_wake(workspace_path: Path) -> dict[int, str]:
    """The people Hiro may write to first, each chat user with what Hiro calls them (blocking): those the owner
    switched on, person by person (``Person.hiro_writes_first``). The one rule for whom a wake is planned and run
    for. A workspace with no family list yet has the seeded user alone, the owner's."""
    from ...domain.people import list_people
    from ...domain.talkers import chat_user_for

    people = list_people(workspace_path)
    if not people:
        user_id = chat_user_for(workspace_path, None, people)
        return {} if user_id is None else {user_id: "the owner"}
    wanted: dict[int, str] = {}
    for person in people:
        if not person.hiro_writes_first:
            continue
        user_id = chat_user_for(workspace_path, person, people)
        if user_id is not None:
            wanted[user_id] = person.hiro_calls_them
    return wanted


def plan(workspace_path: Path, *, on: bool, every: timedelta) -> int:
    """Keep the wakes in the job table in step (blocking): one repeating wake per person to wake, at ``every``; a
    wake of nobody to wake, and every wake while the feature is off, is removed. A wake already planned at this
    frequency keeps its time. Answers how many people have a wake."""
    wanted = people_to_wake(workspace_path) if on else {}
    every_s = int(every.total_seconds())
    for job in wake_ups.of_part(workspace_path, PART):
        if user_of(job.purpose) not in wanted:
            wake_ups.remove(workspace_path, PART, job.purpose)
    for user_id, name in wanted.items():
        job = wake_ups.get(workspace_path, PART, purpose_of(user_id))
        if job is None or job.every_s != every_s:
            wake_ups.set_job(workspace_path, PART, purpose_of(user_id), utc_now() + every, every_s=every_s,
                             what=f"Wake for {name}", data={"user": user_id})
    return len(wanted)


def describe(_workspace_path: Path) -> Callable[[Job], JobDetails]:
    """How the Background work page shows a wake: how often it comes, with a link to the Events page."""

    def details(job: Job) -> JobDetails:
        return JobDetails([("Comes back", mind_records.repeats_words(job.every_s))], "/events", job.what)

    return details


def _name_of(workspace_path: Path, user_id: int) -> tuple[str, str, bool]:
    """A chat user's person id ("" for the seeded user before its owner talks), what Hiro calls them, and whether
    they are the owner (blocking). The seeded user is the owner's."""
    from ...domain.data_store import person_of_chat_user
    from ...domain.people import get_person, list_people
    from ...domain.talkers import is_owner, owner_person

    person_id = person_of_chat_user(workspace_path, user_id)
    person = get_person(workspace_path, person_id) if person_id else owner_person(list_people(workspace_path))
    return (person_id, person.hiro_calls_them if person is not None else "the owner",
            not person_id or (person is not None and is_owner(person)))


def _conversation(workspace_path: Path, user_id: int) -> tuple[Any, str]:
    """The person's own conversation, and the default character's id (blocking)."""
    from ...domain.character import default_character_id
    from ...domain.conversation_channel import person_conversation

    return person_conversation(workspace_path, user_id), default_character_id(workspace_path)


def _character_name(workspace_path: Path, character_id: str) -> str:
    """What a character is called, for the wake's record (blocking); its id when its folder can't be read."""
    from ...domain.character import load_character_from_disk

    try:
        return load_character_from_disk(workspace_path, character_id).name
    except FileNotFoundError:  # the record names it by its id: the turn itself falls back to the default character
        return character_id


def start_event(*, person_id: str, user_id: int, decision: Decision, skill: registry.Skill | None, sending_id: str,
                now: datetime) -> Event:
    """The event a wake's message becomes: "Hiro wants to talk", for the person, with the message as written, its
    stamp, and the moment it loses its value. Hiro chose its moment and nobody asked for it, so it is never
    pressing: the gate always holds it to the limits. Pure."""
    message = decision.message.strip()
    # The feeling the decision named beside its message (Hiro Row 1 - Body): none while the character's feelings are
    # off, or for a name the standard doesn't have
    felt = expression_of(decision.feeling, decision.strength, strip=decision.strip, action=decision.action,
                         action_when=decision.action_when)
    stamp = {"skill": skill.id if skill else "", "skill_name": skill.name if skill else "",
             "intent": " ".join(decision.intent.split()), "asks": " ".join(decision.asks.split()),
             "why": " ".join(decision.why_now.split())}
    return HIRO_WANTS_TO_TALK.event(
        for_person=person_id, sending_id=sending_id, explicit=False, loses_value_at=now + worth(decision.worth_hours),
        carries={USER: user_id, TEXT: message, ABOUT: stamp["intent"] or mind_records.first_words(message),
                 WHY: WHY_WORDS, STAMP: stamp, WRITTEN: True, **({EXPRESSION: felt} if felt else {})},
    )


class Initiation:
    """The time trigger and its wakes, for one workspace."""

    def __init__(self, workspace_path: Path, hub: EventHub, gate: PermissionGate,
                 preferences: Callable[[], Any], turn: Callable[[Ask], Awaitable[Answer]]) -> None:
        self._path = workspace_path
        self._hub = hub
        self._gate = gate
        self._preferences = preferences
        # The initiation turn, run as one of Hiro's graphs (the agent manager's ``initiation_turn``)
        self._turn = turn
        # One plan at a time: the switch, the frequency and the family list can change together
        self._planning = asyncio.Lock()
        hub.on_settled(HIRO_WANTS_TO_TALK.name, self.settled)
        hub.refuse_when(HIRO_WANTS_TO_TALK.name, self.unwanted)

    async def _off(self) -> bool:
        from ...runtime.preferences_runtime import switched_off

        return await asyncio.to_thread(switched_off, self._path, FEATURE)

    def _every(self) -> timedelta:
        return timedelta(minutes=int(self._preferences().initiation.wake_every_min))

    async def catch_up(self) -> None:
        """At start-up, before the runner runs: what a first message sent just before a stop did for a skill is kept
        now (a fix: its record was cut off, so its skill was in no use and its question unknown)."""
        try:
            await asyncio.to_thread(uses.keep_missed_starts, self._path, self._quiet())
        except Exception:  # the server starts all the same
            log.error("❌ Initiation: the first messages sent before the start couldn't be looked at", exc_info=True)

    async def prepare(self) -> None:
        """The wakes planned again from the people and the frequency, before the runner runs; none while the feature
        is switched off."""
        async with self._planning:
            off = await self._off()
            try:
                planned = await asyncio.to_thread(plan, self._path, on=not off, every=self._every())
            except Exception:  # the server starts all the same: the next change to the switch, the frequency or the people plans again
                log.error("❌ Initiation: the wakes couldn't be planned", exc_info=True)
                return
        if off:
            log.info("Initiation: switched off — no wake planned")
        else:
            log.info(f"Initiation: a wake planned for {planned} person(s), every "
                     f"{mind_records.repeats_words(int(self._every().total_seconds())).removeprefix('Every ')}",
                     people=planned)

    async def changed(self, _workspace_path: Path, _changes: dict[str, Any]) -> None:
        """The owner's feature switches or the frequency changed (the preference reactor): the wakes are planned
        again from now."""
        await self.prepare()

    async def people_changed(self, event: DomainEvent) -> None:
        """The family list changed (the bus): the owner switched a person on or off, or someone was added or removed.
        The wakes are planned again, so a person switched off loses theirs."""
        if event.workspace_path == self._path:
            await self.prepare()

    def unwanted(self, event: Event) -> str | None:
        """The hub's question for a message Hiro started, on arrival and at a held one's review (blocking): why it is
        no longer wanted, or None. A person the owner switched off gets none, one the gate still held included."""
        user_id = event.carries.get(USER)
        if user_id in people_to_wake(self._path):
            return None
        return f"Hiro may not write to {_name_of(self._path, int(user_id))[1] if user_id is not None else 'them'} first"

    async def run_job(self, run: JobRun) -> None:
        """The runner's call for one person's wake."""
        user_id = user_of(run.purpose)
        if user_id is None:
            log.warning("⚠️ Initiation: a job that is no person's wake — dropped", purpose=run.purpose)
            return
        if await self._off():
            log.info("Initiation: switched off — a wake passed with no AI call and nothing sent", purpose=run.purpose)
            return
        if user_id not in await asyncio.to_thread(people_to_wake, self._path):
            # The owner's switch for this person is off and their wake was still in the table (switched while the
            # core was stopped): nothing runs, and the next plan removes it
            log.info("Initiation: a wake for a person Hiro may not write to first — passed with no AI call and "
                     "nothing sent", purpose=run.purpose, user_id=user_id)
            return
        async with _wakes.hold(user_id):
            await self._wake(user_id, run.job)

    async def _wake(self, user_id: int, job: Job) -> None:
        path = self._path
        now = utc_now()
        started = time.perf_counter()
        person_id, name, owner = await asyncio.to_thread(_name_of, path, user_id)
        channel, hiro = await asyncio.to_thread(_conversation, path, user_id)
        rec = WakeRecord(at=now, user_id=user_id, character_id=channel.character_id, person=name, character="",
                         every_s=job.every_s, ended=mind_records.WAKE_NOT_RUN)
        # The wake's own id: the person and the wake's time in the table, so a wake a stop cut off and run again
        # sends the same message once (the one way to speak keeps a sending id once)
        sending_id = f"start:{user_id}:{wake_ups.stamp(job.at)}"
        try:
            if await self._may_start(rec, channel, hiro, person_id, sending_id, now):
                # A wake that reaches the turn is a story people look for; one the gate refused is a quiet tick
                with stories.started(stories.INITIATION, "initiation.wake", area="INITIATION", title=f"{name}: woke",
                                     user_id=user_id):
                    rec.story_id = story.current_id() or ""
                    try:
                        await self._decide(rec, job, Ask(user_id=user_id, person_id=person_id, person=name,
                                                         owner=owner, channel_id=int(channel.id),
                                                         character_id=channel.character_id,
                                                         wake_id=f"{user_id}-{wake_ups.stamp(job.at)}"),
                                           sending_id, now)
                    finally:
                        story.retitle(f"{name}: {rec.words or rec.ended}")
        finally:
            rec.took_ms = int((time.perf_counter() - started) * 1000)
            await asyncio.to_thread(mind_records.safely, "a wake", mind_records.wake_ended, path, rec,
                                    kept_days=int(self._preferences().initiation.wakes_kept_days))

    async def _may_start(self, rec: WakeRecord, channel: Any, hiro: str, person_id: str, sending_id: str,
                         now: datetime) -> bool:
        """Before any AI call: whether the gate would let Hiro start anything for this person now, and whether their
        conversation is Hiro's. When not, ``rec`` says why and the wake ends."""
        name, user_id = rec.person, rec.user_id
        probe = HIRO_WANTS_TO_TALK.event(for_person=person_id, sending_id=sending_id, explicit=False,
                                         carries={USER: user_id})
        verdict = await asyncio.to_thread(self._gate.judge, probe, now)
        rec.gate = mind_records.judgement(now, verdict, rec.story_id)
        if verdict.answer != PASS:
            rec.ended, rec.words = mind_records.WAKE_HELD, f"held by the gate, {verdict.words}"
            log.info(f"⏸️ Initiation: {name}'s wake held by the gate — {verdict.words}; no AI call",
                     gate_rule=verdict.rule, user_id=user_id)
            return False
        if channel.character_id != hiro:
            # Only Hiro starts a conversation: this person's own conversation is another character's
            rec.words = "not run: their conversation is with another character, and only Hiro starts one"
            log.info(f"Initiation: {name}'s wake not run — their conversation is with another character",
                     user_id=user_id, character=channel.character_id)
            return False
        return True

    async def _decide(self, rec: WakeRecord, job: Job, ask: Ask, sending_id: str, now: datetime) -> None:
        """The initiation turn and what its decision becomes; ``rec`` is filled as it goes, and kept by the caller
        however it ends."""
        name, user_id, person_id = rec.person, rec.user_id, ask.person_id
        rec.character = await asyncio.to_thread(_character_name, self._path, ask.character_id)
        with noting_calls() as calls:
            try:
                answer = await self._turn(ask)
            except InitiationError as exc:  # logged where it was raised, once
                rec.ai = mind_records.with_tuning(mind_records.ai_of(calls), exc.tuning)
                rec.ended = mind_records.WAKE_NOT_RUN if exc.waits else mind_records.WAKE_FAILED
                rec.words = f"{'not run' if exc.waits else 'failed'}: {exc.words}"
                # A fix: a turn that failed after it was shown its context keeps that on the wake's record, so the
                # owner sees what it had when it stopped
                rec.shown = exc.shown or None
                return
        # The model and tuning it ran with beside its calls (a fix: the record didn't say)
        rec.ai = mind_records.with_tuning(mind_records.ai_of(calls), answer.tuning)
        decision, skill = answer.decision, answer.skill
        rec.character, rec.shown = answer.character or rec.character, answer.shown
        message = decision.message.strip()
        rec.decision = {"speak": bool(decision.speak and message), "skill": skill.name if skill else "",
                        "intent": decision.intent, "why_now": decision.why_now,
                        "silence_reason": decision.silence_reason}
        if not decision.speak or not message:
            reason = (" ".join(decision.silence_reason.split())
                      or ("it wrote no message" if decision.speak else "no reason given"))
            rec.decision["silence_reason"] = reason
            rec.ended, rec.words = mind_records.WAKE_QUIET, "stayed quiet"
            log.info(f"Initiation: Hiro stayed quiet for {name}", user_id=user_id)
            return
        event = start_event(person_id=person_id, user_id=user_id, decision=decision, skill=skill,
                            sending_id=sending_id, now=now)
        rec.message, rec.sending_id = message, sending_id
        outcome = await self._hub.receive(event, before=self._steps(rec, job, skill, now))
        rec.ended = mind_records.WAKE_SPOKE
        with_skill = f" ({skill.name})" if skill else ""
        rec.words = f"started a conversation{with_skill}: {_BECAME.get(outcome.what, outcome.what)}"
        log.info(f"Initiation: Hiro wrote to {name} first{with_skill} — {_BECAME.get(outcome.what, outcome.what)}",
                 user_id=user_id, sending_id=sending_id, skill=skill.id if skill else "")
        if outcome.what == SENT:
            await self._sent(event)

    @staticmethod
    def _steps(rec: WakeRecord, job: Job, skill: registry.Skill | None, now: datetime) -> list[dict[str, Any]]:
        """The time trigger's and the initiation turn's steps on the event's record, for the Events page."""
        decision = rec.decision or {}
        shown = rec.shown or {}
        return [
            mind_records.step(mind_records.TRIGGER, now, None,
                              [("Wake", mind_records.repeats_words(job.every_s)), ("Person", rec.person)],
                              [("Gate", "Hiro may start a conversation now")]),
            mind_records.step(mind_records.INITIATION, now, None,
                              [("Shown", f"{sum(len(g.get('facts') or []) for g in shown.get('about') or [])} "
                                         f"fact(s), {len(shown.get('mind') or [])} item(s) on their mind, "
                                         f"{len(shown.get('skills') or [])} skill(s), "
                                         f"{len(shown.get('starts') or [])} last start(s)"),
                               ("Skill", skill.name if skill else "None")],
                              [("Intent", str(decision.get("intent") or "")), ("Why now", str(decision.get("why_now") or "")),
                               ("Message", rec.message)], rec.ai),
        ]

    async def settled(self, event: Event, what: str, _words: str) -> None:
        """The hub's call for a message the gate held, once a review settled it: sent, failed or dropped."""
        if what == SENT:
            await self._sent(event)

    def _quiet(self) -> timedelta:
        """The silence after which a conversation is over: memory's own gap."""
        return timedelta(minutes=int(self._preferences().memory.extraction.session_gap_minutes))

    async def _sent(self, event: Event) -> None:
        """A first message left: the skill it follows is in use from it on, and what it asks waits for an answer
        (``services/skills/uses.py``)."""
        try:
            await asyncio.to_thread(uses.keep_start, self._path, event.sending_id, self._quiet())
        except Exception:  # the message went: a record that couldn't be kept never sends it again
            log.error("❌ Initiation: what a first message did for a skill couldn't be kept — the next start keeps it",
                      msg_id=event.sending_id, exc_info=True)


__all__ = ["FEATURE", "PART", "Initiation", "describe", "people_to_wake", "plan", "purpose_of", "start_event",
           "user_of", "worth"]
