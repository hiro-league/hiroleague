"""The event hub: the one way in for everything that reaches Hiro (Hiro Row 1 - Mind A, phase 3).

Every event has one shape (:class:`Event`), whatever its kind. A kind is declared once (:class:`EventKind`): its name,
its route, who chooses the moment of its events, and whether it wants the character's wording. The hub finds an
event's declaration by its kind and hands the event to that route. A route is registered by the part that owns it
(the conversation turn by the communication manager), so a new kind or a new route changes no code here.

The hub holds nothing: whoever sends an event keeps it until it is done (a person's message is saved before it gets
here). The sender also opens the event's story before it hands the event in (a person's message: its own story, as
the inbound pipeline's ``hub.route`` hop), and the hub's line joins it.

A person's message is the one kind today; its route is today's conversation turn, which keeps its flow.

    hub = EventHub(KINDS)
    hub.route(CONVERSATION_TURN, start_turn)
    await hub.receive(PERSON_MESSAGE.event(for_person=..., sending_id=..., carries={...}))
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from hiro_commons.log import Logger

log = Logger.get("HUB")

# Who chose an event's moment: the person (they wrote, or set the time) or Hiro (it decided to speak)
CHOSEN_BY_PERSON = "person"
CHOSEN_BY_HIRO = "hiro"
_CHOSEN_BY = (CHOSEN_BY_PERSON, CHOSEN_BY_HIRO)

# The routes an event can take
CONVERSATION_TURN = "conversation turn"

Route = Callable[["Event"], Awaitable[None]]


@dataclass(frozen=True)
class Event:
    """One thing that reached Hiro. The gate's rules read its facts (who chose the moment, how pressing it is, when it
    loses its value); its route reads what it carries."""

    kind: str
    for_person: str
    chosen_by: str
    sending_id: str
    carries: Mapping[str, Any] = field(default_factory=dict)
    pressing: str | None = None
    loses_value_at: datetime | None = None
    wants_wording: bool = False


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
              pressing: str | None = None, loses_value_at: datetime | None = None) -> Event:
        """An event of this kind, with the facts its declaration gives."""
        return Event(kind=self.name, for_person=for_person, chosen_by=self.chosen_by, sending_id=sending_id,
                     carries=dict(carries or {}), pressing=pressing, loses_value_at=loses_value_at,
                     wants_wording=self.wording)


# A person's message: they chose its moment, and Hiro replies in a conversation turn (no wording is asked for)
PERSON_MESSAGE = EventKind("person_message", "a person's message", CONVERSATION_TURN, CHOSEN_BY_PERSON, wording=False)

KINDS = (PERSON_MESSAGE,)


class EventNotRouted(RuntimeError):
    """An event the hub could not hand to a route: its kind or its route was never declared. A bug in the code that
    sent it, never something a person did."""


class EventHub:
    """Receives every event in one shape and hands it to its kind's route."""

    def __init__(self, kinds: tuple[EventKind, ...] = KINDS) -> None:
        names = [k.name for k in kinds]
        if len(set(names)) != len(names):
            raise ValueError(f"A kind of event is declared once: {names}")
        self._kinds = {k.name: k for k in kinds}
        self._routes: dict[str, Route] = {}

    def route(self, name: str, handler: Route) -> None:
        """Register the route ``name``: the part that owns it calls this once, at start."""
        if name in self._routes:
            raise ValueError(f"The route {name!r} is registered already")
        self._routes[name] = handler

    async def receive(self, event: Event) -> None:
        """Hand ``event`` to its route. Raises :class:`EventNotRouted` when its kind or route is unknown (logged here
        as an error: the sender keeps the event)."""
        kind = self._kinds.get(event.kind)
        handler = self._routes.get(kind.route) if kind is not None else None
        if kind is None or handler is None:
            why = "its kind was never declared" if kind is None else f"no part runs the route {kind.route!r}"
            log.error(f"❌ Hub: an event could not be routed — {why}", event_kind=event.kind,
                      sending_id=event.sending_id)
            raise EventNotRouted(f"{event.kind}: {why}")
        # The line joins the story the sender opened for the event (a chat message's own), so it opens none itself
        log.info(f"🔀 Hub: {kind.label} routed to a {kind.route}",
                 event_kind=kind.name, event_route=kind.route, chosen_by=event.chosen_by,
                 for_person=event.for_person, sending_id=event.sending_id)
        await handler(event)
