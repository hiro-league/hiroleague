"""Emits ``resource.changed`` hints on workspace-domain mutations — the one sender, for the phones and the apps.

Subscribes to the :mod:`hirocli.domain.events` bus and translates typed domain
events into debounced fan-out of ``resource.changed`` to whoever reads each
resource (resource_registry.py): the connected devices, or the connected apps
(unified communication, phase 4: their copies of the family and the AI and voice
profiles). One shape for both: {resource, reason, resource_sync_version}. The
bus owns the asyncio loop and the thread-safety story; this class only deals
with the runtime loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import EVENT_TYPE_RESOURCE_CHANGED
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger

from ..domain.events import (
    DomainEvent,
    DomainEventType,
    DomainEventBus,
    get_domain_event_bus,
)
from .device_targeting import DeviceTargeting
from .envelope_factory import EnvelopeFactory
from .resource_registry import READ_BY_APPS, ResourceRegistry
from .resource_versioning import ResourceVersionStore

if TYPE_CHECKING:
    from .extension_manager import ExtensionManager

EmitOutbound = Callable[..., Awaitable[None]]

log = Logger.get("RESOURCE.CHANGED")


# Map domain event types to the legacy "signal" identifiers consumed by
# ``ResourceRegistry``. Keeping the registry's vocabulary stable means the
# device-side resource list does not have to change in lockstep with bus
# refactors.
_EVENT_TO_SIGNAL: dict[str, str] = {
    DomainEventType.PREFERENCES_SAVED: "preferences_saved",
    DomainEventType.CHARACTER_CHANGED: "character_changed",
    DomainEventType.CHARACTER_PHOTO_CHANGED: "character_photo_changed",
    DomainEventType.CHANNEL_CHANGED: "channel_changed",
    DomainEventType.PEOPLE_CHANGED: "people_changed",
    DomainEventType.PROVIDERS_CHANGED: "providers_changed",
    DomainEventType.AI_LIMIT_CLOSE: "ai_limit_close",
    DomainEventType.PROBLEMS_CHANGED: "problems_changed",
}


class ResourceChangeBroadcaster:
    """Debounced publisher for ``resource.changed`` envelopes."""

    DEBOUNCE_SECONDS: float = 0.1

    def __init__(
        self,
        workspace_path: Path,
        emit_outbound: EmitOutbound,
        *,
        version_store: ResourceVersionStore,
        registry: ResourceRegistry | None = None,
        targeting: DeviceTargeting | None = None,
        bus: DomainEventBus | None = None,
    ) -> None:
        self._workspace_path = workspace_path
        self._emit_outbound = emit_outbound
        self._version_store = version_store
        self._registry = registry or ResourceRegistry()
        # The server hands in the one on its context, which the outbound pipeline shares
        self._targeting = targeting or DeviceTargeting(workspace_path)
        self._bus = bus or get_domain_event_bus()
        # Permissions phase 3: the chat users whose conversations changed since a resource's last hint (or None: a
        # change about no one conversation), so the hint reaches only their devices
        self._changed_users: dict[str, set[int] | None] = {}
        # Ground B phase 11: the people a note to the apps is about (a person removed, signed out): the note carries
        # them, so an app checks its sessions of theirs (the kit asks sign_in.held)
        self._changed_people: dict[str, set[str]] = {}
        self._extensions: ExtensionManager | None = None
        self._debounce_tasks: dict[str, asyncio.Task[None]] = {}

    def start(self) -> None:
        for event_type in _EVENT_TO_SIGNAL:
            self._bus.subscribe(event_type, self._on_domain_event)

    def close(self) -> None:
        for task in list(self._debounce_tasks.values()):
            if not task.done():
                task.cancel()
        self._debounce_tasks.clear()
        for event_type in _EVENT_TO_SIGNAL:
            self._bus.unsubscribe(event_type, self._on_domain_event)

    async def handle_device_connected(self, device_id: str) -> None:
        self._targeting.connected(device_id)

    async def handle_device_disconnected(self, device_id: str) -> None:
        self._targeting.disconnected(device_id)

    async def clear_connected_devices(self) -> None:
        self._targeting.clear()

    def set_extension_manager(self, extensions: ExtensionManager) -> None:
        """The apps' readers: built after the broadcaster (server_process)."""
        self._extensions = extensions

    def _same_workspace(self, path: Path) -> bool:
        try:
            return path.resolve() == self._workspace_path.resolve()
        except OSError:
            return False

    async def _on_domain_event(self, event: DomainEvent) -> None:
        if not self._same_workspace(event.workspace_path):
            return
        signal = _EVENT_TO_SIGNAL.get(event.type)
        if signal is None:
            return
        log.info("Domain signal received", event_type=event.type, signal=signal)
        self._schedule_for_signal(signal, event.payload or {})

    def _schedule_for_signal(self, signal: str, payload: dict[str, Any] | None = None) -> None:
        resources = list(self._registry.resources_for_signal(signal))
        if not resources:
            log.debug("Signal ignored (no resources)", signal=signal)
            return
        user_id = (payload or {}).get("user_id")
        person_id = (payload or {}).get("person_id")
        # Per-resource emission already logs ``⬆️ Resource hints sent``; no need
        # to also log "marked dirty" between signal-received and flush.
        for resource in resources:
            if isinstance(user_id, int) and self._changed_users.get(resource, set()) is not None:
                self._changed_users.setdefault(resource, set()).add(user_id)  # type: ignore[union-attr]
            else:
                self._changed_users[resource] = None  # a change about everyone's: every device
            if isinstance(person_id, str) and person_id:
                self._changed_people.setdefault(resource, set()).add(person_id)
            self._schedule_emit(resource, signal)

    def _schedule_emit(self, resource: str, reason: str) -> None:
        # Subscribers always run on the bus's attached loop, so this is safe.
        loop = asyncio.get_running_loop()

        old = self._debounce_tasks.pop(resource, None)
        if old is not None and not old.done():
            # Cancel prior wake-up; typical debounce. If cancellation races with a task
            # already inside `_flush`, the old task is discarded — acceptable because the
            # next scheduled emit uses a fresh bump + reason after the sleep.
            old.cancel()
            log.debug(
                f"Debounce coalesced — resource:{resource}",
                reason=reason,
            )

        task = loop.create_task(
            self._debounced_emit(resource, reason),
            name=f"resource-changed-{resource}",
        )
        self._debounce_tasks[resource] = task

    async def _debounced_emit(self, resource: str, reason: str) -> None:
        try:
            await asyncio.sleep(self.DEBOUNCE_SECONDS)
            await self._flush(resource, reason)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error(
                f"❌ Resource hint failed — resource:{resource}",
                reason=reason,
                error=str(exc),
                exc_info=True,
            )
        finally:
            existing = self._debounce_tasks.get(resource)
            if existing is asyncio.current_task():
                self._debounce_tasks.pop(resource, None)

    async def _flush(self, resource: str, reason: str) -> None:
        if self._registry.read_by(resource) == READ_BY_APPS:
            await self._flush_to_apps(resource, reason)
            return
        users = self._changed_users.pop(resource, None)
        if users is None:
            recipients = self._targeting.all_connected()
        else:
            # Off the loop: whose each conversation is reads the databases
            recipients = await asyncio.to_thread(
                lambda: sorted({d for uid in users for d in self._targeting.for_chat_user(uid)})
            )
        if not recipients:
            log.debug(
                f"Hint skipped (no devices) — resource:{resource}",
                reason=reason,
            )
            return

        sync_version = self._version_store.bump(resource)
        data: dict[str, Any] = {
            "resource": resource,
            "reason": reason,
            "resource_sync_version": sync_version,
            # TODO(ids/scope): add optional ``ids`` + ``scope`` when selective invalidation
            # and per-user targeting are wired (see docs/resource-sync.md §4).
        }

        for device_id in recipients:
            await self._emit_outbound(
                EnvelopeFactory.resource_changed_event(
                    channel=MANDATORY_CHANNEL_NAME,
                    recipient_id=device_id,
                    data=data,
                )
            )

        log.info(
            "⬆️ Resource hints sent — device nodes · event:resource.changed",
            resource=resource,
            reason=reason,
            sync_version=sync_version,
            device_count=len(recipients),
        )

    async def _flush_to_apps(self, resource: str, reason: str) -> None:
        """The same note, to every connected app (each keeps its copy: the backend kit's link follows it)."""
        extensions = self._extensions
        live = extensions.snapshot() if extensions is not None else {}
        if not live:
            log.debug(f"Hint skipped (no apps) — resource:{resource}", reason=reason)
            return
        data: dict[str, Any] = {"resource": resource, "reason": reason,
                                "resource_sync_version": self._version_store.bump(resource)}
        people = sorted(self._changed_people.pop(resource, set()))
        if people:  # whom the change is about: one person_id, or several since the last note
            data["person_ids"] = people
            if len(people) == 1:
                data["person_id"] = people[0]
        told = [
            str(app.get("name") or extension_id)
            for extension_id, app in live.items()
            if await extensions.send_event(extension_id, EVENT_TYPE_RESOURCE_CHANGED, data)  # type: ignore[union-attr]
        ]
        log.info(f"⬆️ Resource hints sent — {', '.join(told) or 'no app'} · {resource}", reason=reason,
                 sync_version=data["resource_sync_version"])
