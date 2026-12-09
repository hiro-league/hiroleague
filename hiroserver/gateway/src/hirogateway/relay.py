"""Device connection registry and message relay logic.

Connections are authenticated with a nonce challenge:
1) gateway sends {"type":"auth_challenge","nonce":"..."}
2) peer responds with {"type":"auth_response", ...}
3) on success, the socket is registered with its authenticated device_id

Where a message goes depends on who sent it:
  - From a device  -> to HiroServer (the desktop) only, whatever it names. Devices never reach each other: other
                      devices see a message through HiroServer, which mirrors it to the devices it chooses.
  - From HiroServer -> `target_device_id` present: unicast to that device; absent: broadcast to every device.

HiroServer also tells the gateway which devices are still paired (`allowed_devices`): a device not on the list is
refused at sign-in and cut off when the list drops it, so removing a device in the admin takes effect at once.

Message envelope:
{
    "target_device_id": "<uuid>",   # optional
    "sender_device_id": "<uuid>",   # injected by gateway
    "payload": { ... }              # arbitrary application data
}
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import websockets
from websockets.asyncio.server import ServerConnection
from hiro_commons.nonces import generate_nonce
from hiro_commons.log import Logger, log_scope

from hiro_channel_sdk import message_story
from hiro_channel_sdk.log_scope_fields import unified_message_log_scope
from hiro_channel_sdk.models import UnifiedMessage
from hiro_channel_sdk.device_versions import app_too_old, app_version_said
from hiro_channel_sdk.constants import (
    AUTH_APP_VERSION,
    AUTH_CORE_VERSION,
    AUTH_FAILED_UPDATE_APP,
    AUTH_OLDEST_APP,
    AUTH_ROLE_DESKTOP,
    AUTH_ROLE_DEVICE,
    OLDEST_DEVICE_APP,
    WS_CLOSE_AUTH_FAILED,
    WS_CLOSE_DESKTOP_NOT_CONNECTED,
    WS_CLOSE_DUPLICATE_DEVICE,
    WS_CLOSE_NORMAL,
    WS_CLOSE_PAIRING_BUSY,
    WS_CLOSE_PAIRING_FIELD_MISSING,
    WS_CLOSE_PAIRING_TIMEOUT,
)
from hiro_commons.constants.timing import DEFAULT_AUTH_TIMEOUT_SECONDS, DEFAULT_PAIRING_WAIT_SECONDS

from . import __version__
from .auth import GatewayAuthManager
from .config import load_state, save_state
from .constants import (
    MAX_PENDING_PAIRINGS,
    MAX_PENDING_PAIRINGS_PER_PLACE,
    PAIRING_REQUEST_ID_BYTES,
    WS_REASON_MAX_LENGTH,
)

log = Logger.get("RELAY")

# --------------------------------------------------------------------------
# Direction convention (server-centric, mirrors communication_manager.py):
#   ⬇️  Inbound  — device → gateway → HiroServer
#   ⬆️  Outbound — HiroServer → gateway → device
# --------------------------------------------------------------------------
_LOG_IN = "⬇️"
_LOG_OUT = "⬆️"
_HIRO_SERVER = "HiroServer"
_TEXT_SNIPPET_MAX = 120

# device_id -> its open connections. A device may hold several (two web tabs share one identity; a phone that
# reconnects before its old socket closes): each relayed frame goes to all of them. HiroServer's own connection
# (AUTH_ROLE_DESKTOP) stays one: a second is refused, since its plugin once opened several that kept pushing each
# other out (the March 5, 2026 change, from "replace" to "refuse").
_registry: Dict[str, list[ServerConnection]] = {}
_registry_lock = asyncio.Lock()

# device_id -> auth role (AUTH_ROLE_DESKTOP | AUTH_ROLE_DEVICE)
_device_roles: Dict[str, str] = {}

# device_id -> friendly name (runtime cache populated from payload metadata)
_device_names: Dict[str, str] = {}

# device_id -> the phone app's version, as it said it at sign-in (Ground B phase 3): told to HiroServer with the device
_device_apps: Dict[str, str] = {}

AUTH_TIMEOUT_SECONDS = DEFAULT_AUTH_TIMEOUT_SECONDS
_auth_manager: GatewayAuthManager | None = None
_desktop_ws: ServerConnection | None = None
_pairing_pending: Dict[str, ServerConnection] = {}
_pairing_lock = asyncio.Lock()
# The devices HiroServer says are paired. None until it first says so: a device may sign in before HiroServer
# connects (it receives nothing then), and is cut off when the list arrives without it.
_allowed_devices: set[str] | None = None
PAIRING_WAIT_SECONDS = DEFAULT_PAIRING_WAIT_SECONDS

_instance_path: "Path | None" = None


# --------------------------------------------------------------------------
# Log helper: device label
# --------------------------------------------------------------------------

def _device_label(device_id: str) -> str:
    """Return friendly name if cached, else abbreviated device_id."""
    name = _device_names.get(device_id)
    if name:
        return name
    # Short suffix so logs stay scannable without exposing the full UUID.
    return f"device:{device_id[-8:]}" if len(device_id) > 8 else device_id


# --------------------------------------------------------------------------
# Log helpers: message kind + content hint (mirrors _comm_kind/_comm_content_hint)
# --------------------------------------------------------------------------

def _relay_kind(payload: dict[str, Any]) -> str:
    """Short type summary from a raw UnifiedMessage payload dict.

    Mirrors communication_manager._comm_kind(); relay keeps dict parsing here so we only
    :func:`~hiro_channel_sdk.models.UnifiedMessage.model_validate` the payload once when computing scope.
    """
    mt = payload.get("message_type") if isinstance(payload, dict) else None
    if mt == "message":
        content = payload.get("content") or []
        if not content:
            return "message[]"
        types = [c.get("content_type", "?") for c in content if isinstance(c, dict)]
        return f"message[{','.join(types)}]"
    if mt == "event":
        event = payload.get("event") or {}
        et = event.get("type", "?") if isinstance(event, dict) else "?"
        return f"event:{et}"
    if mt == "request":
        for item in (payload.get("content") or []):
            if isinstance(item, dict) and item.get("content_type") == "json":
                try:
                    body = json.loads(item.get("body", ""))
                    if "method" in body:
                        return f"request:{body['method']}"
                except (json.JSONDecodeError, TypeError):
                    pass
        return "request"
    if mt == "response":
        for item in (payload.get("content") or []):
            if isinstance(item, dict) and item.get("content_type") == "json":
                try:
                    body = json.loads(item.get("body", ""))
                    return f"response[{body.get('status', '?')}]"
                except (json.JSONDecodeError, TypeError):
                    pass
        return "response"
    if mt == "stream":
        for item in (payload.get("content") or []):
            if isinstance(item, dict) and item.get("content_type") == "file":
                meta = item.get("metadata") or {}
                if isinstance(meta, dict):
                    seq = meta.get("seq", "?")
                    fin = meta.get("final", "?")
                    return f"stream[file seq={seq} final={fin}]"
        return "stream"
    return str(mt) if mt else "?"


def _relay_snippet(body: str, max_len: int = _TEXT_SNIPPET_MAX) -> str:
    t = " ".join(body.split())
    return t if len(t) <= max_len else t[: max_len - 1] + "…"


def _relay_content_hint(payload: dict[str, Any]) -> str | None:
    """Text snippet or content-type label from payload content items.

    For message_type == "message", mirrors communication_manager._comm_content_hint().
    For message_type == "stream", surfaces seq / final / blob_id (DEBUG-oriented detail
    lives in structured extras; this keeps relay one-line summaries readable).
    """
    if not isinstance(payload, dict):
        return None
    mt = payload.get("message_type")
    if mt == "stream":
        for item in (payload.get("content") or []):
            if isinstance(item, dict) and item.get("content_type") == "file":
                meta = item.get("metadata") or {}
                if isinstance(meta, dict):
                    seq = meta.get("seq")
                    final = meta.get("final")
                    bid = meta.get("blob_id")
                    blob_short = str(bid)[-12:] if bid else "?"
                    return f"seq={seq} final={final} blob=…{blob_short}"
        return "stream"
    if mt != "message":
        return None
    parts: list[str] = []
    for item in (payload.get("content") or []):
        if not isinstance(item, dict):
            continue
        ct = item.get("content_type", "?")
        body = item.get("body", "")
        if ct == "text":
            parts.append(_relay_snippet(body) if isinstance(body, str) and body.strip() else "text:(empty)")
        elif ct == "audio":
            parts.append("audio")
        elif ct == "json":
            parts.append(_relay_snippet(body, 80) if isinstance(body, str) and body.strip() else "json:(empty)")
        else:
            parts.append(str(ct))
    return " | ".join(parts) if parts else None


def _update_name_cache(
    sender_id: str,
    target_id: str | None,
    payload: dict[str, Any],
    *,
    is_from_server: bool,
) -> None:
    """Cache device_name from payload routing metadata.

    HiroServer injects device_name into routing.metadata on outbound messages
    so the recipient device_id → name can be cached here for future log lines.
    For inbound messages the sender may also carry their own name.
    """
    routing = payload.get("routing") if isinstance(payload, dict) else None
    if not isinstance(routing, dict):
        return
    meta = routing.get("metadata")
    if not isinstance(meta, dict):
        return
    name = meta.get("device_name")
    if not isinstance(name, str) or not name.strip():
        return
    # Outbound: device_name describes the recipient; inbound: it describes the sender.
    if is_from_server and target_id:
        _device_names[target_id] = name.strip()
    elif not is_from_server:
        _device_names[sender_id] = name.strip()


def _fallback_message_id_from_envelope(msg: dict[str, object]) -> str | None:
    """Correlation id when ``payload`` is not a valid ``UnifiedMessage``.

    Avoid using ``routing.id`` for JSON-RPC request/response fallbacks — that id has no semantic
    link to conversational ``msg_id`` and used to inflate the admin "message scope" chip column.
    """
    payload = msg.get("payload")
    if not isinstance(payload, dict):
        return None
    mt = payload.get("message_type")
    if mt in ("request", "response"):
        return None
    routing = payload.get("routing")
    if isinstance(routing, dict):
        rid = routing.get("id")
        if isinstance(rid, str) and rid:
            return rid
    msg_id = payload.get("id")
    return msg_id if isinstance(msg_id, str) and msg_id else None


def _routing_metadata(payload: object) -> dict[str, Any] | None:
    """The payload's routing metadata, made when the routing has none (it then carries the story), or None when the
    payload has no routing at all."""
    if not isinstance(payload, dict) or not isinstance(payload.get("routing"), dict):
        return None
    meta = payload["routing"].setdefault("metadata", {})
    return meta if isinstance(meta, dict) else None


def _relay_log_scope_fields(
    msg: dict[str, object],
    *,
    is_from_server: bool,
    sender_id: str,
    target_id: str | None,
) -> tuple[str | None, str | None, str | None, str | None, str | None, str | None]:
    """Match hirocli relay semantics: same ``device_id`` / ``msg_id`` / ``method`` / ``text_preview`` /
    ``traffic_class`` / ``traffic_subclass`` as ``unified_message_log_scope``."""
    payload = msg.get("payload")
    if isinstance(payload, dict):
        try:
            um = UnifiedMessage.model_validate(payload)
            direction = "outbound" if is_from_server else "inbound"
            return unified_message_log_scope(um, direction=direction)
        except Exception as exc:
            log.debug("Relayed payload is not a unified message; logging it from the envelope", error=str(exc))
    device_id = sender_id if not is_from_server else (target_id or sender_id)
    return device_id, _fallback_message_id_from_envelope(msg), None, None, None, None


def configure_auth(auth_manager: GatewayAuthManager) -> None:
    """Inject the auth manager configured at gateway startup."""
    global _auth_manager
    _auth_manager = auth_manager


def configure_instance_path(instance_path: Path) -> None:
    """Inject the instance path so relay can persist connection state."""
    global _instance_path
    _instance_path = instance_path


def _write_desktop_connected() -> None:
    if _instance_path is None:
        return
    state = load_state(_instance_path)
    state.desktop_connected = True
    state.last_connected = datetime.now(timezone.utc).isoformat()
    state.last_auth_error = None
    save_state(_instance_path, state)


def _write_desktop_disconnected() -> None:
    if _instance_path is None:
        return
    state = load_state(_instance_path)
    state.desktop_connected = False
    save_state(_instance_path, state)


def _write_auth_error(reason: str) -> None:
    if _instance_path is None:
        return
    state = load_state(_instance_path)
    state.desktop_connected = False
    state.last_auth_error = reason
    save_state(_instance_path, state)


def _place(address: str) -> str:
    """One machine's address however it reaches the gateway: an IPv4 address seen through IPv6 (``::ffff:...``) is
    that address, and every loopback form (``127.0.0.1``, ``::1``) is this computer."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return "127.0.0.1" if ip.is_loopback else str(ip)


