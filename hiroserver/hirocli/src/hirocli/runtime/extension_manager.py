"""ExtensionManager — the one extension manager: every program that plugs into the core on its machine.

An extension is a channel plugin (WhatsApp, devices, echo: the core starts it and it relays other people's chat) or
an app (HomeHiro...: it starts itself). All of them connect to one socket and sign in the same way (frames in
hiro_channel_sdk.constants):

  1. the core sends a challenge nonce;
  2. the extension answers ``pair`` (first time: a pairing code + its public key) or ``auth`` (its extension id),
     both with the nonce signed by its own key;
  3. the core checks the code / the stored public key and the signature, then sends ``welcome`` — or ``denied``
     and closes.

The kind is set once, at pairing, from who made the code: the admin's code makes an app; the code this manager made
when it started a plugin makes a channel plugin, and its row says so (domain/extensions.py): whether it may relay chat,
and that the core starts it. No frame changes it.

After that both sides exchange UnifiedMessage frames, routed by one rule — who the frame's sender is:

- the extension's own frames (on the socket's channel, ``EXTENSION_CHANNEL``): requests go to the shared
  RequestHandler as that extension's kind of caller, responses to the core's request that waits, events to the one
  event registry;
- a frame for someone else (a phone, a WhatsApp contact: its own channel) goes to chat (CommunicationManager), but
  only from an extension that may relay chat; any other extension's is kept as its own, its sender set to itself.

Outbound is the mirror: a reply to a phone or a contact goes to the extension that relays for them (by its channel's
name); a request or an event goes to the extension itself.

The four parts: sign-in, the connected extensions, routing (here) and the starter (extension_starter.py).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import secrets
import subprocess
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from logging import DEBUG
from typing import TYPE_CHECKING, Any

import websockets
from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from hiro_channel_sdk import message_story
from hiro_channel_sdk.constants import (
    CORE_REPO,
    DELIVER_NOT_SENT,
    DELIVER_REFUSED,
    CORE_SENDER_ID,
    EXTENSION_AUTH_TIMEOUT_SECONDS,
    EXTENSION_CHANNEL,
    EXTENSION_DENIED_BAD_CODE,
    EXTENSION_DENIED_BAD_FRAME,
    EXTENSION_DENIED_BAD_SIGNATURE,
    EXTENSION_DENIED_NAME_TAKEN,
    EXTENSION_DENIED_NOT_PAIRED,
    EXTENSION_FRAME_AUTH,
    EXTENSION_FRAME_CHALLENGE,
    EXTENSION_FRAME_DENIED,
    EXTENSION_FRAME_PAIR,
    EXTENSION_FRAME_WELCOME,
    EXTENSION_MAX_MESSAGE_BYTES,
    EXTENSION_REQUEST_TIMEOUT_SECONDS,
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
    MESSAGE_TYPE_REQUEST,
    METHOD_CHANNEL_DELIVER,
    MESSAGE_TYPE_RESPONSE,
    MESSAGE_TYPE_STREAM,
    METHOD_EXTENSION_CONFIGURE,
    METHOD_EXTENSION_INFO,
    METHOD_EXTENSION_STATUS,
    METHOD_EXTENSION_STOP,
    METHOD_LOGS_SEND,
    WS_CLOSE_EXTENSION_DENIED,
    WS_CLOSE_EXTENSION_REMOVED,
    WS_CLOSE_EXTENSION_REPLACED,
)
from hiro_channel_sdk.extension import (
    ExtensionInfo,
    ExtensionRequestError,
    build_event,
    build_request,
    parse_request,
    parse_response,
)
from hiro_channel_sdk.log_scope_fields import (
    TRAFFIC_CLASS_INFRA_TRANSPORT,
    unified_message_log_scope,
)
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME, MAX_WRONG_PAIRING_CODES
from hiro_commons.constants.network import DEFAULT_LOCALHOST
from hiro_commons.constants.timing import DEFAULT_PING_INTERVAL_SECONDS
from hiro_commons.keys import load_public_key_b64
from hiro_commons.log import FINEINFO, Logger, log_scope
from hiro_commons.logging_foundation import story
from hiro_commons.nonces import generate_nonce
from hiro_commons.process import kill_process
from hiro_commons.signing import verify_signature

from ..domain.channel_catalog import restarts_slowly
from ..domain.channel_config import list_enabled_channels, load_channel_config
from ..domain.preferences.models_channels import ChannelsPreferences
from ..domain.talkers import talking_numbers
from ..domain import approvals, installs
from ..domain.install_consent import at_pairing, left_off
from ..services import app_install, app_switch
from . import app_asks, app_pictures
from ..domain.extensions import (
    KIND_APP,
    KIND_CHANNEL,
    ExtensionNameTaken,
    PairedExtension,
    add_paired_extension,
    clear_extension_pairing,
    get_paired_extension,
    load_extension_pairing,
    pair_started_extension,
    rekey_paired_extension,
    touch_paired_extension,
)
from .comm_log import LOG_IN, LOG_OUT, REPLY_TO_PEER_KEY, comm_extras, comm_kind, routing_requests_voice_reply
from .envelope_factory import EnvelopeFactory
from .extension_starter import ExtensionStarter
from .outbound_sink import NOT_CONNECTED, NOT_SENT, REFUSED, TAKEN, UNSURE
from .part_health import BACK_AFTER_S, RestartWaits, Restarts
from .request_handler import CALLER_CHANNEL, CALLER_EXTENSION, RequestHandler
from .sender_lanes import SenderLanes

if TYPE_CHECKING:
    from ..domain.channel_config import ChannelConfig
    from .server_context import ServerContext

log = Logger.get("EXTENSIONS")

_QUIET_METHODS = frozenset({METHOD_LOGS_SEND})  # answered with no line of their own (see _answer)

# How long a started extension may take to start on its settings (WhatsApp starts its bridge), and to answer a status.
_CONFIGURE_TIMEOUT_SECONDS = 60.0
_STATUS_TIMEOUT_SECONDS = 5.0
_STOP_TIMEOUT_SECONDS = 2.0

# How long the core waits for a plugin's own method (a WhatsApp send uploads a picture and may retry once).
CHANNEL_CALL_TIMEOUT_SECONDS = 45.0

# How often a started plugin's process is looked at, to start it again when it stopped on its own.
_WATCH_EVERY_S = 1.0

# Routine relayed events — the plugin and its handler already log the transition that owns them.
_FINEINFO_EVENTS = frozenset({"gateway_disconnected", "device_connected", "device_disconnected"})

# A kind of extension -> its kind of caller (RequestHandler): a method is open to a kind only when it names it.
_CALLER_OF_KIND = {KIND_APP: CALLER_EXTENSION, KIND_CHANNEL: CALLER_CHANNEL}


def _takes_allowed_senders(info: dict[str, Any]) -> bool:
    """A chat channel strangers can write to says so by declaring ``allowed_senders`` in its settings (WhatsApp): the
    core then hands it the numbers of the people who may talk (Permissions phase 3)."""
    schema = info.get("config_schema") or {}
    return isinstance(schema, dict) and "allowed_senders" in (schema.get("properties") or {})

EventHandler = Callable[[str, str, dict[str, Any]], Awaitable[None]]
ChatHandler = Callable[[dict[str, Any]], Awaitable[bool]]  # whether the frame was taken in


class ChannelCallError(RuntimeError):
    """A request to a channel plugin's own method that failed: not running, timed out, or refused by the plugin.

    ``reason`` is a short code (the plugin's refusal reason, or ``not_running`` / ``timeout``); the message is meant
    for people.
    """

    def __init__(self, message: str, reason: str = "") -> None:
        super().__init__(message)
        self.reason = reason


@dataclass
class _Connection:
    extension_id: str
    name: str
    kind: str
    relays_chat: bool
    started_by_core: bool
    info: dict[str, Any]
    ws: ServerConnection
    connected_at: datetime
    remote: str


@dataclass(frozen=True)
class _EventRoute:
    handler: EventHandler
    kinds: frozenset[str]


class _Denied(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


class ExtensionManager:
    """Signs every extension in, starts the ones the core runs, and carries their frames both ways."""

    def __init__(self, ctx: ServerContext, request_handler: RequestHandler) -> None:
        self._ctx = ctx
        self._request_handler = request_handler
        self._host = ctx.config.extension_host
        self._port = ctx.config.effective_extension_port()
        self._connections: dict[str, _Connection] = {}
        self._pending: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._events: dict[str, _EventRoute] = {}
        self._on_chat: ChatHandler | None = None
        self._lanes = SenderLanes()
        # The codes this manager made for the extensions it starts, by name: each works once, for that name only.
        self._start_codes: dict[str, str] = {}
        self._wrong_codes = 0
        # One code check at a time: each sign-in runs in its own task, and a check reads the code in a thread, so
        # tries sent at once each saw the code alive and counted from the same place, getting far more than five
        # guesses (Ground B phase 2). Under the lock, reading, comparing, counting and clearing are one step.
        self._pairing = asyncio.Lock()
        self._listening = False
        self._listen_error: str | None = None
        connect_host = DEFAULT_LOCALHOST if self._host in ("", "0.0.0.0", "::") else self._host  # noqa: S104 — compared, not bound
        self._starter = ExtensionStarter(ctx, f"ws://{connect_host}:{self._port}")
        # One start at a time: a start runs in a thread, so an activate during the first start can't start a second
        # process of the same plugin.
        self._starting = asyncio.Lock()
        # A plugin that stops on its own is started again (Michel, Dec 3, 2026): its restarts in a row, and its turn,
        # which switching it on or off moves on, so a watch or a restart of an earlier turn leaves it alone (a plugin
        # the core asks to stop ends by itself, before the core lets go of its process).
        self._restarts: dict[str, Restarts] = {}
        self._turns: dict[str, int] = {}
        # Told when a channel is ready to send: signed in and configured, or its outside service connected again (a
        # WhatsApp client back online): its send line takes the replies that wait (Ground B, phase 6)
        self._on_ready: list[Callable[[str], None]] = []

    def on_channel_ready(self, handler: Callable[[str], None]) -> None:
        """Who is told a channel is ready to send (the send lines): called on the loop with the channel's name."""
        self._on_ready.append(handler)

    def channel_ready(self, channel_name: str) -> None:
        """A channel can send again: signed in and configured, or its outside service connected (channel.status)."""
        for handler in self._on_ready:
            try:
                handler(channel_name)
            except Exception:  # one listener failing never keeps the others from hearing it
                log.error("❌ A listener of a channel ready to send failed", channel=channel_name, exc_info=True)

    def set_chat_handler(self, handler: ChatHandler) -> None:
        """Where relayed chat goes (CommunicationManager.receive); set once both exist."""
        self._on_chat = handler

    # ------------------------------------------------------------------
    # Main coroutine
    # ------------------------------------------------------------------

    async def run(self) -> None:
        """Serve the extension socket and run the extensions the core starts, until the server stops.

        A bind failure (port taken, address not on this machine) is logged and shown on the admin's Extensions page;
        it never stops the rest of the core.
        """
        try:
            # max_size: an AI ask carries up to 60 pictures as base64 (Phase 7a); the 1 MiB default is too small.
            async with websockets.serve(
                self._handle_connection, self._host, self._port, max_size=EXTENSION_MAX_MESSAGE_BYTES
            ):
                self._listening = True
                log.info(f"✅ Extension socket listening at ws://{self._host}:{self._port}")
                await self._start_enabled()
                await self._ctx.stop_event.wait()
                await self._stop_started()
        except OSError as exc:
            self._listen_error = str(exc)
            log.error(
                "❌ Extension socket couldn't listen — extensions can't connect",
                host=self._host,
                port=self._port,
                error=str(exc),
            )
            return
        finally:
            self._listening = False
        log.info("Extension socket shut down")

    # ------------------------------------------------------------------
    # What the admin and tools read
    # ------------------------------------------------------------------

    def listen_state(self) -> dict[str, Any]:
        return {
            "host": self._host,
            "port": self._port,
            "listening": self._listening,
            "error": self._listen_error,
        }

    def snapshot(self, kind: str | None = KIND_APP) -> dict[str, dict[str, Any]]:
        """The extensions of one kind connected now, by extension id: the apps by default (uses, rights, sites and
        asks are theirs); every kind with ``kind=None`` (the admin's one list)."""
        return {
            eid: {
                "name": conn.name,
                "info": dict(conn.info),
                "connected_at": conn.connected_at.isoformat().replace("+00:00", "Z"),
                "remote": conn.remote,
            }
            for eid, conn in self._connections.items()
            if kind is None or conn.kind == kind
        }

    def name_of(self, extension_id: str) -> str:
        conn = self._connections.get(extension_id)
        return conn.name if conn is not None else ""

    def get_connected_channels(self) -> list[str]:
        """The names of the channel plugins connected now."""
        return [conn.name for conn in self._connections.values() if conn.started_by_core]

    def get_channel_info(self) -> list[dict[str, str]]:
        return [
            {
                "name": conn.name,
                "version": str(conn.info.get("version") or "?"),
                "description": str(conn.info.get("description") or ""),
            }
            for conn in self._connections.values()
            if conn.started_by_core
        ]

    def get_child_processes(self) -> list[tuple[str, Any]]:
        """(name, Popen) of each extension process the core started."""
        return self._starter.processes()

    def register_event_handler(self, event_type: str, handler: EventHandler, kinds: frozenset[str]) -> None:
        """Call ``handler(extension_id, event_type, data)`` for that event, when an extension of one of ``kinds``
        sends it as itself. The one event registry: a channel's status, pairing and device events, an app's own."""
        self._events[event_type] = _EventRoute(handler, kinds)

    # ------------------------------------------------------------------
    # Talking to an extension
    # ------------------------------------------------------------------

    async def request(
        self,
        extension_id: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = EXTENSION_REQUEST_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Ask a connected extension; returns its data or raises ExtensionRequestError."""
        conn = self._connections.get(extension_id)
        if conn is None:
            raise ExtensionRequestError("not_connected", "the extension isn't connected")
        msg = build_request(
            method, params, sender_id=CORE_SENDER_ID, direction="outbound", recipient_id=extension_id
        )
        request_id = msg.request_id or ""
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (extension_id, fut)
        log.info(f"⬆️ Extension request — {conn.name} · {method}", extension_id=extension_id)
        try:
            await conn.ws.send(msg.model_dump_json())
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise ExtensionRequestError("timeout", f"no answer to {method} in {timeout:.0f}s") from exc
        except ConnectionClosed as exc:
            raise ExtensionRequestError("not_connected", "connection closed") from exc
        finally:
            self._pending.pop(request_id, None)

    async def refresh_info(self, extension_id: str) -> dict[str, Any]:
        """Ask a connected extension for its self-description again and keep it (Phase 7a).

        The Uses page's Refresh: the extension may declare new AI uses without signing in
        again. Stored like a sign-in's info (``touch_paired_extension``), so the uses it no
        longer declares and the new ones show. Raises ExtensionRequestError.
        """
        data = await self.request(extension_id, METHOD_EXTENSION_INFO)
        try:
            info = ExtensionInfo.model_validate(data)
        except ValidationError as exc:
            raise ExtensionRequestError("bad_answer", f"unreadable extension.info answer: {exc}") from exc
        conn = self._connections.get(extension_id)
        if conn is not None and info.name != conn.name:
            # The name is fixed at pairing, as at sign-in: a declaration under another name is not kept
            raise ExtensionRequestError(
                "name_fixed", f"It now calls itself “{info.name}”, but it was paired as “{conn.name}”: an app's name is "
                "fixed at pairing. Give it its name back, or remove it and pair it anew.")
        dumped = info.model_dump(mode="json", by_alias=True)
        await asyncio.to_thread(touch_paired_extension, self._ctx.workspace_path, extension_id, info=dumped)
        await asyncio.to_thread(approvals.keep, self._ctx.workspace_path, extension_id, dumped)  # Permissions phase 8
        if conn is not None:
            conn.info = dumped
        await app_pictures.refresh(self, self._ctx.workspace_path, extension_id, dumped)
        log.info(
            f"✅ Extension info read again — {info.name} {info.version}",
            uses=len(info.uses),
            extension_id=extension_id,
        )
        return dumped

    async def send_event(self, extension_id: str, event_type: str, data: dict[str, Any] | None = None) -> bool:
        conn = self._connections.get(extension_id)
        if conn is None:
            return False
        msg = build_event(event_type, data, sender_id=CORE_SENDER_ID, direction="outbound", recipient_id=extension_id)
        try:
            await conn.ws.send(msg.model_dump_json())
        except ConnectionClosed:
            return False
        return True

    async def disconnect(self, extension_id: str) -> bool:
        """Close a removed extension's connection right away."""
        conn = self._connections.get(extension_id)
        if conn is None:
            return False
        try:
            await conn.ws.close(code=WS_CLOSE_EXTENSION_REMOVED, reason="removed in the core's admin")
        except Exception as exc:  # best-effort; the read loop cleans up
            log.warning("⚠️ Couldn't close the removed extension's connection", error=str(exc))
        return True

    # -- a channel plugin, by its name ---------------------------------------

    def _channel(self, name: str) -> _Connection | None:
        return next((c for c in self._connections.values() if c.started_by_core and c.name == name), None)

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None:
        """Hand a reply for someone else (a phone, a WhatsApp contact) to the channel plugin that relays for them."""
        conn = self._channel(channel_name)
        if conn is None:
            with log_scope(traffic_class=TRAFFIC_CLASS_INFRA_TRANSPORT, traffic_subclass="not_connected"):
                log.warning(f"⚠️ {LOG_OUT} Cannot send to ({channel_name}) — not connected")
            return
        # One failed hand-over is logged and the sender goes on: it once raised, and ended the core's one sender for
        # every channel until a restart (Michel, Dec 3, 2026).
        limit = self._channel_prefs().send_time_limit_s
        try:
            await asyncio.wait_for(conn.ws.send(json.dumps(message)), timeout=limit)
        except ConnectionClosed as exc:
            log.warning(f"⚠️ {LOG_OUT} Not sent — the ({channel_name}) channel's connection closed", error=str(exc))
            return
        except TimeoutError:
            # Not sent again: it may have arrived (Michel, Dec 3, 2026). The plugin stopped reading, so its connection
            # is closed: what follows fails at once instead of waiting too, and the plugin signs in again.
            log.warning(f"⚠️ {LOG_OUT} Not sent — the ({channel_name}) channel didn't take it in {limit} s; not sent "
                        "again, since it may have arrived; its connection is closed", channel=channel_name)
            tasks.keep(self._close_stuck(conn), name=f"extension-close-{conn.name}")
            return
        _log_sent(channel_name, message, self._device_label)

    def channel_connected(self, channel_name: str) -> bool:
        return self._channel(channel_name) is not None

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        """Hand a reply over as a call the plugin answers once WhatsApp or the gateway took it (Ground B, phase 6: a
        frame written to the socket proved nothing). Answers taken, not_sent, refused, unsure (no answer in time, or an
        error that doesn't say: it may have arrived) or not_connected. Never raises; each outcome but taken is logged
        here once."""
        conn = self._channel(channel_name)
        if conn is None:
            return NOT_CONNECTED
        limit = self._channel_prefs().send_time_limit_s
        try:
            # The request's own wait starts after its frame is written: the whole call is bounded, a stuck socket too
            await asyncio.wait_for(
                self.request(conn.extension_id, METHOD_CHANNEL_DELIVER, {"frame": frame}, timeout=limit),
                timeout=limit + 1)
        except TimeoutError:
            return self._unsure(channel_name, f"no answer in {limit} s")
        except ExtensionRequestError as exc:
            if exc.code == "not_connected":
                log.info(f"{LOG_OUT} Not handed over — the ({channel_name}) channel's connection closed; it waits",
                         channel=channel_name)
                return NOT_CONNECTED
            if exc.code == "timeout":
                return self._unsure(channel_name, f"no answer in {limit} s")
            if exc.code == DELIVER_NOT_SENT:
                log.info(f"{LOG_OUT} Not sent — the ({channel_name}) channel couldn't send it now; it waits",
                         channel=channel_name, why=exc.message)
                return NOT_SENT
            if exc.code == DELIVER_REFUSED:
                log.warning(f"⚠️ {LOG_OUT} Refused for good — the ({channel_name}) channel; never sent again",
                            channel=channel_name, why=exc.message)
                return REFUSED
            return self._unsure(channel_name, exc.message, code=exc.code)
        _log_sent(channel_name, frame, self._device_label)
        return TAKEN

    @staticmethod
    def _unsure(channel_name: str, why: str, *, code: str = "timeout") -> str:
        log.warning(f"⚠️ {LOG_OUT} Unsure — the ({channel_name}) channel didn't say it took the reply; not sent again, "
                    "since it may have arrived", channel=channel_name, why=why, code=code)
        return UNSURE

    async def _close_stuck(self, conn: _Connection) -> None:
        try:
            await conn.ws.close(reason="it didn't take a reply in time")
        except ConnectionClosed as exc:
            log.debug(f"Connection already closed — {conn.name}", error=str(exc))

    async def broadcast(self, message: dict[str, Any]) -> None:
        for conn in [c for c in self._connections.values() if c.relays_chat]:
            try:
                await conn.ws.send(json.dumps(message))
            except ConnectionClosed as exc:
                log.warning(f"⚠️ {LOG_OUT} Broadcast failed to ({conn.name})", error=str(exc))

    async def send_event_to_channel(self, channel_name: str, event: str, data: dict[str, Any]) -> None:
        """An event for a channel plugin itself (an admin action, a pairing answer for the devices channel)."""
        conn = self._channel(channel_name)
        if conn is None:
            with log_scope(traffic_class=TRAFFIC_CLASS_INFRA_TRANSPORT, traffic_subclass="not_connected"):
                log.warning(f"⚠️ {LOG_OUT} Cannot send event to ({channel_name}) — not connected")
            return
        await self.send_event(conn.extension_id, event, data)

    async def probe_channel(self, channel_name: str) -> dict[str, Any] | None:
        conn = self._channel(channel_name)
        if conn is None:
            return None
        try:
            return await self.request(conn.extension_id, METHOD_EXTENSION_STATUS, timeout=_STATUS_TIMEOUT_SECONDS)
        except ExtensionRequestError as exc:
            log.warning(f"⚠️ Channel ({channel_name}) didn't answer its status", error=exc.message)
            return None

    async def call_channel(
        self,
        channel_name: str,
        name: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = CHANNEL_CALL_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Ask a channel plugin one of its own methods (WhatsApp's send and check) and wait for its answer.

        Raises ChannelCallError: reason ``not_running`` when the plugin isn't connected, ``timeout``, or the plugin's
        own reason when it refused.
        """
        conn = self._channel(channel_name)
        if conn is None:
            raise ChannelCallError(f"The {channel_name} channel isn't running", "not_running")
        try:
            return await self.request(conn.extension_id, name, params, timeout=timeout)
        except ExtensionRequestError as exc:
            if exc.code == "not_connected":
                raise ChannelCallError(f"The {channel_name} channel disconnected", "not_running") from exc
            if exc.code == "timeout":
                raise ChannelCallError(
                    f"The {channel_name} channel didn't answer {name} in {timeout:.0f}s", "timeout"
                ) from exc
            raise ChannelCallError(exc.message, exc.code) from exc

    async def push_config(self, channel_name: str) -> None:
        """Send a running channel plugin its settings again (saved in the admin): it applies them at once."""
        conn = self._channel(channel_name)
        if conn is None:
            return
        await self._configure(conn)

    # -- starting and stopping the ones the core runs -------------------------

    async def activate(self, channel_name: str) -> bool:
        """Start a configured channel plugin live. No-op if it already runs. Switched on (the admin's Start again on a
        part that is down included), it gets a fresh count of restarts and starts now. False when its process
        couldn't start (the starter logged why; it is tried again until a deactivate): the switch can be undone."""
        async with self._starting:
            if self._starter.running(channel_name):
                log.info(f"Extension already running — {channel_name}")
                return True
            cfg = await asyncio.to_thread(load_channel_config, self._ctx.workspace_path, channel_name)
            if cfg is None:
                raise ValueError(f"Channel '{channel_name}' is not configured.")
            self._new_turn(channel_name)
            return await self._launch(cfg)

    def _new_turn(self, name: str) -> int:
        """Switched on or off: a waiting restart or a watch of the turn before leaves the plugin alone."""
        self._turns[name] = self._turns.get(name, 0) + 1
        self._restarts.pop(name, None)
        return self._turns[name]

    async def _start(self, cfg: ChannelConfig) -> bool:
        """Start one plugin's process, in a thread: on a fresh Windows, starting a never-run .exe waits for Defender's
        scan inside CreateProcess, which held the loop 10 s at the core's first start (the lab, Nov 30, 2026). Its
        process is watched: one that stops on its own is started again. False when it couldn't start."""
        proc = await asyncio.to_thread(self._starter.start, cfg, self._new_start_code(cfg.name))
        if proc is None:
            return False
        self._ctx.part_health.running(cfg.name)
        turn = self._turns.get(cfg.name, 0)
        tasks.keep(self._watch(cfg.name, proc, turn), name=f"extension-watch-{cfg.name}")
        return True

    async def _launch(self, cfg: ChannelConfig) -> bool:
        """Start a plugin; one that couldn't start is tried again as one that stopped (its command may be back).
        Whether it started now."""
        if await self._start(cfg):
            return True
        turn = self._turns.get(cfg.name, 0)
        tasks.keep(self._start_again(cfg.name, turn, 0.0, None, "it couldn't start"),
                   name=f"extension-restart-{cfg.name}")
        return False

    async def _watch(self, name: str, proc: subprocess.Popen[bytes], turn: int) -> None:
        """Wait for a plugin's process to end. Polled (cheap, no thread held for the plugin's life); one that ended on
        its own, not stopped by the core, is started again."""
        started = time.monotonic()
        steady = False
        hung = False
        last_seen = started  # its socket to the core last seen open (a fresh process has its time to connect)
        while proc.poll() is None:
            try:
                await asyncio.wait_for(self._ctx.stop_event.wait(), timeout=_WATCH_EVERY_S)
                return  # the server stops: it stops its plugins itself
            except TimeoutError:
                pass
            now = time.monotonic()
            if not steady and now - started >= BACK_AFTER_S and self._turns.get(name, 0) == turn:
                steady = True
                self._ctx.part_health.steady(name)  # a part that was down is back: the owner is told
            # Are you there? (Ground B, phase 12): the socket answers its keepalive pings, and one that stops
            # answering is closed; a program whose socket isn't back within the setting's time is hung, ended with its
            # whole tree, and started again as one that stopped
            if self._channel(name) is not None:
                last_seen = now
            elif not hung and now - last_seen >= self._channel_prefs().silent_after_s:
                hung = True
                log.warning(f"⚠️ Extension answers nothing — {name}: no socket to the core for "
                            f"{now - last_seen:.0f} s; ended, to start again", pid=proc.pid)
                await asyncio.to_thread(partial(kill_process, proc.pid, include_tree=True))
        if self._ctx.stop_event.is_set() or self._turns.get(name, 0) != turn or self._starter.current(name) is not proc:
            return  # the core stopped it (switched off), or started another
        ran_s = time.monotonic() - started
        await asyncio.to_thread(self._starter.ended, name, proc)
        await self._start_again(name, turn, ran_s, proc.returncode,
                                "it stopped answering" if hung else "it stopped on its own")

    async def _start_again(self, name: str, turn: int, ran_s: float, exit_code: int | None, reason: str) -> None:
        """Start a plugin that stopped (or couldn't start) again, after a wait that grows at each restart in a row
        (Michel, Dec 3, 2026). It never gives up: past the restarts the settings allow it counts as down, the owner is
        told, and it is tried at the longest wait (Ground B, phase 6). The core never exits for it."""
        restarts = self._restarts.setdefault(name, Restarts())
        self._ctx.channel_links.dropped(name, "Its program stopped. Hiro is starting it again.")
        while True:
            waits = RestartWaits.of(self._channel_prefs(), slow=restarts_slowly(name))
            wait = restarts.after_stop(ran_s, waits)
            if restarts.down(waits):
                if not self._ctx.part_health.is_down(name):  # said once on the way in; each try after it is DEBUG
                    log.warning(f"⚠️ Extension keeps stopping — {name}: down after {waits.allowed} restarts in a row; "
                                f"trying every {wait:.0f} s", reason=reason, exit_code=exit_code)
                else:
                    log.debug(f"Extension still down — {name}: trying again in {wait:.0f} s", reason=reason,
                              exit_code=exit_code)
                self._ctx.part_health.down(name, restarts=restarts.in_a_row, allowed=waits.allowed, wait_s=wait,
                                           reason=f"it keeps stopping, tried every {wait:.0f} s", exit_code=exit_code)
            else:
                log.warning(f"⚠️ Extension down — {name} ({reason}): starting it again in {wait:.0f} s (restart "
                            f"{restarts.in_a_row} of {waits.allowed})", exit_code=exit_code)
                self._ctx.part_health.restarting(name, restarts=restarts.in_a_row, allowed=waits.allowed,
                                                 wait_s=wait, reason=reason, exit_code=exit_code)
            try:
                await asyncio.wait_for(self._ctx.stop_event.wait(), timeout=wait)
                return  # the server stops
            except TimeoutError:
                pass
            async with self._starting:
                if self._turns.get(name, 0) != turn or self._starter.running(name):
                    return  # switched off or on meanwhile: that turn has it
                cfg = await asyncio.to_thread(load_channel_config, self._ctx.workspace_path, name)
                if cfg is None or not cfg.enabled:
                    self._ctx.part_health.gone(name)
                    return
                if await self._start(cfg):
                    log.info(f"🔌 Extension started again — {name}", restart=restarts.in_a_row)
                    return
            ran_s, exit_code, reason = 0.0, None, "it couldn't start"

    def _channel_prefs(self) -> ChannelsPreferences:
        prefs = getattr(self._ctx, "preferences", None)
        return prefs.current.channels if prefs is not None else ChannelsPreferences()

    async def deactivate(self, channel_name: str, *, again: bool = False) -> None:
        """Stop a running channel plugin live: ``extension.stop``, then close its connection so nothing more it sends
        reaches chat, then end its process (a tree kill by its recorded pid covers a previous server's process).
        ``again``: it is started again right after (an update), so an outage of its connection goes on."""
        # A new turn first: the plugin ends by itself on extension.stop, and its watch must not start it again.
        self._new_turn(channel_name)
        self._start_codes.pop(channel_name, None)
        conn = self._channel(channel_name)
        if conn is not None:
            await self._stop_connection(conn)
        self._starter.terminate(channel_name)
        self._ctx.part_health.gone(channel_name)
        if again:
            self._ctx.channel_links.dropped(channel_name, "Its program is being updated.")
        else:
            self._ctx.channel_links.gone(channel_name)
        log.info(f"🔌 Extension stopped — {channel_name}")

    async def _start_enabled(self) -> None:
        # A plugin an earlier server left running (it crashed, or was killed before it stopped them) would be a
        # second WhatsApp or devices client: end it before starting this run's.
        await asyncio.to_thread(self._starter.end_leftovers)
        channels = await asyncio.to_thread(list_enabled_channels, self._ctx.workspace_path)
        self._ctx.channel_links.only(cfg.name for cfg in channels)
        if not channels:
            log.warning("No enabled channel plugins configured")
            return
        async with self._starting:
            for cfg in channels:
                await self._launch(cfg)

    async def _stop_started(self) -> None:
        for conn in [c for c in self._connections.values() if c.started_by_core]:
            await self._stop_connection(conn)
        self._starter.stop_all()

    async def _stop_connection(self, conn: _Connection) -> None:
        try:
            await self.request(conn.extension_id, METHOD_EXTENSION_STOP, timeout=_STOP_TIMEOUT_SECONDS)
        except ExtensionRequestError as exc:  # it may be gone already: its process is ended next
            log.debug(f"Stop not answered — {conn.name}", error=exc.message)
        try:
            await conn.ws.close()
        except ConnectionClosed as exc:
            log.debug(f"Connection already closed — {conn.name}", error=str(exc))

    def _new_start_code(self, name: str) -> str:
        code = secrets.token_urlsafe(24)
        self._start_codes[name] = code
        return code

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    async def _handle_connection(self, ws: ServerConnection) -> None:
        remote = _remote_label(ws)
        try:
            extension, info = await self._sign_in(ws)
        except _Denied as denied:
            log.warning(
                f"⚠️ Extension refused — {remote} · {denied.reason}",
                message=denied.message,
            )
            await _deny(ws, denied)
            return
        except (ConnectionClosed, asyncio.TimeoutError) as exc:
            log.info(f"🔌 Extension left before signing in — {remote}", error=str(exc) or type(exc).__name__)
            return

        conn = _Connection(
            extension_id=extension.extension_id,
            name=info.name,
            kind=extension.kind,
            relays_chat=extension.relays_chat,
            started_by_core=extension.started_by_core,
            # by_alias: an ExtensionUse's answer flag is "json" on the wire (Phase 7a contract).
            info=info.model_dump(mode="json", by_alias=True),
            ws=ws,
            connected_at=datetime.now(UTC),
            remote=remote,
        )
        await self._replace_previous(conn)
        self._connections[conn.extension_id] = conn
        log.info(
            f"✅ Extension connected — {conn.name} {info.version}",
            kind=conn.kind,
            remote=remote,
            extension_id=conn.extension_id,
        )
        if conn.started_by_core:
            # A plugin starts on its settings, even empty ones: sent after every sign-in.
            tasks.keep(self._configure(conn), name=f"extension-configure-{conn.name}")
        elif not extension.enabled:
            # Switched off, yet the system started it (every installed app starts with the machine): stopped again
            tasks.keep(asyncio.to_thread(app_switch.keep_off, self._ctx.workspace_path, conn.name),
                       name=f"extension-keep-off-{conn.name}")
        if not conn.started_by_core:  # an app: its picture for the grid, when it ships a new one
            tasks.keep(app_pictures.refresh(self, self._ctx.workspace_path, conn.extension_id, conn.info),
                       name=f"extension-picture-{conn.name}")
        try:
            async for raw in ws:
                await self._handle_frame(conn, str(raw))
        except ConnectionClosed:
            pass
        finally:
            await self._forget_connection(conn)

    async def _sign_in(self, ws: ServerConnection) -> tuple[PairedExtension, ExtensionInfo]:
        nonce = generate_nonce()
        await ws.send(json.dumps({"type": EXTENSION_FRAME_CHALLENGE, "nonce": nonce}))
        raw = await asyncio.wait_for(ws.recv(), timeout=EXTENSION_AUTH_TIMEOUT_SECONDS)
        try:
            frame = json.loads(raw)
            info = ExtensionInfo.model_validate(frame.get("info") or {})
        except (json.JSONDecodeError, AttributeError, ValidationError) as exc:
            raise _Denied(EXTENSION_DENIED_BAD_FRAME, f"unreadable sign-in: {exc}") from exc

        signature = frame.get("signature")
        if not isinstance(signature, str):
            raise _Denied(EXTENSION_DENIED_BAD_FRAME, "no signature")
        kind = frame.get("type")
        workspace = self._ctx.workspace_path

        if kind == EXTENSION_FRAME_PAIR:
            extension = await self._pair(frame, info, nonce, signature)
        elif kind == EXTENSION_FRAME_AUTH:
            extension_id = frame.get("extension_id")
            if not isinstance(extension_id, str) or not extension_id:
                raise _Denied(EXTENSION_DENIED_BAD_FRAME, "no extension_id")
            found = await asyncio.to_thread(get_paired_extension, workspace, extension_id)
            if found is None or not found.public_key:
                raise _Denied(EXTENSION_DENIED_NOT_PAIRED, "unknown extension; pair it again")
            if not _signature_ok(found.public_key, nonce, signature):
                raise _Denied(EXTENSION_DENIED_BAD_SIGNATURE, "signature doesn't match the paired key")
            if info.name != found.name:
                # Fix: a sign-in could rename the app to any free name (its declaration is stored on every connect),
                # yet its rights, AI picks, LAN name and asks are keyed by that name: the name is fixed at pairing.
                # name_taken, as Pair again refuses another name: the SDK keeps the app's key and tries again later.
                raise _Denied(
                    EXTENSION_DENIED_NAME_TAKEN,
                    f"This app was paired as “{found.name}” and now calls itself “{info.name}”. An app's name is fixed "
                    "at pairing: give it its name back, or remove it in HiroLeague's Extensions and pair it anew.",
                )
            await asyncio.to_thread(
                touch_paired_extension, workspace, extension_id, info=info.model_dump(mode="json", by_alias=True)
            )
            extension = found
        else:
            raise _Denied(EXTENSION_DENIED_BAD_FRAME, f"expected pair or auth, got {kind!r}")

        approval: dict[str, Any] | None = None
        if extension.kind == KIND_APP:
            # Permissions phase 8: the approval follows the declaration just kept; the app is told what it has
            dumped_info = info.model_dump(mode="json", by_alias=True)
            if kind == EXTENSION_FRAME_AUTH:
                await asyncio.to_thread(approvals.keep, workspace, extension.extension_id, dumped_info)
            approval = await asyncio.to_thread(approvals.on_the_wire, workspace, extension.extension_id, dumped_info)
            app_asks.forget(extension.extension_id)

        if extension.started_by_core and (info.config_schema is not None or info.capabilities is not None):
            await asyncio.to_thread(self._save_descriptor, extension.name, info)

        from ..domain import core_version

        await ws.send(
            json.dumps(
                {
                    "type": EXTENSION_FRAME_WELCOME,
                    "extension_id": extension.extension_id,
                    "core": {
                        "name": "HiroLeague",
                        # Versioning: its version and build, and the release in which the kits last changed: an
                        # app says from it whether it is behind (as core.info answers)
                        **core_version.said(),
                        "workspace": self._ctx.workspace_name,
                        # Phase 7b: the admin's web port, for an extension's links into the core's admin.
                        "admin_port": self._ctx.config.admin_port,
                        "repo": CORE_REPO,  # as core.info answers
                        # The core's domain: hiro.local, or <name>.local when the house named it at setup. An app's
                        # name is <label>.<domain> (docs/site-names-design.md).
                        "domain": self._ctx.config.site_domain(),
                    },
                    # Permissions phase 8: what it is approved for, and what waits for the owner
                    **({"approval": approval} if approval is not None else {}),
                }
            )
        )
        return extension, info

    async def _pair(
        self, frame: dict[str, Any], info: ExtensionInfo, nonce: str, signature: str
    ) -> PairedExtension:
        code = frame.get("code")
        public_key = frame.get("public_key")
        if not isinstance(code, str) or not isinstance(public_key, str):
            raise _Denied(EXTENSION_DENIED_BAD_FRAME, "pairing needs a code and a public key")
        code = code.strip()
        try:
            load_public_key_b64(public_key)
        except ValueError as exc:
            raise _Denied(EXTENSION_DENIED_BAD_FRAME, f"bad public key: {exc}") from exc
        if not _signature_ok(public_key, nonce, signature):
            raise _Denied(EXTENSION_DENIED_BAD_SIGNATURE, "signature doesn't match the public key")
        dumped = info.model_dump(mode="json", by_alias=True)

        # A code this manager made: bound to one name, it pairs that channel plugin, once.
        started_code = self._start_codes.get(info.name)
        if started_code is not None and hmac.compare_digest(started_code, code):
            self._start_codes.pop(info.name, None)
            extension = await asyncio.to_thread(
                pair_started_extension, self._ctx.workspace_path, name=info.name, public_key=public_key, info=dumped
            )
            if extension is None:
                raise _Denied(EXTENSION_DENIED_NOT_PAIRED, f"no channel named {info.name!r} to pair")
            log.info(f"✅ Extension paired — {info.name}", kind=extension.kind, extension_id=extension.extension_id)
            return extension

        async with self._pairing:
            return await self._pair_by_code(code, info, public_key, dumped)

    async def _pair_by_code(
        self, code: str, info: ExtensionInfo, public_key: str, dumped: dict[str, Any]
    ) -> PairedExtension:
        """An install's code or the admin's: checked, counted and used up in one step (under ``self._pairing``)."""
        # An install's code (Installing apps, phase 5): tried before the admin's, so an installed app never uses up
        # the admin's code with wrong tries.
        workspace = self._ctx.workspace_path
        installed = await asyncio.to_thread(installs.install_for_code, workspace, code)
        if installed is not None:
            return await self._pair_installed(installed, info, public_key, dumped)

        # Else the admin's code: it pairs an app.
        session = await asyncio.to_thread(load_extension_pairing, workspace)
        if session is None or not hmac.compare_digest(session.code, code):
            self._wrong_codes += 1
            if session is not None and self._wrong_codes >= MAX_WRONG_PAIRING_CODES:
                await asyncio.to_thread(clear_extension_pairing, workspace)
                self._wrong_codes = 0
                log.warning("⚠️ Too many wrong extension pairing codes — the code was dropped")
            raise _Denied(EXTENSION_DENIED_BAD_CODE, "the pairing code is wrong or has expired")
        if session.extension_id:
            return await self._pair_again(session.extension_id, info, public_key, dumped)
        try:
            extension = await asyncio.to_thread(
                add_paired_extension, workspace, name=info.name, public_key=public_key, info=dumped
            )
        except ExtensionNameTaken as exc:
            # Checked after the code, so a guess learns nothing; the code stays for the app it was made for.
            raise _Denied(EXTENSION_DENIED_NAME_TAKEN, str(exc)) from exc
        await asyncio.to_thread(clear_extension_pairing, workspace)  # one code, one extension
        # Permissions phase 8: a new app is approved for nothing until the owner answers on the Extensions page
        await asyncio.to_thread(approvals.keep, workspace, extension.extension_id, dumped, new=True)
        self._wrong_codes = 0
        log.info(f"✅ Extension paired — {info.name}", kind=extension.kind, extension_id=extension.extension_id)
        return extension

    async def _pair_installed(
        self, installed: installs.Install, info: ExtensionInfo, public_key: str, dumped: dict[str, Any]
    ) -> PairedExtension:
        """An app the core installed pairs with its install's code: bound to its key, used once. It is approved for
        what the person approved at install that it still asks (domain/install_consent.py); anything more waits."""
        workspace = self._ctx.workspace_path
        if info.name != installed.key:
            # The code stays for the app it was made for.
            raise _Denied(EXTENSION_DENIED_NAME_TAKEN,
                          f"This code pairs the installed “{installed.key}”, but this app is “{info.name}”.")
        try:
            extension = await asyncio.to_thread(
                add_paired_extension, workspace, name=info.name, public_key=public_key, info=dumped
            )
        except ExtensionNameTaken as exc:
            raise _Denied(EXTENSION_DENIED_NAME_TAKEN, str(exc)) from exc
        approved = at_pairing(installed.consent, dumped)
        await asyncio.to_thread(approvals.write, workspace, extension.extension_id, approved)
        await asyncio.to_thread(approvals.set_declined, workspace, extension.extension_id,
                                left_off(installed.consent, dumped))
        await asyncio.to_thread(installs.code_used, workspace, installed.key)  # after the record: one code, one app
        await asyncio.to_thread(app_install.paired, workspace, installed.key)
        self._wrong_codes = 0
        log.info(f"✅ Extension paired from its install — {info.name}: approved for {len(approved)} item(s)",
                 extension_id=extension.extension_id)
        return extension

    async def _pair_again(
        self, extension_id: str, info: ExtensionInfo, public_key: str, dumped: dict[str, Any]
    ) -> PairedExtension:
        """A code made to pair one app again (Pair again, after it lost its key): only that app takes it, and its new
        key goes on its own record, so its id, name, rights, AI picks and LAN name stay."""
        workspace = self._ctx.workspace_path
        found = await asyncio.to_thread(get_paired_extension, workspace, extension_id)
        if found is None or found.kind != KIND_APP:
            await asyncio.to_thread(clear_extension_pairing, workspace)
            raise _Denied(EXTENSION_DENIED_NOT_PAIRED, "the app this code pairs again was removed meanwhile")
        if info.name != found.name:
            # The code stays for the app it was made for.
            raise _Denied(EXTENSION_DENIED_NAME_TAKEN,
                          f"This code pairs “{found.name}” again, but this app is “{info.name}”.")
        extension = await asyncio.to_thread(
            rekey_paired_extension, workspace, extension_id, public_key=public_key, info=dumped
        )
        await asyncio.to_thread(clear_extension_pairing, workspace)  # one code, one pairing
        if extension is None:
            raise _Denied(EXTENSION_DENIED_NOT_PAIRED, "the app this code pairs again was removed meanwhile")
        await asyncio.to_thread(approvals.keep, workspace, extension_id, dumped)  # its approval follows it
        self._wrong_codes = 0
        log.info(f"✅ Extension paired again — {found.name}: its rights, AI picks and name kept",
                 extension_id=extension_id)
        return extension

    def _save_descriptor(self, name: str, info: ExtensionInfo) -> None:
        """Keep a channel plugin's settings form and link steps, so the admin and the config tools draw and check them
        even while it is stopped."""
        from ..domain.channel_descriptor import ChannelDescriptor, save_channel_descriptor

        save_channel_descriptor(
            self._ctx.workspace_path,
            ChannelDescriptor(
                channel=name,
                version=info.version,
                config_schema=info.config_schema,
                capabilities=info.capabilities,
            ),
        )

    async def _configure(self, conn: _Connection) -> None:
        """Send a started extension its settings (secrets resolved from the keyring), then it starts on them."""
        from ..domain.channel_secret_store import resolve_channel_secrets

        workspace = self._ctx.workspace_path
        cfg = await asyncio.to_thread(load_channel_config, workspace, conn.name)
        payload = dict(cfg.config) if cfg else {}
        if conn.name == MANDATORY_CHANNEL_NAME:
            # Always the config's address, not a stored one: the built-in gateway's port changes with the workspace.
            payload["gateway_url"] = self._ctx.config.gateway_connect_url()
            payload.setdefault("device_id", self._ctx.config.device_id)
            payload.setdefault("ping_interval", DEFAULT_PING_INTERVAL_SECONDS)
        elif _takes_allowed_senders(conn.info):
            # Permissions phase 3: a chat channel strangers can write to (its settings declare allowed_senders) lets
            # through only the people who may talk: the core's list, sent again when people or roles change. Its own
            # list and owner number are read no more.
            payload.pop("owner_number", None)
            payload["allowed_senders"] = await asyncio.to_thread(talking_numbers, workspace)
            log.info(f"Chat channel — {conn.name}: {len(payload['allowed_senders'])} number(s) may talk to Hiro")
        # Secret markers swapped for the keyring's values right before sending: the row keeps only markers.
        payload = await asyncio.to_thread(resolve_channel_secrets, workspace, conn.name, payload)
        try:
            await self.request(
                conn.extension_id, METHOD_EXTENSION_CONFIGURE, {"config": payload}, timeout=_CONFIGURE_TIMEOUT_SECONDS
            )
        except ExtensionRequestError as exc:
            log.warning(f"⚠️ Extension didn't take its settings — {conn.name}", error=exc.message, code=exc.code)
            return
        self.channel_ready(conn.name)  # signed in and started: the replies that wait for it go now

    async def _replace_previous(self, conn: _Connection) -> None:
        # The same extension connecting twice (e.g. a restart race): the newer wins.
        prev = self._connections.get(conn.extension_id)
        if prev is None or prev.ws is conn.ws:
            return
        log.warning(f"⚠️ Extension reconnected — closing its older connection · {conn.name}")
        try:
            await prev.ws.close(code=WS_CLOSE_EXTENSION_REPLACED, reason="replaced by a newer connection")
        except Exception as exc:
            log.warning("⚠️ Couldn't close the older extension connection", error=str(exc))

    async def _forget_connection(self, conn: _Connection) -> None:
        current = self._connections.get(conn.extension_id)
        if current is not None and current.ws is conn.ws:
            del self._connections[conn.extension_id]
            for request_id, (eid, fut) in list(self._pending.items()):
                if eid == conn.extension_id and not fut.done():
                    fut.set_exception(ExtensionRequestError("not_connected", "connection closed"))
                    self._pending.pop(request_id, None)
        try:
            await asyncio.to_thread(touch_paired_extension, self._ctx.workspace_path, conn.extension_id)
        except Exception as exc:  # last_seen is informational only
            log.warning("⚠️ Couldn't record when the extension was last seen", error=str(exc))
        log.info(f"🔌 Extension disconnected — {conn.name}", extension_id=conn.extension_id)

    # ------------------------------------------------------------------
    # Frames after sign-in: one routing rule
    # ------------------------------------------------------------------

    async def _handle_frame(self, conn: _Connection, raw: str) -> None:
        try:
            data = json.loads(raw)
            msg = UnifiedMessage.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as exc:
            log.warning(f"⚠️ Unreadable message from extension — {conn.name}", error=str(exc))
            return
        if msg.routing.channel != EXTENSION_CHANNEL:
            if conn.relays_chat:
                # Someone else's frame, in its sender's lane: in order with the sender's others (a stream's chunks, a
                # file's parts), while the connection reads on. Awaited here, one slow save held up every other
                # sender's frames on the connection: every phone, on the devices gateway (Ground B, phase 6).
                sender = f"{msg.routing.sender_id or 'unknown'} on {conn.name}"
                if not self._lanes.enter(sender, self._relay_in(conn, data, msg),
                                         name=f"relay-{conn.name}-{msg.routing.id}"):
                    await self._not_kept_yet(conn, msg)
                return
            log.warning(
                f"⚠️ Frame for someone else from an extension that may not relay chat — kept as its own · {conn.name}",
                claimed_sender=msg.routing.sender_id,
                claimed_channel=msg.routing.channel,
                extension_id=conn.extension_id,
            )
        # Its own frame: the sender is who signed in, whatever the frame claims.
        msg.routing.sender_id = conn.extension_id
        msg.routing.channel = EXTENSION_CHANNEL

        if msg.message_type == MESSAGE_TYPE_RESPONSE:
            pending = self._pending.get(msg.request_id or "")
            if pending is not None and pending[0] == conn.extension_id and not pending[1].done():
                try:
                    pending[1].set_result(parse_response(msg))
                except ExtensionRequestError as exc:
                    pending[1].set_exception(exc)
        elif msg.message_type == MESSAGE_TYPE_REQUEST:
            # Answered in its own task so a slow handler doesn't hold up other frames.
            tasks.keep(self._answer(conn, msg), name=f"extension-request-{msg.request_id}")
        elif msg.message_type == MESSAGE_TYPE_EVENT and msg.event is not None:
            self._dispatch_event(conn, msg, msg.event.type, msg.event.data)
        else:
            log.warning(
                f"⚠️ Ignored a message from extension — {conn.name} · {msg.message_type}",
                extension_id=conn.extension_id,
            )

    def _dispatch_event(self, conn: _Connection, msg: UnifiedMessage, event_type: str, data: dict[str, Any]) -> None:
        # An extension's event continues its story too; its handler's task inherits it.
        with story.begin("extension.event", parent=msg.routing.metadata, area="EXTENSIONS", line=False,
                         extension=conn.name, event=event_type):
            line = log.fineinfo if event_type in _FINEINFO_EVENTS else log.info
            line(f"⬇️ Extension event — {conn.name} · {event_type}", extension_id=conn.extension_id)
            route = self._events.get(event_type)
            if route is None:
                return
            if conn.kind not in route.kinds:
                log.warning(
                    f"⚠️ Extension event refused — {conn.name} · {event_type}: not open to a {conn.kind}",
                    extension_id=conn.extension_id,
                )
                return
            tasks.keep(
                self._run_event_handler(route.handler, conn, event_type, data),
                name=f"extension-event-{event_type}",
            )

    async def _not_kept_yet(self, conn: _Connection, msg: UnifiedMessage) -> None:
        """A frame its sender's full lane refused. A chat message's tick says it isn't kept, and WhatsApp offers it
        again; a phone gets no tick, and sends it again by itself (it takes any tick as delivered). Any other frame is
        dropped: its sender asks again."""
        if msg.message_type != MESSAGE_TYPE_MESSAGE or conn.name == MANDATORY_CHANNEL_NAME:
            return
        try:
            await self._send_to(conn, EnvelopeFactory.ack_event(msg, answering=False, kept=False))
        except ConnectionClosed:
            log.info(f"🔌 Couldn't answer not kept yet, connection closed — {conn.name}", msg_id=msg.routing.id)

    async def _relay_in(self, conn: _Connection, data: dict[str, Any], msg: UnifiedMessage) -> None:
        """A frame a channel plugin relays for someone else: to chat (the communication manager), as a step of the
        message's story."""
        sender_id = msg.routing.sender_id or ""
        # Every frame a phone sends passes here: the passes are asked in memory (Ground B phase 2).
        if conn.name == MANDATORY_CHANNEL_NAME and not await self._ctx.device_passes.allows(sender_id):
            # A device no longer paired (removed in the admin, or past its pass): the gateway cuts it off too; this
            # holds when a gateway run elsewhere doesn't.
            log.warning(f"⚠️ {LOG_IN} Refused — {sender_id or 'unknown'} is not a paired device", channel=conn.name)
            return
        if conn.name == MANDATORY_CHANNEL_NAME:
            # A device that writes is connected: the gateway announces a device only when it connects, so after the
            # core restarts this is how the core learns who is on (Permissions phase 3: replies go to them)
            self._ctx.device_targeting.connected(sender_id)
            # A device in use keeps its pass (Ground B phase 2, Q3)
            self._ctx.device_passes.seen(sender_id)
        device = self._device_label(sender_id) if sender_id else "unknown"
        # The resolved name rides along so downstream components can log it.
        routing_meta = data.setdefault("routing", {}).setdefault("metadata", {})
        routing_meta["device_name"] = device
        # The server receiving it is a timed step of the message's story (continued from the plugin's, in the
        # metadata); the agent's run and the replies it queues are steps under it.
        try:
            story_msg_id = unified_message_log_scope(msg, direction="inbound")[1]
        except ValueError:  # a frame of no message's story: its "Received" line still says what it was
            story_msg_id = None
        with message_story.hop("server.receive", routing_meta, story_msg_id, area="EXTENSIONS"):
            _log_received(conn.name, device, msg)
            if self._on_chat is None:
                return
            try:
                await self._on_chat(data)
            except Exception as exc:
                log.error(f"❌ {LOG_IN} chat handler error — {device}", channel=conn.name, error=str(exc), exc_info=True)

    async def _answer(self, conn: _Connection, msg: UnifiedMessage) -> None:
        parsed = parse_request(msg)
        method = parsed[0] if parsed else "<unreadable>"
        # The extension's request continues the story its frame carries (a page request, a camera check...): every line
        # the handler logs here (the AI ask, an ask passed on to another app) carries its story id, and a request the
        # core sends on (extensions.ask) carries it further (build_request).
        # An app's log lines (logs.send) come every few seconds while it logs: answered without a line of their own,
        # or the core's log would hold a line for every batch of every app's.
        quiet = method in _QUIET_METHODS
        with story.begin("extension.request", parent=msg.routing.metadata, area="EXTENSIONS",
                         level=DEBUG if quiet else FINEINFO, extension=conn.name, method=method):
            (log.debug if quiet else log.info)(f"⬇️ Extension request — {conn.name} · {method}",
                                               extension_id=conn.extension_id)
            send = partial(self._send_to, conn)
            try:
                response = await self._request_handler.handle(
                    msg, emit_outbound=send, caller=_CALLER_OF_KIND.get(conn.kind, CALLER_EXTENSION)
                )
                if response is not None:
                    await send(response)
            except ConnectionClosed:
                log.info(f"🔌 Couldn't answer extension, connection closed — {conn.name} · {method}")
            except Exception as exc:
                log.error(
                    f"❌ Extension request failed — {conn.name} · {method}",
                    error=str(exc),
                    exc_info=True,
                )

    async def _send_to(self, conn: _Connection, out: UnifiedMessage) -> None:
        await conn.ws.send(out.model_dump_json())

    async def _run_event_handler(
        self, handler: EventHandler, conn: _Connection, event_type: str, data: dict[str, Any]
    ) -> None:
        try:
            await handler(conn.extension_id, event_type, data)
        except Exception as exc:
            log.error(
                f"❌ Extension event handler failed — {conn.name} · {event_type}",
                error=str(exc),
                exc_info=True,
            )

    def _device_label(self, device_id: str) -> str:
        """A paired device's name when set, else its id (compact for narrow log views)."""
        return self._ctx.device_names.resolve(device_id)


def _log_received(channel: str, device: str, um: UnifiedMessage) -> None:
    """The line for a relayed frame coming in: who, what kind, and (for a message) whether a voice reply is asked."""
    vr_suffix = ""
    vr_extras: dict[str, Any] = {}
    if um.message_type == MESSAGE_TYPE_MESSAGE:
        vr_on = routing_requests_voice_reply(um.routing.metadata)
        vr_suffix = " · voice_reply=yes" if vr_on else " · voice_reply=no"
        vr_extras["voice_reply_requested"] = vr_on
    sd, smid, smeth, stpv, stcl, stsub = unified_message_log_scope(um, direction="inbound")
    with log_scope(device_id=sd, msg_id=smid, method=smeth, text_preview=stpv, traffic_class=stcl,
                   traffic_subclass=stsub):
        log.info(f"{LOG_IN} Received — {device} · {comm_kind(um)}{vr_suffix}", **comm_extras(um, channel=channel,
                                                                                              **vr_extras))


def _log_sent(channel: str, message: dict[str, Any], device_label: Callable[[str], str]) -> None:
    routing = message.get("routing", {}) if isinstance(message, dict) else {}
    # Who it is for: its recipient, or for a reply (which names none) the sender of the message it answers
    peer = routing.get("recipient_id", "") or (routing.get("metadata") or {}).get(REPLY_TO_PEER_KEY, "")
    device = device_label(peer) if peer else "unknown"
    try:
        um = UnifiedMessage.model_validate(message)
    except ValidationError:
        log.info(f"{LOG_OUT} Sent — ({channel}) · {device}", msg_id=routing.get("id", "-"))
        return
    sd, smid, smeth, stpv, stcl, stsub = unified_message_log_scope(um, direction="outbound")
    with log_scope(device_id=sd, msg_id=smid, method=smeth, text_preview=stpv, traffic_class=stcl,
                   traffic_subclass=stsub):
        # Stream chunks are per-chunk noise: logged once at the owning STREAM_SEND layer.
        sent = log.fineinfo if um.message_type == MESSAGE_TYPE_STREAM else log.info
        sent(f"{LOG_OUT} Sent — ({channel}) · {device} · {comm_kind(um)}", **comm_extras(um))


def _signature_ok(public_key_b64: str, nonce: str, signature: str) -> bool:
    try:
        key = load_public_key_b64(public_key_b64)
        return verify_signature(key, bytes.fromhex(nonce), signature)
    except ValueError:
        return False


def _remote_label(ws: ServerConnection) -> str:
    addr = getattr(ws, "remote_address", None)
    if isinstance(addr, tuple) and len(addr) >= 2:
        return f"{addr[0]}:{addr[1]}"
    return str(addr or "?")


async def _deny(ws: ServerConnection, denied: _Denied) -> None:
    try:
        await ws.send(json.dumps({"type": EXTENSION_FRAME_DENIED, "reason": denied.reason, "message": denied.message}))
        await ws.close(code=WS_CLOSE_EXTENSION_DENIED, reason=denied.reason)
    except ConnectionClosed:
        pass
