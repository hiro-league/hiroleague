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
  registered for its kind (:meth:`EventHub.on_settled`).

The sender opens the event's story before it hands the event in (a person's message: its own story; a reminder: its
``core.reminder_due``), and the hub's lines join it.

    hub = EventHub(KINDS, gate=gate, workspace_path=path)
    hub.route(CONVERSATION_TURN, start_turn)
    await hub.receive(PERSON_MESSAGE.event(for_person=..., sending_id=..., carries={...}))
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now

if TYPE_CHECKING:
    from .permission_gate import PermissionGate, Verdict

log = Logger.get("HUB")

# Who chose an event's moment: the person (they wrote, or set the time) or Hiro (it decided to speak)
CHOSEN_BY_PERSON = "person"
CHOSEN_BY_HIRO = "hiro"
_CHOSEN_BY = (CHOSEN_BY_PERSON, CHOSEN_BY_HIRO)

# The routes an event can take
CONVERSATION_TURN = "conversation turn"
DELIVERY = "delivery"

# What became of an event: a route that answers nothing (a conversation turn runs on its own) is "routed"
ROUTED, SENT, FAILED, HELD, DROPPED = "routed", "sent", "failed", "held", "dropped"

# A held event that passes at a review but whose send fails is tried again at later reviews, this many times in all
MOST_TRIES = 5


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
    """A kind of event, declared once. ``label`` is how a log line names one ("a person's message")."""

    name: str
    label: str
    route: str
    chosen_by: str
    wording: bool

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
PERSON_MESSAGE = EventKind("person_message", "a person's message", CONVERSATION_TURN, CHOSEN_BY_PERSON, wording=False)
# A due reminder, or one of its early alerts: the person set its time (an alert follows from it), so it always passes
# when they asked for the reminder (an implicit one is held to the limits); delivered in the character's words unless it is a plain one
DUE_REMINDER = EventKind("due_reminder", "a due reminder", DELIVERY, CHOSEN_BY_PERSON, wording=True)
# A reminder check-in: the reminder agent chose its moment at a next look, so it is held to the limits
REMINDER_CHECK_IN = EventKind("reminder_check_in", "a reminder check-in", DELIVERY, CHOSEN_BY_HIRO, wording=True)

KINDS = (PERSON_MESSAGE, DUE_REMINDER, REMINDER_CHECK_IN)

Route = Callable[[Event], Awaitable[str | None]]
Settled = Callable[[Event, str, str], Awaitable[None]]