def _addresses(held: list[ServerConnection]) -> list[str]:
    """The distinct places a device's connections come from (no ports): two web tabs share one; a copy of the
    device's key used elsewhere shows another (behind a proxy every connection shows the proxy's)."""
    found: set[str] = set()
    for ws in held:
        remote = getattr(ws, "remote_address", None)
        if isinstance(remote, tuple) and remote:
            found.add(_place(str(remote[0])))
    return sorted(found)


async def _notify_desktop_device_event(
    event_type: str,
    device_id: str,
    *,
    device_name: str | None = None,
    connections: int | None = None,
    addresses: list[str] | None = None,
    app_version: str | None = None,
) -> None:
    desktop_ws = await _get_desktop_ws()
    if desktop_ws is None:
        return

    payload: dict[str, object] = {
        "type": event_type,
        "device_id": device_id,
    }
    if device_name:
        payload["device_name"] = device_name
    if connections is not None:
        payload["connections"] = connections
    if addresses is not None:
        payload["addresses"] = addresses
    if app_version is not None:
        payload["app_version"] = app_version

    try:
        await desktop_ws.send(json.dumps(payload))
    except Exception as exc:
        log.warning(
            "⚠️ Device event not forwarded — HiroServer · gateway notification",
            event_type=event_type,
            device_id=device_id,
            error=str(exc),
        )


