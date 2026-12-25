"""Domain event bus — single bridge between sync domain mutations and async runtime reactions.

Domain modules (``character``, ``conversation_channel``, ``preferences`` …) call
:func:`publish` from whatever thread happens to be writing the change (admin worker
threads, CLI sync code, the event loop itself). The bus owns the asyncio loop
captured at server startup and trampolines every dispatch onto that loop via
``call_soon_threadsafe``, so subscribers run as coroutines on the runtime's own
execution context — never on a worker thread without a loop.

This replaces the ad-hoc ``_*_SUBSCRIBERS`` lists that each domain module used
to maintain. One bus, one bridge, typed events.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_commons import tasks
from hiro_commons.log import Logger

log = Logger.get("DOMAIN.BUS")


# ---------------------------------------------------------------------------
# Event types
# ---------------------------------------------------------------------------


class DomainEventType:
    """String identifiers for domain events. Subscribers filter on these."""

    CHARACTER_CHANGED = "character.changed"
    CHARACTER_PHOTO_CHANGED = "character.photo_changed"
    CHANNEL_CHANGED = "channel.changed"
    PREFERENCES_SAVED = "preferences.saved"
    PROVIDERS_CHANGED = "providers.changed"
    # The family list or its roles changed (Phase 6): extensions are told to read it again.
    PEOPLE_CHANGED = "people.changed"
    # A device was paired or removed: the gateway is told which devices may still connect.
    DEVICES_CHANGED = "devices.changed"
    # An extension said something it keeps changed (its resource.changed, unified communication phase 3): payload
    # {extension, resource, ids}. A hint: whoever keeps a copy reads it again from the extension.
    EXTENSION_RESOURCE_CHANGED = "extension.resource_changed"
    # An app was removed (tools/extension.py): payload {extension_id, name, site_name}. Its LAN names, if it had any,
    # are gone from the claims: the running core stops announcing them and loads the front door again.
    EXTENSION_REMOVED = "extension.removed"
    # The owner added or removed an extra name or an other site (tools/sites.py): payload {name, change}. The running
    # core announces what the tables hold now and loads the front door again.
    SITES_CHANGED = "sites.changed"
    # The scheduler's wake-up list changed (domain/wake_ups.py, Hiro Row 1 - Mind A): the running scheduler reads its
    # earliest time again.
    WAKE_UPS_CHANGED = "wake_ups.changed"
    # An AI profile that warns came close to its daily limit (services/ai_ask/limit_warning.py), said once a day for
    # each limit: payload {profile_id}. The running core tells the owner.
    AI_LIMIT_CLOSE = "ai.limit_close"
    # A part of the core, or a channel's connection, went down or is back (runtime/part_notices.py): the owner's phones
    # read what is wrong with Hiro again.
    PROBLEMS_CHANGED = "problems.changed"


@dataclass(frozen=True)
class DomainEvent:
    """A single workspace-domain mutation ready for fan-out.

    ``workspace_path`` lets multi-workspace subscribers filter by scope.
    ``payload`` carries event-specific data (``character_id``, ``channel_id`` …).
    """

    type: str
    workspace_path: Path
    payload: dict[str, Any]


Handler = Callable[[DomainEvent], Awaitable[None]]


# ---------------------------------------------------------------------------
# Bus
# ---------------------------------------------------------------------------


class DomainEventBus:
    """Process-wide pub-sub for domain events.

    A single instance is created at server startup and exposed via
    :func:`get_domain_event_bus`. ``attach_loop`` is called once we're inside
    the server's event loop; from that point on, ``publish`` is safe from any
    thread and dispatches handlers on the captured loop.
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        # Whether a server loop was ever attached: a command's process never has one, so its drops are no problem
        self._attached_once = False
        self._subs: dict[str, list[Handler]] = defaultdict(list)

    # -- lifecycle --------------------------------------------------------

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the bus to the runtime event loop. Called once from server startup."""
        self._loop = loop
        self._attached_once = True

    def detach_loop(self) -> None:
        """Drop the loop reference (server shutdown). Subsequent publishes warn and drop."""
        self._loop = None

    def reset(self) -> None:
        """Clear subscribers and loop binding — for tests."""
        self._subs.clear()
        self._loop = None
        self._attached_once = False

    # -- subscription -----------------------------------------------------

    def subscribe(self, event_type: str, handler: Handler) -> None:
        if handler not in self._subs[event_type]:
            self._subs[event_type].append(handler)

    def unsubscribe(self, event_type: str, handler: Handler) -> None:
        if handler in self._subs[event_type]:
            self._subs[event_type].remove(handler)

    # -- publish ----------------------------------------------------------

    def publish(self, event: DomainEvent) -> None:
        """Schedule fan-out of ``event`` onto the runtime loop. Thread-safe.

        Safe to call from any thread; handlers always run on the loop.
        Drops with a warning once the server's loop is gone (after ``detach_loop``); in a process that never had one
        (a ``hiro`` command, or before ``attach_loop``) nobody listens, so the drop is a debug line.
        """
        loop = self._loop
        if loop is None or loop.is_closed():
            # A fix: every command run with the core stopped warned of a drop nobody could act on
            say = log.warning if self._attached_once else log.debug
            say(
                "Domain event dropped — no loop attached",
                event_type=event.type,
                workspace=str(event.workspace_path),
            )
            return

        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None

        if current is loop:
            self._dispatch(event)
        else:
            loop.call_soon_threadsafe(self._dispatch, event)

    # -- internal --------------------------------------------------------

    def _dispatch(self, event: DomainEvent) -> None:
        handlers = list(self._subs.get(event.type, ()))
        if not handlers:
            log.debug("Domain event ignored (no subscribers)", event_type=event.type)
            return
        log.debug(
            "Domain event dispatched",
            event_type=event.type,
            subscriber_count=len(handlers),
        )
        for handler in handlers:
            tasks.keep(
                self._run_handler(handler, event),
                name=f"domain-event-{event.type}",
            )

    async def _run_handler(self, handler: Handler, event: DomainEvent) -> None:
        try:
            await handler(event)
        except Exception:
            log.error(
                "❌ Domain event handler failed",
                event_type=event.type,
                handler=getattr(handler, "__qualname__", repr(handler)),
                exc_info=True,
            )


# ---------------------------------------------------------------------------
# Process-wide singleton accessor
# ---------------------------------------------------------------------------


_BUS = DomainEventBus()


def get_domain_event_bus() -> DomainEventBus:
    """Return the process-wide :class:`DomainEventBus` instance."""
    return _BUS
