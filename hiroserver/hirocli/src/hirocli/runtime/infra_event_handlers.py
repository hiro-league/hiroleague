"""Infrastructure-level channel event handlers.

Handles pairing requests, gateway connectivity tracking, and other infrastructure
concerns: events a channel plugin sends as itself, registered in the extension
manager's one event registry (open to channel plugins only).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from hiro_commons.attestation import create_device_attestation
from hiro_commons.log import Logger

from hirocli.constants import DEVICE_ID_PREFIX, DEVICE_ID_SUFFIX_LENGTH
from hirocli.domain.config import gateway_connected, gateway_disconnected
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME, MAX_WRONG_PAIRING_CODES
from hirocli.domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from hirocli.domain.extensions import KIND_CHANNEL
from hirocli.domain.pairing import (
    ApprovedDevice,
    PairingSession,
    clear_pairing_session,
    load_pairing_session,
    upsert_approved_device,
)

if TYPE_CHECKING:
    from hirocli.runtime.extension_manager import ExtensionManager
    from hirocli.runtime.resource_change_broadcaster import ResourceChangeBroadcaster
    from hirocli.runtime.server_context import ServerContext

log = Logger.get("INFRA")

_CHANNELS_ONLY: frozenset[str] = frozenset({KIND_CHANNEL})


class InfraEventHandlers:
    """Handles infrastructure channel events: pairing, gateway connectivity."""

    def __init__(self, ctx: ServerContext) -> None:
        self._ctx = ctx
        self._extensions: ExtensionManager | None = None
        self._resource_change_broadcaster: ResourceChangeBroadcaster | None = None
        # Wrong tries at the current device pairing code: (the code's created_at, count). A new code starts at 0.
        self._wrong_codes: tuple[datetime, int] | None = None
        # One pairing try at a time: each try runs in its own task and reads the code in a thread, so tries sent at
        # once each saw the code alive and counted from the same place, getting far more than five guesses, and two
        # right ones could both pair (Ground B phase 2). Under the lock, reading, comparing, counting and pairing or
        # clearing are one step.
        self._pairing = asyncio.Lock()

    def set_extension_manager(self, manager: ExtensionManager) -> None:
        self._extensions = manager
        # A device paired or removed (the admin, the CLI): the gateway hears the new list at once.
        get_domain_event_bus().subscribe(DomainEventType.DEVICES_CHANGED, self._on_devices_changed)
        # A person or a role changed: a chat channel hears again who may talk (Permissions phase 3)
        get_domain_event_bus().subscribe(DomainEventType.PEOPLE_CHANGED, self._on_people_changed)
        # An app removed (the admin, the CLI through /invoke): its connection closes now, so it can't claim its name or
        # set its picks again before it is refused at its next sign-in.
        get_domain_event_bus().subscribe(DomainEventType.EXTENSION_REMOVED, self._on_extension_removed)

    async def _on_extension_removed(self, event: DomainEvent) -> None:
        if event.workspace_path != self._ctx.workspace_path or self._extensions is None:
            return
        await self._extensions.disconnect(str(event.payload.get("extension_id") or ""))

    async def _on_people_changed(self, event: DomainEvent) -> None:
        if event.workspace_path != self._ctx.workspace_path or self._extensions is None:
            return
        for name in self._extensions.get_connected_channels():
            if name != MANDATORY_CHANNEL_NAME:
                await self._extensions.push_config(name)

    async def _on_devices_changed(self, event: DomainEvent) -> None:
        if event.workspace_path == self._ctx.workspace_path:
            await self._ctx.device_passes.reload()
            await self.send_allowed_devices()

    async def send_allowed_devices(self) -> None:
        """Tell the gateway, through the devices channel, which devices may connect: it refuses and cuts off the rest,
        so a device removed in the admin stops at once instead of when its 30-day pass runs out."""
        if self._extensions is None:
            return
        ids = await self._ctx.device_passes.live_ids()
        await self._extensions.send_event_to_channel(
            MANDATORY_CHANNEL_NAME, "allowed_devices", {"device_ids": ids},
        )

    def set_resource_change_broadcaster(self, broadcaster: ResourceChangeBroadcaster) -> None:
        self._resource_change_broadcaster = broadcaster

    def register_all(self, manager: ExtensionManager) -> None:
        # The gateway's events come through the devices channel only: another channel plugin could otherwise keep
        # any device's pass alive, show it connected, or try pairing codes (Ground B phase 2).
        for event_type, handler in (
            ("pairing_request", self.handle_pairing_request),
            ("gateway_connected", self.handle_gateway_connected),
            ("gateway_disconnected", self.handle_gateway_disconnected),
            ("device_connected", self.handle_device_connected),
            ("device_disconnected", self.handle_device_disconnected),
            ("device_connections", self.handle_device_connections),
        ):
            manager.register_event_handler(event_type, partial(self._from_the_gateway, handler), _CHANNELS_ONLY)
        # §5.4 — channels surface pairing (QR/token) + connection status generically;
        # cache the latest per channel on the shared ctx for the admin routes to read.
        manager.register_event_handler("channel.pairing", self.handle_channel_pairing, _CHANNELS_ONLY)
        manager.register_event_handler("channel.status", self.handle_channel_status, _CHANNELS_ONLY)

    async def _from_the_gateway(
        self, handler: Callable[[str, str, dict[str, Any]], Awaitable[None]], extension_id: str, event: str,
        data: dict[str, Any],
    ) -> None:
        """Runs a gateway event's handler when the devices channel sent it; refuses it from any other."""
        sender = self._channel_name(extension_id)
        if sender != MANDATORY_CHANNEL_NAME:
            log.warning(f"⚠️ Gateway event refused — {sender or extension_id} isn't the devices channel", event_type=event)
            return
        await handler(extension_id, event, data)

    def _channel_name(self, extension_id: str) -> str:
        """The name of the channel plugin that sent the event (the manager knows who signed in)."""
        return self._extensions.name_of(extension_id) if self._extensions is not None else ""

    async def handle_channel_pairing(self, extension_id: str, _event: str, data: dict[str, Any]) -> None:
        channel = self._channel_name(extension_id)
        # QR channels push the pairing code here; token/oauth channels omit it (the
        # code is user-entered, not server-issued).
        code = str(data.get("qr") or data.get("code") or "")
        if not channel or not code:
            return
        st = self._ctx.channel_status.setdefault(channel, {})
        st["qr"] = code
        st["qr_at"] = datetime.now(UTC).isoformat()
        st["pairing_kind"] = str(data.get("kind") or "qr")

    async def handle_channel_status(self, extension_id: str, _event: str, data: dict[str, Any]) -> None:
        channel = self._channel_name(extension_id)
        if not channel:
            return
        state = str(data.get("state") or "")
        st = self._ctx.channel_status.setdefault(channel, {})
        st["state"] = state
        st["state_at"] = datetime.now(UTC).isoformat()
        account = data.get("account")
        if account:
            st["account"] = str(account)
        # Keep any diagnostic detail the plugin attached (reason/code/expire/message
        # for logged_out/banned/error, backoff for reconnecting) so the admin UI can
        # explain a terminal state instead of showing a bare status word.
        detail = {k: v for k, v in data.items() if k not in ("state", "account", "channel")}
        st["detail"] = detail
        self._ctx.channel_links.status(channel, state, detail)
        # Once linked, the QR is stale — drop it so the UI stops showing it.
        if state in ("connected", "paired"):
            st.pop("qr", None)
        # Its outside service is back (a WhatsApp client online again): the replies that wait for it go now (Ground B,
        # phase 6), as at a sign-in
        if state == "connected" and self._extensions is not None:
            self._extensions.channel_ready(channel)

    async def handle_pairing_request(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        if self._extensions is None:
            return
        request_id = data.get("request_id")
        pairing_code = data.get("pairing_code")
        device_public_key = data.get("device_public_key")
        device_name_raw = data.get("device_name")
        device_name = device_name_raw if isinstance(device_name_raw, str) and device_name_raw else None

        if not isinstance(request_id, str) or not request_id:
            return
        if not isinstance(pairing_code, str) or not pairing_code:
            await self._extensions.send_event_to_channel(
                "devices", "pairing_response",
                {"request_id": request_id, "status": "rejected", "reason": "invalid_pairing_code"},
            )
            return
        if not isinstance(device_public_key, str) or not device_public_key:
            await self._extensions.send_event_to_channel(
                "devices", "pairing_response",
                {"request_id": request_id, "status": "rejected", "reason": "invalid_device_public_key"},
            )
            return

        async with self._pairing:
            await self._check_code_and_pair(request_id, pairing_code, device_public_key, device_name)

    async def _check_code_and_pair(
        self, request_id: str, pairing_code: str, device_public_key: str, device_name: str | None
    ) -> None:
        """Check a try against the live code and pair the device, as one step (under ``self._pairing``)."""
        if self._extensions is None:
            return
        workspace = self._ctx.workspace_path
        session = await asyncio.to_thread(load_pairing_session, workspace)
        if session is None:
            await self._extensions.send_event_to_channel(
                "devices", "pairing_response",
                {"request_id": request_id, "status": "rejected", "reason": "no_active_pairing_session"},
            )
            return

        if (not session.is_valid()) or not hmac.compare_digest(session.code.encode(), pairing_code.encode()):
            await self._count_wrong_code(session)
            await self._extensions.send_event_to_channel(
                "devices", "pairing_response",
                {"request_id": request_id, "status": "rejected", "reason": "pairing_code_invalid_or_expired"},
            )
            return

        device_id = f"{DEVICE_ID_PREFIX}{uuid.uuid4().hex[:DEVICE_ID_SUFFIX_LENGTH]}"
        attestation = create_device_attestation(
            self._ctx.desktop_private_key,
            device_id=device_id,
            device_public_key_b64=device_public_key,
            expires_days=self._ctx.config.attestation_expires_days,
        )
        blob = json.loads(attestation["blob"])
        expires_at_raw = blob.get("expires_at")
        expires_at = None
        if isinstance(expires_at_raw, str):
            try:
                expires_at = datetime.fromisoformat(
                    expires_at_raw.replace("Z", "+00:00")
                ).astimezone(UTC)
            except Exception as exc:
                log.debug("Could not read the attestation's expiry — the device is stored without one", error=str(exc))
                expires_at = None

        # In a thread: the database write would hold up the core's loop (Ground B phase 2)
        await asyncio.to_thread(
            upsert_approved_device,
            self._ctx.workspace_path,
            ApprovedDevice(
                device_id=device_id,
                device_public_key=device_public_key,
                paired_at=datetime.now(UTC),
                expires_at=expires_at,
                metadata={"source": "gateway_pairing"},
                device_name=device_name,
                # Permissions phase 3: the device is the person's the code was made for
                person_id=session.person_id,
            ),
        )
        await asyncio.to_thread(clear_pairing_session, workspace)
        self._wrong_codes = None
        # The gateway must list the new device before the device signs in with its pass, a moment after this answer:
        # the passes are read again first, not left to the devices-changed event that comes after.
        await self._ctx.device_passes.reload()
        await self.send_allowed_devices()
        await self._extensions.send_event_to_channel(
            "devices", "pairing_response",
            {
                "request_id": request_id,
                "status": "approved",
                "device_id": device_id,
                "attestation": attestation,
            },
        )

    async def _count_wrong_code(self, session: PairingSession) -> None:
        """A wrong try at a live code: after ``MAX_WRONG_PAIRING_CODES`` of them the code dies, as an app's does
        (``ExtensionManager``), so the 6-digit code can't be guessed in its 5 minutes. The person asks for a new one."""
        if not session.is_valid():
            return  # an expired code is dead already
        tries = self._wrong_codes[1] if self._wrong_codes and self._wrong_codes[0] == session.created_at else 0
        tries += 1
        self._wrong_codes = (session.created_at, tries)
        if tries >= MAX_WRONG_PAIRING_CODES:
            await asyncio.to_thread(clear_pairing_session, self._ctx.workspace_path)
            self._wrong_codes = None
            log.warning(f"⚠️ Too many wrong device pairing codes — the code was dropped after {tries} tries")

    async def handle_gateway_connected(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        gateway_url = str(data.get("gateway_url") or self._ctx.config.gateway_url)
        self._ctx.state_file.change(gateway_connected(gateway_url))  # its one writer, off the loop
        await self.send_allowed_devices()

    async def handle_gateway_disconnected(self, _extension_id: str, _event: str, _data: dict[str, Any]) -> None:
        self._ctx.state_file.change(gateway_disconnected)
        self._ctx.device_links.clear()
        if self._resource_change_broadcaster is not None:
            await self._resource_change_broadcaster.clear_connected_devices()
            log.fineinfo("🔌 Recipients cleared — HiroServer · gateway:down")

    async def handle_device_connected(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            return
        # A device that connects keeps its pass (Ground B phase 2, Q3)
        self._ctx.device_passes.seen(device_id)
        links = self._keep_links(device_id, data, default_connections=1)
        # Which app it runs, as it said at sign-in (Ground B phase 3): before, the core never knew
        log.info(
            f"📱 Device connected — {data.get('device_name') or device_id} · app {links['app_version'] or 'unknown'}",
            device_id=device_id, app_version=links["app_version"],
        )
        # What waits for the device app goes now (Ground B, phase 10): the app keeps a message by its id, so the
        # person's other devices take a second copy as the same message
        outbox = getattr(self._ctx, "outbox", None)
        if outbox is not None:
            outbox.signed_in(MANDATORY_CHANNEL_NAME)
        if self._resource_change_broadcaster is not None:
            await self._resource_change_broadcaster.handle_device_connected(device_id)
            log.fineinfo(
                f"🔌 Recipient added — {device_id} · transport:device-up",
                device_id=device_id,
            )

    async def handle_device_disconnected(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            return
        self._ctx.device_links.pop(device_id, None)
        if self._resource_change_broadcaster is not None:
            await self._resource_change_broadcaster.handle_device_disconnected(device_id)
            log.fineinfo(
                f"🔌 Recipient removed — {device_id} · transport:device-down",
                device_id=device_id,
            )

    async def handle_device_connections(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        """A device's connections changed while it stays connected (another joined or left). Two web tabs share one
        device and one address; connections from two addresses mean a copy of the device's key may be in use
        elsewhere: said as a warning, and shown on the Devices page (Ground B phase 2). Before, the gateway let the
        copy in with only an info line of its own."""
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            return
        links = self._keep_links(device_id, data, default_connections=1)
        if len(links["addresses"]) > 1:
            log.warning(
                f"⚠️ Device connected from {len(links['addresses'])} places at once — a copy of its key may be in use",
                device_id=device_id,
                connections=links["connections"],
                addresses=", ".join(links["addresses"]),
            )
        else:
            log.fineinfo("Device connections changed", device_id=device_id, connections=links["connections"])

    def _keep_links(self, device_id: str, data: dict[str, Any], *, default_connections: int) -> dict[str, Any]:
        """Keep what the gateway says of a device's connections, for the Devices page, and the app version it said at
        sign-in (kept from before when this event doesn't carry it)."""
        connections = data.get("connections")
        addresses = data.get("addresses")
        app_version = data.get("app_version")
        links = {
            "connections": connections if isinstance(connections, int) else default_connections,
            "addresses": sorted({str(a) for a in addresses}) if isinstance(addresses, list) else [],
            "app_version": app_version if isinstance(app_version, str) and app_version
            else self._ctx.device_links.get(device_id, {}).get("app_version"),
        }
        self._ctx.device_links[device_id] = links
        return links