async def register(device_id: str, ws: ServerConnection, *, role: str = "") -> bool:
    """Add a connection. HiroServer hears "device_connected" at a device's first one, and "device_connections" when
    another joins or leaves: a copy of the device's key connecting beside it is shown and warned of in the core
    (Ground B phase 2).

    HiroServer is told inside the registry's lock, so it hears each device's changes in the order they happened: told
    after the lock, a device that connected and left at once could reach it as "gone" then "connected", and show
    connected for good."""
    async with _registry_lock:
        held = _registry.get(device_id)
        if held:
            if ws in held:
                return True
            if role == AUTH_ROLE_DESKTOP or _device_roles.get(device_id) == AUTH_ROLE_DESKTOP:
                log.warning(f"⚠️ Duplicate connection rejected — {_HIRO_SERVER}", device_id=device_id)
                try:
                    await ws.close(code=WS_CLOSE_DUPLICATE_DEVICE, reason="device already connected")
                except Exception as exc:
                    log.debug("Could not close the duplicate connection — already gone", device_id=device_id, error=str(exc))
                return False
            held.append(ws)
            log.info(
                f"✅ Device connected again — {_device_label(device_id)} · {len(held)} connections",
                device_id=device_id, role=role or "?", connections=len(held),
            )
            if _device_roles.get(device_id) == AUTH_ROLE_DEVICE:
                await _notify_desktop_device_event(
                    "device_connections", device_id, device_name=_device_names.get(device_id),
                    connections=len(held), addresses=_addresses(held),
                )
            return True
        _registry[device_id] = [ws]
        if role:
            _device_roles[device_id] = role
        label = _HIRO_SERVER if role == AUTH_ROLE_DESKTOP else _device_label(device_id)
        log.info(f"✅ Device connected — {label}", device_id=device_id, role=role or "?", total=len(_registry))
        if role == AUTH_ROLE_DEVICE:
            await _notify_desktop_device_event(
                "device_connected", device_id, device_name=_device_names.get(device_id),
                connections=1, addresses=_addresses([ws]), app_version=_device_apps.get(device_id),
            )
    return True


