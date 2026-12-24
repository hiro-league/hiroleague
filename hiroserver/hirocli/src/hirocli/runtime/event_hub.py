"""The event hub: the one way in for everything that reaches Hiro (Hiro Row 1 - Mind A, phases 3 and 6).

Every event has one shape (:class:`Event`), whatever its kind. A kind is declared once (:class:`EventKind`): its name,
its route, who chooses the moment of its events, and whether it wants the character's wording. The hub finds an
event's declaration by its kind, has the permission gate judge it (``runtime/permission_gate.py``), and hands it to
that route when it passes. A route is registered by the part that owns it (the conversation turn by the communication
manager, delivery by its own part), so a new kind or a new route changes no code here.

- **Every event passes the gate,** a person's message included (it passes on its facts alone, with no read).
- **What the gate holds waits in its waiting list** (``domain/held_events.py``), never in what sent it. The scheduler
  wakes the hub's review (:meth:`EventHub.review`, part ``gate``) when a wait ends, and each held event is judged again
  with the limits as they are then: it passes (and takes its route), waits again, or is dropped. A review is the story
  ``core.gate_review``.
- **The hub holds nothing else:** whoever sends an event keeps it until :meth:`EventHub.receive` answers what became of
  it (an :class:`Outcome`). An event held and settled later at a review is told to its sender through the handler it
  registered for its kind (:meth:`EventHub.on_settled`). One whose words say the time is made again by its sender when
  a review lets it pass (:meth:`EventHub.say_again`).

The sender opens the event's story before it hands the event in (a person's message: its own story; a reminder: its
``core.reminder_due``), and the hub's lines join it.

    hub = EventHub(KINDS, gate=gate, workspace_path=path)
    hub.route(CONVERSATION_TURN, start_turn)
    await hub.receive(PERSON_MESSAGE.event(for_person=..., sending_id=..., carries={...}))
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import dated_datetime, human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ..domain import mind_records
from ..domain.mind_records import EventRecord

if TYPE_CHECKING:
    from .permission_gate import PermissionGate, Verdict
    from .scheduler import JobRun

log = Logger.get("HUB")

# Who chose an event's moment: the person (they wrote, or set the time), Hiro (it decided to speak), or the house (a
# notice of the core about itself, such as a part that went down: never Hiro's initiative, so never held to its limits)
CHOSEN_BY_PERSON = "person"
CHOSEN_BY_HIRO = "hiro"
CHOSEN_BY_HOUSE = "house"
_CHOSEN_BY = (CHOSEN_BY_PERSON, CHOSEN_BY_HIRO, CHOSEN_BY_HOUSE)
_CHOSEN_WORDS = {CHOSEN_BY_PERSON: "The person", CHOSEN_BY_HIRO: "Hiro", CHOSEN_BY_HOUSE: "The house"}

# The routes an event can take
CONVERSATION_TURN = "conversation turn"
DELIVERY = "delivery"

# What became of an event: a route that answers nothing (a conversation turn runs on its own) is "routed"; "not sent" is
# a notice of the house with no WhatsApp to go to now, which the pages still show
ROUTED, SENT, NOT_SENT, FAILED, HELD, DROPPED = "routed", "sent", "not sent", "failed", "held", "dropped"

# A held event that passes at a review but whose send fails is tried again at later reviews, this many times in all
MOST_TRIES = 5

# How a route's answer reads on the Events page, when the route said nothing more itself
_ENDED = {SENT: "Sent", NOT_SENT: "Not sent", FAILED: "Not sent: the message failed"}
_ANSWER_WORDS = {"pass": "Pass", "wait": "Wait", "drop": "Drop"}


@dataclass(frozen=True)
class Event:
    """One thing that reached Hiro. The gate's rules read its facts (who chose the moment, whether the person asked for
    it, how pressing it is, when it loses its value); its route reads what it carries."""

    kind: str
    for_person: str
    chosen_by: str
    sending_id: str
    carries: Mapping[str, Any] = field(default_factory=dict)
    pressing: str | None = None
    loses_value_at: datetime | None = None
    wants_wording: bool = False
    # The person asked for it or agreed to it (an explicit reminder); False: Hiro thought of it (an implicit one), so it
    # never passes the limits on its moment or its importance
    explicit: bool = True

    def to_json(self) -> str:
        """The event as the waiting list keeps it (what it carries must be plain values)."""
        return json.dumps({
            "kind": self.kind, "for_person": self.for_person, "chosen_by": self.chosen_by,
            "sending_id": self.sending_id, "carries": dict(self.carries), "pressing": self.pressing,
            "loses_value_at": utc_iso(self.loses_value_at) if self.loses_value_at else "",
            "wants_wording": self.wants_wording, "explicit": self.explicit,
        })

    @classmethod
    def from_json(cls, text: str) -> Event:
        data = json.loads(text)
        lost = data.get("loses_value_at") or ""
        return cls(kind=data["kind"], for_person=data["for_person"], chosen_by=data["chosen_by"],
                   sending_id=data["sending_id"], carries=data.get("carries") or {}, pressing=data.get("pressing"),
                   loses_value_at=parse_iso8601_utc(lost) if lost else None,
                   wants_wording=bool(data.get("wants_wording")), explicit=bool(data.get("explicit", True)))


@dataclass(frozen=True)
class EventKind:
    """A kind of event, declared once. ``label`` is how a log line names one ("a person's message"); ``shown`` how the
    Events page names it ("Your message")."""

    name: str
    label: str
    route: str
    chosen_by: str
    wording: bool
    shown: str = ""
    says: str = ""  # a route that speaks: the kind of message it says (runtime/speak.py)
    # The feature the owner switches as a whole (domain/features.py) that this kind's events are part of: while it is
    # off the hub drops them, a held one too ("" = part of none)
    feature: str = ""

    def __post_init__(self) -> None:
        if self.chosen_by not in _CHOSEN_BY:
            raise ValueError(f"{self.name}: who chooses the moment is one of {_CHOSEN_BY}, not {self.chosen_by!r}")

    def event(self, *, for_person: str, sending_id: str, carries: Mapping[str, Any] | None = None,
              pressing: str | None = None, loses_value_at: datetime | None = None,
              wording: bool | None = None, explicit: bool = True) -> Event:
        """An event of this kind, with the facts its declaration gives. ``wording`` False turns the declared wording
        off for this one (a plain reminder, or wording turned off in the settings). ``explicit`` False: Hiro thought of
        it, nobody asked for it."""
        return Event(kind=self.name, for_person=for_person, chosen_by=self.chosen_by, sending_id=sending_id,
                     carries=dict(carries or {}), pressing=pressing, loses_value_at=loses_value_at,
                     wants_wording=self.wording if wording is None else self.wording and wording, explicit=explicit)


# A person's message: they chose its moment, and Hiro replies in a conversation turn (no wording is asked for)
PERSON_MESSAGE = EventKind("person_message", "a person's message", CONVERSATION_TURN, CHOSEN_BY_PERSON, wording=False,
                           shown="Your message")
# A due reminder, or one of its early alerts: the person set its time (an alert follows from it), so it always passes
# when they asked for the reminder (an implicit one is held to the limits); delivered in the character's words unless it is a plain one
DUE_REMINDER = EventKind("due_reminder", "a due reminder", DELIVERY, CHOSEN_BY_PERSON, wording=True,
                         shown="Due reminder", says="reminder")
# A reminder check-in: the reminder agent chose its moment at a next look, so it is held to the limits
REMINDER_CHECK_IN = EventKind("reminder_check_in", "a reminder check-in", DELIVERY, CHOSEN_BY_HIRO, wording=True,
                              shown="Reminder check-in", says="check_in")

# A part's state (Ground B, phase 6): a part of the core went down, or is back. The house's notice to the owner, in
# plain words: it passes the gate, never counts as something Hiro started, and it goes on WhatsApp only, after quiet hours
PART_STATE = EventKind("part_state", "a part's state", DELIVERY, CHOSEN_BY_HOUSE, wording=False, shown="A part's state",
                       says="part_state")

# Hiro wants to talk (Hiro Row 1 - Mind B): the first message the initiation turn wrote when it woke for a person.
# Hiro chose its moment and nobody asked for it, so it is always held to the limits; it arrives written, with its stamp
HIRO_WANTS_TO_TALK = EventKind("hiro_wants_to_talk", "a conversation Hiro starts", DELIVERY, CHOSEN_BY_HIRO,
                               wording=False, shown="Hiro wants to talk", says="started", feature="initiation")

KINDS = (PERSON_MESSAGE, DUE_REMINDER, REMINDER_CHECK_IN, PART_STATE, HIRO_WANTS_TO_TALK)

Route = Callable[[Event], Awaitable[str | None]]
Settled = Callable[[Event, str, str], Awaitable[None]]
# A held event as its sender would make it now (its words say the time)
SaidNow = Callable[[Event], Awaitable[Event]]
# Why an event is no longer wanted, in words, or None (blocking: the hub asks it off the loop)
Unwanted = Callable[[Event], "str | None"]


@dataclass(frozen=True)
class Outcome:
    """What became of an event the hub received: ``what`` is one of routed, sent, not sent, failed, held, dropped; ``words``
    why, for a record and the logs (the gate rule's words, or the route's)."""

    what: str
    words: str = ""
    rule: str = ""


def _ms_since(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _about(event: Event) -> str:
    """What an event carries, in a few words, for the Events page: the sender puts them in its ``about``."""
    return mind_records.first_words(str(event.carries.get("about") or ""), 120)


def _held_since(held_at: str, now: datetime) -> datetime:
    try:
        return parse_iso8601_utc(held_at)
    except ValueError:  # a waiting list row with no time of its own: its review's time stands in
        return now


class EventNotRouted(RuntimeError):
    """An event the hub could not hand to a route: its kind or its route was never declared. A bug in the code that
    sent it, never something a person did."""


class EventHub:
    """Receives every event in one shape, has the gate judge it, and hands it to its kind's route."""

    def __init__(self, kinds: tuple[EventKind, ...] = KINDS, *, gate: PermissionGate | None = None,
                 workspace_path: Path | None = None) -> None:
        names = [k.name for k in kinds]
        if len(set(names)) != len(names):
            raise ValueError(f"A kind of event is declared once: {names}")
        if gate is not None and workspace_path is None:
            raise ValueError("A hub with a gate keeps its waiting list in a workspace")
        self._kinds = {k.name: k for k in kinds}
        self._routes: dict[str, Route] = {}
        self._settled: dict[str, Settled] = {}
        self._said_now: dict[str, SaidNow] = {}
        self._unwanted: dict[str, Unwanted] = {}
        self._gate = gate
        self._path = workspace_path

    @property
    def gate(self) -> PermissionGate | None:
        """The permission gate that judges every event: a part that asks it before it makes an event reads it here
        (Mind B's time trigger, before any AI call)."""
        return self._gate

    def route(self, name: str, handler: Route) -> None:
        """Register the route ``name``: the part that owns it calls this once, at start."""
        if name in self._routes:
            raise ValueError(f"The route {name!r} is registered already")
        self._routes[name] = handler

    def on_settled(self, kind: str, handler: Settled) -> None:
        """The sender of ``kind``'s events is told here what became of one the gate held: ``handler(event, what,
        words)``, once, when a review lets it pass (sent or failed) or drops it."""
        if kind not in self._kinds:
            raise ValueError(f"No kind of event is called {kind!r}")
        self._settled[kind] = handler

    def say_again(self, kind: str, handler: SaidNow) -> None:
        """The sender of ``kind``'s events makes a held one's words again here, when a review lets it pass and before
        its route: ``handler(event)`` answers the event as it stands now."""
        if kind not in self._kinds:
            raise ValueError(f"No kind of event is called {kind!r}")
        self._said_now[kind] = handler

    def refuse_when(self, kind: str, check: Unwanted) -> None:
        """The sender of ``kind``'s events says here when one is no longer wanted: ``check(event)`` answers why, in
        words, or None. Asked on arrival and at a held one's review, after the owner's switch for the kind's feature
        and before any rule of the gate; an unwanted event is dropped (Mind B: a person the owner switched off)."""
        if kind not in self._kinds:
            raise ValueError(f"No kind of event is called {kind!r}")
        self._unwanted[kind] = check

    def _kind_and_route(self, event: Event) -> tuple[EventKind, Route]:
        kind = self._kinds.get(event.kind)
        handler = self._routes.get(kind.route) if kind is not None else None
        if kind is None or handler is None:
            why = "its kind was never declared" if kind is None else f"no part runs the route {kind.route!r}"
            log.error(f"❌ Hub: an event could not be routed — {why}", event_kind=event.kind,
                      sending_id=event.sending_id)
            raise EventNotRouted(f"{event.kind}: {why}")
        return kind, handler

    async def _switched_off(self, event: Event, kind: EventKind) -> Verdict | None:
        """The answer for an event of a feature the owner switched off as a whole, or one its sender no longer wants
        (``refuse_when``): dropped, before any rule of the gate is read (None otherwise). Off the loop: the switches
        are in the settings and the family list. A fix: a start the gate held was still sent at its review after
        initiation was switched off."""
        if self._path is None:
            return None
        from ..domain.features import FEATURES
        from .permission_gate import DROP, RuleCheck, Verdict
        from .preferences_runtime import switched_off

        if kind.feature and await asyncio.to_thread(switched_off, self._path, kind.feature):
            words = f"{FEATURES[kind.feature].label} is switched off"
            return Verdict(DROP, "switched_off", words, checks=(RuleCheck("switched_off", "Switched off", DROP, words),))
        check = self._unwanted.get(kind.name)
        words = await asyncio.to_thread(check, event) if check is not None else None
        if words:
            return Verdict(DROP, "not_wanted", words, checks=(RuleCheck("not_wanted", "Switched off", DROP, words),))
        return None

    async def _judge(self, event: Event, kind: EventKind, now: datetime) -> Verdict | None:
        """The gate's verdict (None with no gate), after the owner's switch for the kind's feature. On the loop while
        the rules read only the event's facts; off it once one needs what Hiro started today."""
        off = await self._switched_off(event, kind)
        if off is not None:
            return off
        if self._gate is None:
            return None
        from .permission_gate import NeedsCounts

        try:
            return self._gate.judge(event, now, may_read=False)
        except NeedsCounts:
            return await asyncio.to_thread(self._gate.judge, event, now)

    async def receive(self, event: Event, *, before: Sequence[dict[str, Any]] = ()) -> Outcome:
        """Judge ``event`` at the gate and, when it passes, hand it to its route. Answers what became of it. Raises
        :class:`EventNotRouted` when its kind or route is unknown (logged here as an error: the sender keeps the
        event). ``before``: the steps of the part that made the event (the reminder system's), which its record on the
        Events page starts with."""
        from .permission_gate import DROP, WAIT

        started = time.perf_counter()
        kind, handler = self._kind_and_route(event)
        now = utc_now()
        hub_ms = _ms_since(started)
        verdict = await self._judge(event, kind, now)
        judged_ms = _ms_since(started) - hub_ms
        facts = {"event_kind": kind.name, "chosen_by": event.chosen_by, "for_person": event.for_person,
                 "sending_id": event.sending_id}
        steps = [*before, self._hub_step(event, kind, now, hub_ms)]
        if verdict is not None and verdict.answer == DROP:
            log.info(f"🚫 Gate: {kind.label} dropped — {verdict.words}", gate_rule=verdict.rule, **facts)
            await self._record(event, kind, now, verdict, mind_records.DROPPED, steps, judged_ms,
                               outcome=f"Dropped: {verdict.words}")
            return Outcome(DROPPED, verdict.words, verdict.rule)
        if verdict is not None and verdict.answer == WAIT:
            until = verdict.until or now
            assert self._path is not None  # a hub with a gate has its workspace (checked at build)
            await asyncio.to_thread(self._hold, event, verdict.words, until)
            log.info(f"⏸️ Gate: {kind.label} held — {verdict.words}", gate_rule=verdict.rule,
                     review_at=utc_iso(until), **facts)
            await self._record(event, kind, now, verdict, mind_records.HELD, steps, judged_ms,
                               outcome=f"Held: {verdict.words}")
            return Outcome(HELD, verdict.words, verdict.rule)
        passed = f" — passed the gate: {verdict.words}" if verdict is not None else ""
        # The line joins the story the sender opened for the event (a chat message's own), so it opens none itself
        log.info(f"🔀 Hub: {kind.label} routed to a {kind.route}{passed}",
                 event_route=kind.route, gate_rule=verdict.rule if verdict is not None else "", **facts)
        if verdict is not None:
            await self._record(event, kind, now, verdict, mind_records.PASSED, steps, judged_ms, route=kind.route)
        what = await handler(event) or ROUTED
        await self._recorded_end(event, kind, what)
        return Outcome(what, verdict.words if verdict is not None else "",
                       verdict.rule if verdict is not None else "")

    # -- the Events page's record of what the hub did ----------------------------------------------------------------

    @staticmethod
    def _hub_step(event: Event, kind: EventKind, now: datetime, ms: int) -> dict[str, Any]:
        return mind_records.step(mind_records.HUB, now, ms,
                                 [("Kind", kind.shown or kind.label), ("What it carries", _about(event))],
                                 [("Handed to", "The permission gate")])

    @staticmethod
    def _gate_step(event: Event, now: datetime, verdict: Verdict, ms: int) -> dict[str, Any]:
        answer = _ANSWER_WORDS.get(verdict.answer, verdict.answer)
        if verdict.until is not None:
            answer += f" until {dated_datetime(verdict.until)}"
        lost = dated_datetime(event.loses_value_at) if event.loses_value_at else "Never"
        return mind_records.step(
            mind_records.GATE, now, ms,
            [("Who chose the moment", _CHOSEN_WORDS.get(event.chosen_by, event.chosen_by)),
             ("Asked for by the person", "Yes" if event.explicit else "No"), ("How pressing", event.pressing or ""),
             ("Loses its value", lost), ("Rules read", str(len(verdict.checks)))],
            [("Answer", answer), ("Rule", verdict.label), ("Why", verdict.words)],
        )

    async def _record(self, event: Event, kind: EventKind, now: datetime, verdict: Verdict, page_verdict: str,
                      steps: list[dict[str, Any]], judged_ms: int, *, outcome: str | None = None,
                      route: str = "", at: datetime | None = None, keep_rule: bool = False) -> None:
        """Keep what the gate did with the event, for the Events page; a review adds to the event's row (``at``: when
        it first arrived, for an event held before the page kept any; ``keep_rule``: it passed at a review, so the
        rule that held it stays; ``outcome`` "" clears the last one, for its route to say). Never fails: a failed
        write is one warning."""
        if self._path is None:
            return
        wake = mind_records.current_wake()
        story_id = story.current_id() or ""
        rec = EventRecord(
            at=at or now, sending_id=event.sending_id, kind=event.kind, kind_label=kind.shown or kind.label,
            for_person=event.for_person, chosen_by=event.chosen_by, about=_about(event), pressing=event.pressing or "",
            explicit=event.explicit, wants_wording=event.wants_wording, verdict=page_verdict,
            rule=None if keep_rule else verdict.label, words=None if keep_rule else verdict.words, route=route,
            outcome=outcome, story_id=story_id, judgements=[mind_records.judgement(now, verdict, story_id)],
            steps=[*([mind_records.scheduler_step(wake)] if wake else []), *steps,
                   self._gate_step(event, now, verdict, judged_ms)],
        )
        await asyncio.to_thread(mind_records.safely, "an event", mind_records.record_event, self._path, rec)

    async def _recorded_end(self, event: Event, kind: EventKind, what: str) -> None:
        """How the event ended, unless its route said it already (delivery does; a conversation turn says it when it
        ends)."""
        if self._path is None or self._gate is None:
            return
        ended = _ENDED.get(what, f"Handed to a {kind.route}")
        await asyncio.to_thread(mind_records.safely, "an event's outcome", mind_records.set_outcome, self._path,
                                event.sending_id, ended)

    def _hold(self, event: Event, words: str, until: datetime) -> None:
        from ..domain import held_events

        assert self._path is not None
        held_events.hold(self._path, sending_id=event.sending_id, kind=event.kind, for_person=event.for_person,
                         event=event.to_json(), rule=words, review_at=until, loses_value_at=event.loses_value_at)

    # -- the review of what the gate holds ---------------------------------------------------------------------------

    async def run_review(self, _run: JobRun) -> None:
        """The runner's call for the gate's one job, its review."""
        await self.review()

    async def review(self, purpose: str = "") -> None:
        """The scheduler's call (part ``gate``): judge again every held event whose review has come, with the limits
        as they are now. Each passes and takes its route, waits again, or is dropped; its sender is told once it is
        settled. A review that finds something is the story ``core.gate_review``."""
        from ..domain import held_events

        if self._gate is None or self._path is None:
            return
        try:
            await self._review_due()
        finally:
            # The wake-up follows the list whatever the review did, so nothing held is ever left without one (a review
            # woken early, by a change of the limits, judges what has come and leaves the rest for later)
            await asyncio.to_thread(held_events.plan_review, self._path)

    async def _review_due(self) -> None:
        from ..domain import held_events
        from . import stories

        assert self._path is not None
        now = utc_now()
        due = [h for h in await asyncio.to_thread(held_events.held, self._path) if h.review_at <= now]
        if not due:
            return
        with stories.started(stories.GATE_REVIEW, "gate.review", area="HUB",
                             title=f"Reviewing {len(due)} held message(s)", held=len(due)):
            became: Counter[str] = Counter()
            for item in due:
                try:
                    became[await self._review_one(item, now)] += 1
                except Exception:  # one held event that can't be judged never stops the others
                    log.error("❌ Gate: a held event couldn't be reviewed — judged again at the next review",
                              sending_id=item.sending_id, exc_info=True)
                    became["failed to review"] += 1
            said = ", ".join(f"{n} {what}" for what, n in became.items())
            story.retitle(f"{len(due)} held message(s) reviewed: {said}")
            log.info(f"Gate: {len(due)} held message(s) reviewed: {said}", held=len(due),
                     **{f"outcome_{k.replace(' ', '_')}": v for k, v in became.items()})

    async def _review_one(self, item: Any, now: datetime) -> str:
        """Judge one held event again; answers what became of it, in words for the review's title."""
        from ..domain import held_events
        from .permission_gate import DROP, WAIT
        from .scheduler import retry_wait

        assert self._gate is not None and self._path is not None
        event = Event.from_json(item.event)
        kind, handler = self._kind_and_route(event)
        started = time.perf_counter()
        verdict = await self._switched_off(event, kind) or await asyncio.to_thread(self._gate.judge, event, now)
        judged_ms = _ms_since(started)
        facts = {"event_kind": kind.name, "for_person": event.for_person, "sending_id": event.sending_id,
                 "gate_rule": verdict.rule}
        arrived = _held_since(item.held_at, now)
        if verdict.answer == WAIT:
            until = verdict.until or now
            await asyncio.to_thread(held_events.wait_again, self._path, item.id, rule=verdict.words, review_at=until)
            log.info(f"⏸️ Gate: {kind.label} held again — {verdict.words}", review_at=utc_iso(until), **facts)
            await self._record(event, kind, now, verdict, mind_records.HELD, [], judged_ms, at=arrived,
                               outcome=f"Held again: {verdict.words}")
            return "wait again"
        if verdict.answer == DROP:
            await asyncio.to_thread(held_events.release, self._path, item.id)
            log.info(f"🚫 Gate: {kind.label} dropped at a review — {verdict.words}", **facts)
            await self._record(event, kind, now, verdict, mind_records.DROPPED, [], judged_ms, at=arrived,
                               outcome=f"Dropped at a review: {verdict.words}")
            await self._tell_sender(event, DROPPED, verdict.words)
            return "dropped"
        log.info(f"🔀 Hub: {kind.label} held since {item.held_at} routed to a {kind.route} — passed the gate: "
                 f"{verdict.words}", event_route=kind.route, **facts)
        # Passed at a review: the page keeps the rule that held it, and the route says how it ended
        await self._record(event, kind, now, verdict, mind_records.PASSED, [], judged_ms, at=arrived,
                           route=kind.route, keep_rule=True, outcome="")
        event = await self._as_it_stands(event)
        what = await handler(event) or ROUTED
        if what == FAILED and item.tries + 1 < MOST_TRIES:
            until = now + retry_wait(item.tries + 1)
            await asyncio.to_thread(held_events.wait_again, self._path, item.id, rule="its send failed",
                                    review_at=until, tried=True)
            log.warning(f"⚠️ Gate: {kind.label} passed but its send failed — tried again "
                        f"{human_datetime(until, now)}", tries=item.tries + 1, **facts)
            await asyncio.to_thread(mind_records.safely, "an event's outcome", mind_records.add_step, self._path,
                                    event.sending_id, mind_records.step(mind_records.GATE, utc_now(), None, [],
                                                                        [("Held again", "Its send failed")]),
                                    outcome=f"Passed, but its send failed: tried again {dated_datetime(until)}")
            return "tried again later"
        await self._recorded_end(event, kind, what)
        await asyncio.to_thread(held_events.release, self._path, item.id)
        await self._tell_sender(event, what, verdict.words if what != FAILED else f"its send failed {MOST_TRIES} times")
        return what

    async def _as_it_stands(self, event: Event) -> Event:
        handler = self._said_now.get(event.kind)
        if handler is None:
            return event
        try:
            return await handler(event)
        except Exception:  # its words as they were held are better than no message
            log.error("❌ Gate: a held event's words couldn't be made again — it goes as it was held",
                      event_kind=event.kind, sending_id=event.sending_id, exc_info=True)
            return event

    async def _tell_sender(self, event: Event, what: str, words: str) -> None:
        handler = self._settled.get(event.kind)
        if handler is None:
            return
        try:
            await handler(event, what, words)
        except Exception:  # the event is settled: its sender failing to record it never sends it again
            log.error("❌ Gate: the sender of a settled event couldn't record it", event_kind=event.kind,
                      sending_id=event.sending_id, outcome=what, exc_info=True)
