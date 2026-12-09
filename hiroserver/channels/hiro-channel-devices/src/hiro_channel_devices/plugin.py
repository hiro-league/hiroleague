"""Devices channel plugin.

Owns the gateway WebSocket connection and translates between:
  - gateway relay envelope: {target_device_id?, sender_device_id?, payload}
  - UnifiedMessage (hiro-channel-sdk model)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import websockets
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from hiro_commons.keys import load_private_key_pem
from hiro_commons.signing import sign_nonce
from websockets.exceptions import ConnectionClosed
from hiro_commons.log import Logger, log_scope

from hiro_channel_sdk import ChannelInfo, ChannelPlugin, UnifiedMessage, message_story, unified_message_log_scope
from hiro_channel_sdk.base import ChannelNotSent, ChannelRefused
from hiro_channel_sdk.constants import (
    AUTH_ROLE_DESKTOP,
    GATEWAY_MAX_MESSAGE_BYTES,
    MESSAGE_TYPE_STREAM,
    RECONNECT_BACKOFF_BASE,
    RECONNECT_BACKOFF_MAX,
)
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.constants.network import DEFAULT_GATEWAY_PORT
from hiro_commons.constants.timing import DEFAULT_PING_INTERVAL_SECONDS

from . import __version__

log = Logger.get("DEVICES")

BACKOFF_BASE = RECONNECT_BACKOFF_BASE
BACKOFF_MAX = RECONNECT_BACKOFF_MAX
AUTH_TIMEOUT_SECONDS = 15.0
# The core starts its own gateway (a fresh process) beside this channel, in no order: until it listens, a connect is
# refused. That is the start, not a fault, for this long after the channel starts and until it first connects.
GATEWAY_STARTUP_GRACE_SECONDS = 30.0


def gateway_still_starting(exc: BaseException, *, connected_once: bool, since_start_s: float) -> bool:
    """A refused connect before the gateway ever answered, early on: the gateway is still starting."""
    return (
        not connected_once
        and isinstance(exc, ConnectionRefusedError)
        and since_start_s < GATEWAY_STARTUP_GRACE_SECONDS
    )


def _default_master_key_path() -> Path:
    return Path.home() / ".hiro" / "master_key.pem"


class DevicesChannel(ChannelPlugin):
    @property
    def info(self) -> ChannelInfo:
        return ChannelInfo(
            name=MANDATORY_CHANNEL_NAME,
            version=__version__,
            description="Bridges gateway-connected devices to UnifiedMessage.",
        )

    def __init__(self) -> None:
        self._gateway_url: str = f"ws://localhost:{DEFAULT_GATEWAY_PORT}"
        self._device_id: str = ""
        self._ping_interval: float = DEFAULT_PING_INTERVAL_SECONDS
        self._master_key_path: Path = _default_master_key_path()
        self._master_private_key: Ed25519PrivateKey | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._gateway_ws: websockets.WebSocketClientProtocol | None = None
        self._connected_once = False  # signed in to the gateway at least once: a refusal after is a real outage

    async def on_configure(self, config: dict) -> None:
        self._gateway_url = str(config.get("gateway_url", self._gateway_url))
        self._device_id = str(config.get("device_id", self._device_id))
        self._ping_interval = float(config.get("ping_interval", self._ping_interval))
        self._master_key_path = Path(
            str(config.get("master_key_path", str(self._master_key_path)))
        )
        log.info(
            "⚙️ Devices channel configured",
            gateway=self._gateway_url,
            device_id=self._device_id,
            master_key=str(self._master_key_path),
        )

    async def on_start(self) -> None:
        if not self._device_id:
            raise RuntimeError("devices channel requires config.device_id")
        if not self._master_key_path.exists():
            raise RuntimeError(
                f"devices channel requires master key file: {self._master_key_path}"
            )
        self._master_private_key = load_private_key_pem(self._master_key_path.read_bytes())
        if self._runner_task is None:
            self._runner_task = asyncio.create_task(self._run_gateway_loop())

    async def on_stop(self) -> None:
        if self._runner_task is not None:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass
            self._runner_task = None
        if self._gateway_ws is not None:
            try:
                await self._gateway_ws.close()
            except Exception as exc:
                log.debug("Could not close the gateway socket on stop — already gone", error=str(exc))
            self._gateway_ws = None

    async def send(self, message: UnifiedMessage) -> None:
        """UnifiedMessage -> gateway envelope."""
        if self._gateway_ws is None:
            log.warning("⚠️ Gateway not connected — dropping outbound message")
            return
        await self._forward(message, self._gateway_ws)

    async def deliver(self, message: UnifiedMessage) -> None:
        """A reply the core hands over as a call (Ground B, phase 6): answered taken once the gateway took the frame.
        The gateway away, or its connection closing, is "not sent now": the core sends it again at the next sign-in."""
        ws = self._gateway_ws
        if ws is None:
            raise ChannelNotSent("the gateway isn't connected")
        try:
            forwarded = await self._forward(message, ws)
        except ConnectionClosed as exc:
            raise ChannelNotSent("the gateway's connection closed") from exc
        if not forwarded:
            raise ChannelRefused("too big for the gateway")

    async def _forward(self, message: UnifiedMessage, ws: websockets.WebSocketClientProtocol) -> bool:
        """One frame to the gateway; False when it is too big to send (logged)."""
        _sd, _smid, _smeth, _stpv, _stcl, _stsub = unified_message_log_scope(message, direction="outbound")
        is_stream = message.message_type == MESSAGE_TYPE_STREAM
        # Forwarding is a timed step of the message's story; the frame carries it on to the gateway.
        with message_story.hop("devices.send", message.routing.metadata, _smid, area="DEVICES",
                               level=logging.DEBUG if is_stream else logging.INFO), log_scope(
            device_id=_sd,
            msg_id=_smid,
            method=_smeth,
            text_preview=_stpv,
            traffic_class=_stcl,
            traffic_subclass=_stsub,
        ):
            out: dict = {
                "payload": message.model_dump(mode="json"),
            }
            if message.routing.recipient_id:
                out["target_device_id"] = message.routing.recipient_id
            # Stream frames are per-chunk noise; demote to fineinfo (same as OutboundPipeline).
            _fwd_log = log.fineinfo if is_stream else log.info
            text = json.dumps(out)  # ASCII (json's default), so its length is its size in bytes
            if len(text) > GATEWAY_MAX_MESSAGE_BYTES:
                # The gateway closes a connection that sends a frame past its limit: this one link carries every
                # phone's messages, so a frame too big is dropped here instead (Ground B phase 2).
                log.warning(
                    "⚠️ Message too big for the gateway — not sent",
                    size_mb=round(len(text) / 1_048_576, 1), limit_mb=GATEWAY_MAX_MESSAGE_BYTES // 1_048_576,
                )
                return False
            _fwd_log(
                "📤 Forwarding message to gateway",
                items=len(message.content),
            )
            await ws.send(text)
            return True

    async def _run_gateway_loop(self) -> None:
        backoff = BACKOFF_BASE
        url = self._gateway_url
        started = time.monotonic()
        said_waiting = False

        while True:
            try:
                connected = await self._run_gateway_connection(url)
                if connected:
                    # A connection that worked starts the waits over: before, one early failure left every later
                    # drop waiting the longest delay.
                    backoff = BACKOFF_BASE
                log.warning("🔁 Gateway disconnected, reconnecting", delay=f"{backoff:.0f}s")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # A first connect that races the core's own gateway starting (lab, Debian 13: refused at the
                # server's start) logged a warning for a normal start. It waits, said once at INFO; a refusal after
                # the gateway answered once, or past the grace, and any other error stay warnings.
                if gateway_still_starting(
                    exc, connected_once=self._connected_once, since_start_s=time.monotonic() - started
                ):
                    if not said_waiting:
                        log.info("⏳ Gateway not listening yet, waiting for it to start", url=url)
                        said_waiting = True
                    else:
                        log.debug("Gateway still starting", delay=f"{backoff:.0f}s")
                else:
                    log.warning("⚠️ Gateway error, reconnecting", error=str(exc), delay=f"{backoff:.0f}s")

            await self.emit_event(
                "gateway_disconnected",
                {"gateway_url": self._gateway_url, "device_id": self._device_id},
            )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_MAX)

    async def _run_gateway_connection(self, url: str) -> bool:
        """One connection to the gateway; True when it signed in (and later ended)."""
        log.info("🔌 Connecting to gateway", url=url)
        async with websockets.connect(url, ping_interval=self._ping_interval, max_size=GATEWAY_MAX_MESSAGE_BYTES) as ws:
            await self._authenticate_with_gateway(ws)
            self._connected_once = True
            self._gateway_ws = ws
            await self.emit_event(
                "gateway_connected",
                {"gateway_url": self._gateway_url, "device_id": self._device_id},
            )
            log.info("✅ Connected to gateway", device_id=self._device_id)

            try:
                async for raw in ws:
                    await self._handle_gateway_message(str(raw))
            except ConnectionClosed:
                pass
            finally:
                self._gateway_ws = None
        return True

    async def _authenticate_with_gateway(
        self, ws: websockets.WebSocketClientProtocol
    ) -> None:
        key = self._master_private_key
        if key is None:
            raise RuntimeError("master private key is not loaded")

        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=AUTH_TIMEOUT_SECONDS)
        except asyncio.TimeoutError as exc:
            raise RuntimeError("gateway auth challenge timeout") from exc

        try:
            challenge = json.loads(str(raw))
        except json.JSONDecodeError as exc:
            raise RuntimeError("gateway auth challenge is not JSON") from exc

        if challenge.get("type") != "auth_challenge":
            raise RuntimeError(f"unexpected first frame from gateway: {challenge}")
        nonce = challenge.get("nonce")
        if not isinstance(nonce, str) or not nonce:
            raise RuntimeError("gateway challenge missing nonce")

        auth_response = {
            "type": "auth_response",
            "auth_mode": AUTH_ROLE_DESKTOP,
            "device_id": self._device_id,
            "nonce_signature": sign_nonce(key, nonce),
        }
        await ws.send(json.dumps(auth_response))

        try:
            auth_ack_raw = await asyncio.wait_for(ws.recv(), timeout=AUTH_TIMEOUT_SECONDS)
        except asyncio.TimeoutError as exc:
            raise RuntimeError("gateway auth ack timeout") from exc

        try:
            auth_ack = json.loads(str(auth_ack_raw))
        except json.JSONDecodeError as exc:
            raise RuntimeError("gateway auth ack is not JSON") from exc

        if auth_ack.get("type") != "auth_ok":
            raise RuntimeError(f"gateway rejected auth: {auth_ack}")

        log.info("🔐 Gateway auth successful", device_id=self._device_id)

    async def _handle_gateway_message(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            log.warning("⚠️ Invalid JSON from gateway", raw=raw[:200])
            return

        msg_type = msg.get("type")
        if msg_type == "pairing_request":
            await self._handle_pairing_request(msg)
            return
        if msg_type == "device_connected":
            await self._handle_device_connected(msg)
            return
        if msg_type == "device_disconnected":
            await self._handle_device_disconnected(msg)
            return
        if msg_type == "device_connections":
            # Another connection of a device joined or left: the core shows it, and warns of a copied key
            await self._forward_device_event("device_connections", msg)
            return

        payload = msg.get("payload")
        if not isinstance(payload, dict):
            log.warning("⚠️ Gateway payload is not an object", payload=payload)
            return

        try:
            unified = UnifiedMessage.model_validate(payload)
        except Exception as exc:
            log.warning("⚠️ Invalid UnifiedMessage from gateway", error=str(exc))
            return

        # Override the sender's timestamp with the server's receive time.
        # Device clocks can drift or be misconfigured — we have no control over
        # them. Using the receive time ensures messages are ordered by when the
        # server actually received them, not by whatever clock the sender runs.
        unified.routing.timestamp = datetime.now(timezone.utc)

        sender_device_id = msg.get("sender_device_id")
        if isinstance(sender_device_id, str) and sender_device_id:
            unified.routing.sender_id = sender_device_id
            unified.routing.metadata = {
                **(unified.routing.metadata or {}),
                "friendly_name": sender_device_id,
                "sender_device_id": sender_device_id,
            }

        unified.routing.channel = MANDATORY_CHANNEL_NAME
        unified.routing.direction = "inbound"
        # Scope matches server inbound rules (message / event.ref_id / RPC method only —
        # not routing.id for unrelated shapes).
        _sd, _smid, _smeth, _stpv, _stcl, _stsub = unified_message_log_scope(unified, direction="inbound")
        if unified.routing.metadata is None:
            unified.routing.metadata = {}
        # Receiving is a timed step of the message's story; the message carries it on to the server.
        with message_story.hop("devices.receive", unified.routing.metadata, _smid, area="DEVICES"), log_scope(
            device_id=_sd,
            msg_id=_smid,
            method=_smeth,
            text_preview=_stpv,
            traffic_class=_stcl,
            traffic_subclass=_stsub,
        ):
            log.info(
                "📥 Inbound message from gateway",
                msg_id=unified.routing.id,
                sender=unified.routing.sender_id,
                items=len(unified.content),
            )
            await self.emit(unified)

    async def _handle_pairing_request(self, msg: dict) -> None:
        request_id = msg.get("request_id")
        pairing_code = msg.get("pairing_code")
        device_public_key = msg.get("device_public_key")
        if not isinstance(request_id, str) or not request_id:
            log.warning("⚠️ Pairing request missing request_id")
            return
        if not isinstance(pairing_code, str) or not pairing_code:
            log.warning("⚠️ Pairing request missing pairing_code")
            return
        if not isinstance(device_public_key, str) or not device_public_key:
            log.warning("⚠️ Pairing request missing device_public_key")
            return

        device_name_raw = msg.get("device_name")
        device_name = device_name_raw if isinstance(device_name_raw, str) and device_name_raw else None

        log.info("🔗 Pairing request received", request_id=request_id)
        event_data: dict[str, object] = {
            "request_id": request_id,
            "pairing_code": pairing_code,
            "device_public_key": device_public_key,
        }
        if device_name:
            event_data["device_name"] = device_name
        await self.emit_event("pairing_request", event_data)

    async def _handle_device_connected(self, msg: dict) -> None:
        await self._forward_device_event("device_connected", msg)

    async def _forward_device_event(self, event: str, msg: dict) -> None:
        """A device's connection event from the gateway, to the core: its id, name, connections, addresses and the
        phone app's version."""
        device_id = msg.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            log.warning(f"⚠️ Device event missing device_id — {event}")
            return
        event_data: dict[str, object] = {"device_id": device_id}
        device_name = msg.get("device_name")
        if isinstance(device_name, str) and device_name:
            event_data["device_name"] = device_name
        connections = msg.get("connections")
        if isinstance(connections, int):
            event_data["connections"] = connections
        addresses = msg.get("addresses")
        if isinstance(addresses, list):
            event_data["addresses"] = [str(a) for a in addresses]
        app_version = msg.get("app_version")
        if isinstance(app_version, str) and app_version:
            event_data["app_version"] = app_version
        await self.emit_event(event, event_data)

    async def _handle_device_disconnected(self, msg: dict) -> None:
        device_id = msg.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            log.warning("⚠️ Device disconnected event missing device_id")
            return
        event_data: dict[str, object] = {"device_id": device_id}
        device_name = msg.get("device_name")
        if isinstance(device_name, str) and device_name:
            event_data["device_name"] = device_name
        await self.emit_event("device_disconnected", event_data)

    async def on_event(self, event: str, data: dict) -> None:
        if event == "allowed_devices":
            await self._send_allowed_devices(data)
            return
        if event != "pairing_response":
            return
        ws = self._gateway_ws
        if ws is None:
            log.warning("⚠️ Gateway not connected — cannot send pairing_response")
            return

        request_id = data.get("request_id")
        status = data.get("status")
        if not isinstance(request_id, str) or not request_id:
            log.warning("⚠️ Pairing response missing request_id")
            return
        if not isinstance(status, str) or status not in {"approved", "rejected"}:
            log.warning("⚠️ Pairing response invalid status", status=status)
            return

        log.info("📤 Sending pairing response to gateway", request_id=request_id, status=status)

        outbound: dict[str, object] = {
            "type": "pairing_response",
            "request_id": request_id,
            "status": status,
        }
        if status == "approved":
            attestation = data.get("attestation")
            device_id = data.get("device_id")
            if isinstance(attestation, dict):
                outbound["attestation"] = attestation
            if isinstance(device_id, str) and device_id:
                outbound["device_id"] = device_id
        else:
            reason = data.get("reason")
            outbound["reason"] = reason if isinstance(reason, str) and reason else "rejected"

        await ws.send(json.dumps(outbound))

    async def _send_allowed_devices(self, data: dict) -> None:
        """The server's list of paired devices, on to the gateway: it refuses and cuts off any device not on it."""
        ids = data.get("device_ids")
        if not isinstance(ids, list):
            log.warning("⚠️ Allowed devices event without a device_ids list")
            return
        ws = self._gateway_ws
        if ws is None:
            # The server sends the list again when the gateway connects (gateway_connected).
            log.debug("Gateway not connected — the paired devices go when it connects")
            return
        log.info("🔐 Sending the paired devices to the gateway", count=len(ids))
        await ws.send(json.dumps({"type": "allowed_devices", "device_ids": [str(i) for i in ids]}))