async def unregister(device_id: str, ws: ServerConnection) -> None:
    """Drop a connection. HiroServer hears "device_connections" when a device still holds others, and
    "device_disconnected" when its last one goes (told inside the lock: see ``register``)."""
    async with _registry_lock:
        held = _registry.get(device_id)
        if held is None or ws not in held:
            return
        held.remove(ws)
        if held:
            log.info(
                f"🔌 Device connection closed — {_device_label(device_id)} · {len(held)} left",
                device_id=device_id, connections=len(held),
            )
            if _device_roles.get(device_id) == AUTH_ROLE_DEVICE:
                await _notify_desktop_device_event(
                    "device_connections", device_id, device_name=_device_names.get(device_id),
                    connections=len(held), addresses=_addresses(held),
                )
            return
        _registry.pop(device_id, None)
        role = _device_roles.pop(device_id, "")
        # Resolve label before evicting the name so the disconnect log still shows it.
        label = _HIRO_SERVER if role == AUTH_ROLE_DESKTOP else _device_label(device_id)
        device_name = _device_names.pop(device_id, None)
        _device_apps.pop(device_id, None)
        log.info(f"🔌 Device disconnected — {label}", device_id=device_id, role=role or "?", total=len(_registry))
        if role == AUTH_ROLE_DEVICE:
            await _notify_desktop_device_event("device_disconnected", device_id, device_name=device_name)