@dataclass(frozen=True)
class Outcome:
    """What became of an event the hub received: ``what`` is one of routed, sent, failed, held, dropped; ``words``
    why, for a record and the logs (the gate rule's words, or the route's)."""

    what: str
    words: str = ""
    rule: str = ""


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
        self._gate = gate
        self._path = workspace_path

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

    def _kind_and_route(self, event: Event) -> tuple[EventKind, Route]:
        kind = self._kinds.get(event.kind)
        handler = self._routes.get(kind.route) if kind is not None else None
        if kind is None or handler is None:
            why = "its kind was never declared" if kind is None else f"no part runs the route {kind.route!r}"
            log.error(f"❌ Hub: an event could not be routed — {why}", event_kind=event.kind,
                      sending_id=event.sending_id)
            raise EventNotRouted(f"{event.kind}: {why}")
        return kind, handler

    async def _judge(self, event: Event, now: datetime) -> Verdict | None:
        """The gate's verdict (None with no gate). On the loop while the rules read only the event's facts; off it
        once one needs what Hiro started today."""
        if self._gate is None:
            return None
        from .permission_gate import NeedsCounts

        try:
            return self._gate.judge(event, now, may_read=False)
        except NeedsCounts:
            return await asyncio.to_thread(self._gate.judge, event, now)

    async def receive(self, event: Event) -> Outcome:
        """Judge ``event`` at the gate and, when it passes, hand it to its route. Answers what became of it. Raises
        :class:`EventNotRouted` when its kind or route is unknown (logged here as an error: the sender keeps the
        event)."""
        from .permission_gate import DROP, WAIT

        kind, handler = self._kind_and_route(event)
        now = utc_now()
        verdict = await self._judge(event, now)
        facts = {"event_kind": kind.name, "chosen_by": event.chosen_by, "for_person": event.for_person,
                 "sending_id": event.sending_id}
        if verdict is not None and verdict.answer == DROP:
            log.info(f"🚫 Gate: {kind.label} dropped — {verdict.words}", gate_rule=verdict.rule, **facts)
            return Outcome(DROPPED, verdict.words, verdict.rule)
        if verdict is not None and verdict.answer == WAIT:
            until = verdict.until or now
            assert self._path is not None  # a hub with a gate has its workspace (checked at build)
            await asyncio.to_thread(self._hold, event, verdict.words, until)
            log.info(f"⏸️ Gate: {kind.label} held — {verdict.words}", gate_rule=verdict.rule,
                     review_at=utc_iso(until), **facts)
            return Outcome(HELD, verdict.words, verdict.rule)
        passed = f" — passed the gate: {verdict.words}" if verdict is not None else ""
        # The line joins the story the sender opened for the event (a chat message's own), so it opens none itself
        log.info(f"🔀 Hub: {kind.label} routed to a {kind.route}{passed}",
                 event_route=kind.route, gate_rule=verdict.rule if verdict is not None else "", **facts)
        what = await handler(event)
        return Outcome(what or ROUTED, verdict.words if verdict is not None else "",
                       verdict.rule if verdict is not None else "")

    def _hold(self, event: Event, words: str, until: datetime) -> None:
        from ..domain import held_events

        assert self._path is not None
        held_events.hold(self._path, sending_id=event.sending_id, kind=event.kind, for_person=event.for_person,
                         event=event.to_json(), rule=words, review_at=until, loses_value_at=event.loses_value_at)

    # -- the review of what the gate holds ---------------------------------------------------------------------------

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
        verdict = await asyncio.to_thread(self._gate.judge, event, now)
        facts = {"event_kind": kind.name, "for_person": event.for_person, "sending_id": event.sending_id,
                 "gate_rule": verdict.rule}
        if verdict.answer == WAIT:
            until = verdict.until or now
            await asyncio.to_thread(held_events.wait_again, self._path, item.id, rule=verdict.words, review_at=until)
            log.info(f"⏸️ Gate: {kind.label} held again — {verdict.words}", review_at=utc_iso(until), **facts)
            return "wait again"
        if verdict.answer == DROP:
            await asyncio.to_thread(held_events.release, self._path, item.id)
            log.info(f"🚫 Gate: {kind.label} dropped at a review — {verdict.words}", **facts)
            await self._tell_sender(event, DROPPED, verdict.words)
            return "dropped"
        log.info(f"🔀 Hub: {kind.label} held since {item.held_at} routed to a {kind.route} — passed the gate: "
                 f"{verdict.words}", event_route=kind.route, **facts)
        what = await handler(event) or ROUTED
        if what == FAILED and item.tries + 1 < MOST_TRIES:
            until = now + retry_wait(item.tries + 1)
            await asyncio.to_thread(held_events.wait_again, self._path, item.id, rule="its send failed",
                                    review_at=until, tried=True)
            log.warning(f"⚠️ Gate: {kind.label} passed but its send failed — tried again "
                        f"{human_datetime(until, now)}", tries=item.tries + 1, **facts)
            return "tried again later"
        await asyncio.to_thread(held_events.release, self._path, item.id)
        await self._tell_sender(event, what, verdict.words if what != FAILED else f"its send failed {MOST_TRIES} times")
        return what

    async def _tell_sender(self, event: Event, what: str, words: str) -> None:
        handler = self._settled.get(event.kind)
        if handler is None:
            return
        try:
            await handler(event, what, words)
        except Exception:  # the event is settled: its sender failing to record it never sends it again
            log.error("❌ Gate: the sender of a settled event couldn't record it", event_kind=event.kind,
                      sending_id=event.sending_id, outcome=what, exc_info=True)