async def _announce_connected_devices() -> None:
    """HiroServer just connected: it hears every device already connected, as if each connected now. It keeps no
    list across its own restarts, so without this the Devices page showed them offline until they reconnected."""
    async with _registry_lock:
        for device_id, held in _registry.items():
            if _device_roles.get(device_id) == AUTH_ROLE_DEVICE and held:
                await _notify_desktop_device_event(
                    "device_connected", device_id, device_name=_device_names.get(device_id),
                    connections=len(held), addresses=_addresses(held), app_version=_device_apps.get(device_id),
                )


async def relay_message(sender_id: str, raw: str) -> None:
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("⚠️ Non-JSON message ignored", sender_id=sender_id)
        return

    msg["sender_device_id"] = sender_id
    target_id: str | None = msg.get("target_device_id")

    # Determine direction from sender role.
    sender_role = _device_roles.get(sender_id, "")
    is_from_server = sender_role == AUTH_ROLE_DESKTOP
    arrow = _LOG_OUT if is_from_server else _LOG_IN
    sender_label = _HIRO_SERVER if is_from_server else _device_label(sender_id)

    # Peek into the UnifiedMessage payload for kind + content hint.
    payload = msg.get("payload")
    if isinstance(payload, dict):
        kind = _relay_kind(payload)
        hint = _relay_content_hint(payload)
        _update_name_cache(sender_id, target_id, payload, is_from_server=is_from_server)
    else:
        kind = "?"
        hint = None

    (
        scope_dev,
        scope_mid,
        scope_meth,
        scope_text_preview,
        scope_traffic_class,
        scope_traffic_subclass,
    ) = _relay_log_scope_fields(
        msg,
        is_from_server=is_from_server,
        sender_id=sender_id,
        target_id=target_id,
    )

    is_stream = isinstance(payload, dict) and payload.get("message_type") == "stream"
    # The relay is a timed step of the message's story; the frame carries it on to the plugin or the device.
    with message_story.hop("gateway.relay", _routing_metadata(payload), scope_mid, area="RELAY",
                           level=logging.DEBUG if is_stream else logging.INFO), log_scope(
        device_id=scope_dev,
        msg_id=scope_mid,
        method=scope_meth,
        text_preview=scope_text_preview,
        traffic_class=scope_traffic_class,
        traffic_subclass=scope_traffic_subclass,
    ):
        route = "to server" if not is_from_server else ("unicast" if target_id else "broadcast")
        log_extras: dict[str, Any] = {}
        if hint:
            log_extras["content_hint"] = hint
        # Per file-communication logging spec: stream frames at DEBUG on relay (high volume).
        _recv_log = log.debug if is_stream else log.info
        _recv_log(
            f"{arrow} Message received — {sender_label} · {kind} ({route})",
            **log_extras,
        )
        out = json.dumps(msg)

        async with _registry_lock:
            if not is_from_server:
                # A device's frame goes to HiroServer only: a broadcast here once reached every other device,
                # other family members' phones included. HiroServer mirrors a user message to the devices itself.
                recipients = [
                    (did, ws) for did, held in _registry.items() if _device_roles.get(did) == AUTH_ROLE_DESKTOP
                    for ws in held
                ]
                if not recipients:
                    log.warning(f"⚠️ Message dropped — HiroServer not connected · {kind}")
                    return
            elif target_id:
                # Every connection the device holds gets it (two tabs; a reconnect's old and new socket).
                recipients = [(target_id, ws) for ws in _registry.get(target_id, [])]
                if not recipients:
                    log.warning(
                        f"⚠️ Message dropped — target not connected · {kind}",
                    )
                    return
            else:
                recipients = [(did, ws) for did, held in _registry.items() if did != sender_id for ws in held]

        for did, ws in recipients:
            try:
                await ws.send(out)
                recipient_role = _device_roles.get(did, "")
                recipient_label = _HIRO_SERVER if recipient_role == AUTH_ROLE_DESKTOP else _device_label(did)
                _relay_log = log.debug if is_stream else log.info
                _relay_log(
                    f"{arrow} Message relayed — {sender_label} → {recipient_label} · {kind}",
                )
            except Exception as exc:
                log.warning(
                    f"⚠️ Failed to relay — {sender_label} → {_device_label(did)} · {kind}",
                    error=str(exc),
                )


async def _authenticate_connection(
    nonce: str,
    msg: dict[str, object],
) -> tuple[bool, str | None, str, str | None]:
    auth = _auth_manager
    if auth is None:
        return False, None, "auth not configured", None
    if msg.get("type") != "auth_response":
        return False, None, "first message must be auth_response", None

    mode = msg.get("auth_mode")
    if not isinstance(mode, str):
        return False, None, "auth_mode is required", None

    if mode == AUTH_ROLE_DESKTOP:
        device_id = msg.get("device_id")
        signature = msg.get("nonce_signature") or msg.get("signature")
        if not isinstance(device_id, str) or not device_id:
            return False, None, "desktop auth requires device_id", None
        if not isinstance(signature, str) or not signature:
            return False, None, "desktop auth requires nonce_signature", None
        result = auth.verify_desktop_auth(
            nonce_hex=nonce,
            nonce_signature_b64=signature,
        )
        return (
            result.ok,
            device_id if result.ok else None,
            result.reason or "auth failed",
            AUTH_ROLE_DESKTOP,
        )

    if mode == AUTH_ROLE_DEVICE:
        attestation = msg.get("attestation")
        nonce_signature = msg.get("nonce_signature") or msg.get("signature")
        if not isinstance(attestation, dict):
            return False, None, "device auth requires attestation object", None
        if not isinstance(nonce_signature, str) or not nonce_signature:
            return False, None, "device auth requires nonce_signature", None
        blob = attestation.get("blob")
        desktop_signature = attestation.get("desktop_signature")
        if not isinstance(blob, str) or not blob:
            return False, None, "attestation.blob is required", None
        if not isinstance(desktop_signature, str) or not desktop_signature:
            return False, None, "attestation.desktop_signature is required", None
        result = auth.verify_device_auth(
            nonce_hex=nonce,
            attestation_blob=blob,
            desktop_signature_b64=desktop_signature,
            nonce_signature_b64=nonce_signature,
        )
        return result.ok, result.device_id, result.reason or "auth failed", "device"

    return False, None, f"unsupported auth_mode: {mode}", None


async def _register_desktop_ws(ws: ServerConnection) -> None:
    global _desktop_ws
    async with _pairing_lock:
        _desktop_ws = ws
    _write_desktop_connected()


async def _unregister_desktop_ws(ws: ServerConnection) -> None:
    global _desktop_ws
    async with _pairing_lock:
        if _desktop_ws is ws:
            _desktop_ws = None
    _write_desktop_disconnected()


async def _get_desktop_ws() -> ServerConnection | None:
    async with _pairing_lock:
        return _desktop_ws


async def _forward_pairing_request(ws: ServerConnection, msg: dict[str, object]) -> None:
    pairing_code = msg.get("pairing_code")
    device_public_key = msg.get("device_public_key")
    if not isinstance(pairing_code, str) or not pairing_code:
        await ws.close(code=WS_CLOSE_PAIRING_FIELD_MISSING, reason="pairing_code is required")
        return
    if not isinstance(device_public_key, str) or not device_public_key:
        await ws.close(code=WS_CLOSE_PAIRING_FIELD_MISSING, reason="device_public_key is required")
        return

    desktop_ws = await _get_desktop_ws()
    if desktop_ws is None:
        await ws.close(code=WS_CLOSE_DESKTOP_NOT_CONNECTED, reason="desktop not connected")
        return

    request_id = secrets.token_hex(PAIRING_REQUEST_ID_BYTES)
    place = _addresses([ws])
    async with _pairing_lock:
        from_here = sum(1 for other in _pairing_pending.values() if _addresses([other]) == place)
        busy = len(_pairing_pending) >= MAX_PENDING_PAIRINGS or from_here >= MAX_PENDING_PAIRINGS_PER_PLACE
        if not busy:
            _pairing_pending[request_id] = ws
    if busy:
        log.warning(
            "⚠️ Pairing try refused — too many tries open at once",
            open=len(_pairing_pending), from_here=from_here, place=", ".join(place),
        )
        await ws.close(code=WS_CLOSE_PAIRING_BUSY, reason="too many pairing tries at once")
        return

    # Forward device_name if provided — used for admin UI device list labelling.
    device_name = msg.get("device_name")
    forward_payload: dict[str, object] = {
        "type": "pairing_request",
        "request_id": request_id,
        "pairing_code": pairing_code,
        "device_public_key": device_public_key,
    }
    if isinstance(device_name, str) and device_name:
        forward_payload["device_name"] = device_name

    try:
        await desktop_ws.send(json.dumps(forward_payload))
        await ws.send(json.dumps({"type": "pairing_pending", "request_id": request_id}))
        try:
            await asyncio.wait_for(ws.wait_closed(), timeout=PAIRING_WAIT_SECONDS)
        except asyncio.TimeoutError:
            await ws.close(code=WS_CLOSE_PAIRING_TIMEOUT, reason="pairing timeout")
    finally:
        # Whatever ended it (an answer, a timeout, the device leaving, HiroServer gone), the try no longer counts
        # against the cap: a try left behind would have blocked pairing for good.
        async with _pairing_lock:
            _pairing_pending.pop(request_id, None)


async def _handle_pairing_response_from_desktop(msg: dict[str, object]) -> None:
    request_id = msg.get("request_id")
    status = msg.get("status")
    if not isinstance(request_id, str) or not request_id:
        log.warning("⚠️ Pairing response ignored — missing request_id")
        return
    if not isinstance(status, str) or status not in {"approved", "rejected"}:
        log.warning("⚠️ Pairing response ignored — invalid status")
        return

    async with _pairing_lock:
        pending_ws = _pairing_pending.pop(request_id, None)
    if pending_ws is None:
        log.warning("⚠️ Pairing response ignored — no pending request", request_id=request_id)
        return

    outbound: dict[str, object] = {
        "type": "pairing_response",
        "status": status,
    }
    if status == "approved":
        attestation = msg.get("attestation")
        device_id = msg.get("device_id")
        if isinstance(attestation, dict):
            outbound["attestation"] = attestation
        if isinstance(device_id, str) and device_id:
            outbound["device_id"] = device_id
    else:
        reason = msg.get("reason")
        outbound["reason"] = reason if isinstance(reason, str) and reason else "rejected"

    try:
        await pending_ws.send(json.dumps(outbound))
    finally:
        await pending_ws.close(code=WS_CLOSE_NORMAL, reason="pairing complete")


async def _set_allowed_devices(msg: dict[str, object]) -> None:
    """Keep HiroServer's list of paired devices, and cut off any connected device that is no longer on it."""
    global _allowed_devices
    ids = msg.get("device_ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        log.warning("⚠️ Allowed devices ignored — device_ids must be a list of ids")
        return
    _allowed_devices = set(ids)
    async with _registry_lock:
        dropped = [
            (did, ws) for did, held in _registry.items()
            if _device_roles.get(did) == AUTH_ROLE_DEVICE and did not in _allowed_devices
            for ws in held
        ]
    log.info("🔐 Paired devices updated", allowed=len(_allowed_devices), cut_off=len(dropped))
    for did, ws in dropped:
        log.warning(f"🔌 Device cut off — {_device_label(did)} · no longer paired", device_id=did)
        # Told why first, as at sign-in: it stops retrying and asks to pair again (Ground B phase 2)
        await _refuse_device(ws, "device no longer paired")
        try:
            await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="device no longer paired")
        except Exception as exc:
            log.debug("Could not close the removed device's socket — already gone", device_id=did, error=str(exc))


async def _refuse_device(ws: ServerConnection, reason: str, *, code: str | None = None) -> None:
    """Tell a device why it is refused before the socket closes (``auth_failed``): the app then stops retrying and
    asks to pair again, or, with the code AUTH_FAILED_UPDATE_APP, to update the app. With only the close, it took the
    refusal for a dropped line and retried forever (Ground B phase 2)."""
    frame = {"type": "auth_failed", "reason": reason}
    if code is not None:
        frame["code"] = code
    try:
        await ws.send(json.dumps(frame))
    except websockets.ConnectionClosed:
        pass  # gone already: the close that follows is all it gets


async def handle_connection(ws: ServerConnection) -> None:
    """Handle a single WebSocket connection lifetime."""
    nonce = generate_nonce()
    await ws.send(json.dumps({"type": "auth_challenge", "nonce": nonce}))

    try:
        raw = await asyncio.wait_for(ws.recv(), timeout=AUTH_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        log.warning("⚠️ Auth rejected — timeout")
        await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="auth timeout")
        return
    except websockets.ConnectionClosed:
        return

    try:
        first_msg = json.loads(str(raw))
    except json.JSONDecodeError:
        log.warning("⚠️ Auth rejected — invalid JSON")
        await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="invalid json")
        return
    if not isinstance(first_msg, dict):
        log.warning("⚠️ Auth rejected — first message must be object")
        await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="invalid first message")
        return

    if first_msg.get("type") == "pairing_request":
        await _forward_pairing_request(ws, first_msg)
        return

    # device_name is a self-reported display string sent outside the signed blob.
    # It has no effect on access control — used only for log readability.
    handshake_name: str | None = first_msg.get("device_name")  # type: ignore[assignment]
    if not isinstance(handshake_name, str) or not handshake_name.strip():
        handshake_name = None

    ok, device_id, reason, role = await _authenticate_connection(nonce, first_msg)
    if not ok or not device_id:
        mode = first_msg.get("auth_mode", "unknown")
        peer = handshake_name or (f"device_id:{device_id}" if device_id else "unknown")
        log.warning(f"⚠️ Auth rejected — {peer} · {reason}", mode=mode, device_id=device_id or "-")
        # Record auth errors for desktop role so the dashboard can surface them.
        if first_msg.get("auth_mode") == AUTH_ROLE_DESKTOP:
            _write_auth_error(reason)
        else:
            await _refuse_device(ws, reason)
        await ws.close(code=WS_CLOSE_AUTH_FAILED, reason=reason[:WS_REASON_MAX_LENGTH])
        return

    if role == AUTH_ROLE_DEVICE and _allowed_devices is not None and device_id not in _allowed_devices:
        # Its pass is still signed, but HiroServer no longer lists it: removed in the admin, or unused past its pass.
        log.warning(f"⚠️ Auth rejected — {handshake_name or device_id} · device no longer paired", device_id=device_id)
        await _refuse_device(ws, "device no longer paired")
        await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="device no longer paired")
        return

    ok_frame: dict[str, str] = {"type": "auth_ok", "device_id": device_id}
    if role == AUTH_ROLE_DEVICE:
        # The app says its version, outside the signed blob as its name; one too old for this core is told to update
        # instead of pairing again, and the rest learn the core's version (Ground B phase 3). Before, neither side
        # said one, and the first change to the message format would have cut every phone off with no word.
        app_version = app_version_said(first_msg.get(AUTH_APP_VERSION))
        if app_too_old(app_version, OLDEST_DEVICE_APP):
            log.warning(
                f"⚠️ Auth rejected — {handshake_name or device_id} · app {app_version} is older than {OLDEST_DEVICE_APP}",
                device_id=device_id, app_version=app_version, oldest_app=OLDEST_DEVICE_APP,
            )
            await _refuse_device(ws, "update the app", code=AUTH_FAILED_UPDATE_APP)
            await ws.close(code=WS_CLOSE_AUTH_FAILED, reason="update the app")
            return
        _device_apps[device_id] = app_version
        ok_frame[AUTH_CORE_VERSION] = __version__
        ok_frame[AUTH_OLDEST_APP] = OLDEST_DEVICE_APP

    # Seed the name cache immediately so all subsequent relay logs show the name.
    if handshake_name and role != AUTH_ROLE_DESKTOP:
        _device_names[device_id] = handshake_name

    await ws.send(json.dumps(ok_frame))
    label = _HIRO_SERVER if role == AUTH_ROLE_DESKTOP else _device_label(device_id)
    log.info(f"✅ Device authenticated — {label}", device_id=device_id, role=role)

    is_desktop = role == AUTH_ROLE_DESKTOP
    if not await register(device_id, ws, role=role or ""):
        return
    if is_desktop:
        await _register_desktop_ws(ws)
        await _announce_connected_devices()
    try:
        async for message in ws:
            if is_desktop:
                try:
                    maybe = json.loads(str(message))
                except json.JSONDecodeError:
                    maybe = None
                if isinstance(maybe, dict) and maybe.get("type") == "pairing_response":
                    await _handle_pairing_response_from_desktop(maybe)
                    continue
                if isinstance(maybe, dict) and maybe.get("type") == "allowed_devices":
                    await _set_allowed_devices(maybe)
                    continue
            await relay_message(device_id, message)
    except websockets.ConnectionClosed:
        pass
    finally:
        if is_desktop:
            await _unregister_desktop_ws(ws)
        await unregister(device_id, ws)


def get_connected_devices() -> list[str]:
    return list(_registry.keys())
