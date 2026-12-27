"""WhatsAppChannel — the ChannelPlugin the extension manager starts (through the SDK's PluginRunner).

Phase 1: link the account via QR, persist the session, and log inbound messages.
Routing inbound → agent and sending replies arrive in Phase 2; audio in P6/P7.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hiro_channel_sdk import message_story
from hiro_channel_sdk.base import (
    ChannelCallNotSupported,
    ChannelCallRefused,
    ChannelNotSent,
    ChannelPlugin,
    ChannelRefused,
)
from hiro_channel_sdk.capabilities import (
    ACTION_LOGOUT,
    ACTION_RECONNECT,
    PAIRING_QR,
    ChannelCapabilities,
)
from hiro_channel_sdk.constants import (
    AUDIO_WORDS_BESIDE,
    CONTENT_TYPE_AUDIO,
    CONTENT_TYPE_LINK_CARD,
    EVENT_CHANNEL_SENT_AS,
    EVENT_DATA_ANSWERING,
    EVENT_DATA_EMOJI,
    EVENT_DATA_KEPT,
    EVENT_TYPE_MESSAGE_EMOJI,
    EVENT_TYPE_MESSAGE_RECEIVED,
    EVENT_TYPE_MESSAGE_VOICED,
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
    METADATA_REPLY_TO,
    WHATSAPP_CALL_CHECK,
    WHATSAPP_CALL_REACT,
    WHATSAPP_CALL_SEND,
    WHATSAPP_ERROR_FAILED,
    WHATSAPP_ERROR_NOT_CONNECTED,
    WHATSAPP_MESSAGE_ID_PREFIX,
)
from hiro_channel_sdk.models import (
    ChannelInfo,
    ContentItem,
    EventPayload,
    MessageRouting,
    UnifiedMessage,
)
from hiro_commons import tasks
from hiro_commons.log import Logger

from . import __version__
from .audio import TranscodeError, ensure_ffmpeg_on_path, transcode_to_ogg_opus
from .config import WhatsAppChannelConfig
from .held import Held, HeldMessages
from .wa_client import LinkCard, Quote, WhatsAppBridge, WhatsAppNotConnected, set_library_log_level

# Onboarding lifecycle states (design §6.3) surfaced to the admin UI, ordered
# most-preliminary → ready.
_STATE_MACHINE = [
    "installed",
    "enabled",
    "spawned",
    "connected",
    "paired",
    "ready",
]

log = Logger.get("WHATSAPP")

# A message the core answered "not kept yet" (its sender's lane was full) goes again after this long
_HAND_AGAIN_AFTER_S = 5.0

# The inbound message's WhatsApp id, carried in its routing metadata (the core's tick copies it back)
WA_MSG_ID_METADATA_KEY = "wa_msg_id"

# Home-dir fallback used only when the plugin wasn't told its workspace (no
# --log-dir). Normally the session lives in the workspace (see _default_session).
_HOME_SESSION_DB = Path.home() / ".hiro" / "whatsapp" / "session.db"


class WhatsAppChannel(ChannelPlugin):
    """WhatsApp channel backed by neonize (whatsmeow multi-device)."""

    def __init__(self, log_dir: str = "") -> None:
        self._log_dir = log_dir
        self._config: dict[str, Any] = {}
        self._bridge: WhatsAppBridge | None = None
        self._task: asyncio.Task[None] | None = None
        self._ffmpeg_task: asyncio.Task[bool] | None = None
        self._session_db: str = ""
        self._held: HeldMessages | None = None  # handed to the core, not kept by it yet
        # Replies whose voice note went and whose lines beside it didn't, by the reply's id: those lines, still to send
        self._beside_left: dict[str, str] = {}
        # Config-driven policy (P3). Defaults: accept everyone, send read receipts.
        self._allowed_senders: set[str] = set()
        self._send_read_receipts: bool = True
        # P7: relay TTS replies as WhatsApp voice notes. On by default — if the
        # character speaks (TTS ran), WhatsApp gets the voice note too.
        self._audio_out: bool = True

    @property
    def info(self) -> ChannelInfo:
        return ChannelInfo(
            name="whatsapp",
            version=__version__,
            description="WhatsApp channel (neonize / whatsmeow multi-device).",
            # §5.1 — ship the config schema so the server validates writes and the
            # admin UI renders the settings form without importing this package.
            config_schema=WhatsAppChannelConfig.model_json_schema(),
            # §5.2 — WhatsApp links via QR, supports log out / reconnect, and reports
            # a live connection status through the whatsapp.status event.
            capabilities=ChannelCapabilities(
                pairing=PAIRING_QR,
                actions=[ACTION_LOGOUT, ACTION_RECONNECT],
                live_status=True,
                state_machine=_STATE_MACHINE,
            ).model_dump(),
        )

    def _default_session(self) -> Path:
        # The extension manager passes --log-dir = <workspace>/logs, so the workspace
        # is its parent — keep the WhatsApp session inside the workspace.
        if self._log_dir:
            return Path(self._log_dir).parent / "channels" / "whatsapp" / "session.db"
        return _HOME_SESSION_DB

    async def on_configure(self, config: dict[str, Any]) -> None:
        self._config = dict(config or {})
        self._send_read_receipts = bool(self._config.get("send_read_receipts", True))
        self._audio_out = bool(self._config.get("audio_out", True))
        # The WhatsApp library's own lines in this channel's log (a diagnosis setting), from the next connection on.
        set_library_log_level(str(self._config.get("whatsmeow_log_level") or ""))
        # Allow-list is CLOSED by default (security): only the numbers the core sends, the people who may talk to
        # Hiro (Permissions phase 3: the core keeps the list, from People and Roles, and checks each message again).
        raw_allowed = self._config.get("allowed_senders") or []
        self._allowed_senders = {_normalize_number(str(s)) for s in raw_allowed if str(s).strip()}
        # on_configure is also called on a live re-push (settings saved while running),
        # so apply anything the running bridge caches. The allow-list / audio_out
        # are read live from self.* at message time, but read-receipts is held by the
        # bridge — update it so a settings change takes effect without a restart.
        if self._bridge is not None:
            self._bridge.set_send_read_receipts(self._send_read_receipts)
        if not self._allowed_senders:
            log.warning(
                "⚠️ WhatsApp allow-list is empty — NO senders permitted. Give a person a WhatsApp number on People, "
                "and a role that may talk to Hiro."
            )
        log.info(
            "WhatsApp channel configured",
            keys=sorted(self._config.keys()),
            allowed=len(self._allowed_senders),
            read_receipts=self._send_read_receipts,
            audio_out=self._audio_out,
            library_log_level=str(self._config.get("whatsmeow_log_level") or "WARNING"),
        )

    async def on_start(self) -> None:
        self._session_db = str(self._config.get("session_db_path") or self._default_session())
        log.info("🔌 Starting WhatsApp channel", session_db=self._session_db)
        # Provision ffmpeg/ffprobe (needed for outbound voice) in the background so
        # a first-run binary download never delays startup or QR pairing. The first
        # voice reply can only happen after the user messages in, so there's ample
        # time; if it fails, voice falls back to sending audio as a file.
        if self._audio_out:
            self._ffmpeg_task = asyncio.create_task(ensure_ffmpeg_on_path())
        await self._open_held()  # before WhatsApp starts handing messages over, so every one it hands over is held
        self._bridge = WhatsAppBridge(
            self._session_db,
            on_qr=self._handle_qr,
            on_status=self._handle_status,
            on_message=self._handle_inbound,
            send_read_receipts=self._send_read_receipts,
        )
        # Run the client loop in the background so on_start returns and the
        # runner keeps servicing its connection to the core.
        self._task = asyncio.create_task(self._bridge.run())
        await self._hand_held_again()

    async def _open_held(self) -> None:
        """The held messages, in a file beside the session (inside the workspace: the backup takes it)."""
        path = Path(self._session_db).parent / "held.json"
        if self._held is None or self._held.path != path:
            self._held = HeldMessages(path)
            await self._held.load()

    async def _hand_held_again(self) -> None:
        """At each sign-in (on_start runs after every one), the messages the core hasn't kept go again (Ground B,
        phase 6): WhatsApp had confirmed them, and the plugin wasn't connected or the core stopped before saving."""
        held = self._held.all() if self._held is not None else []
        if not held:
            return
        log.info(f"⬇️ WhatsApp hands the core {len(held)} message(s) it hasn't kept again", held=len(held))
        for message in held:
            await self._hand_held(message)

    async def _hand_held(self, message: Held) -> None:
        """A held message goes again: read again from WhatsApp's message as taken, so one a plugin failed to read goes
        once a fixed plugin reads it; a frame the release before this one held goes as it is."""
        if message.frame is not None:
            await self.emit(UnifiedMessage.model_validate(message.frame))
        elif message.inbound is not None:
            await self._handle_inbound(message.inbound)

    async def on_stop(self) -> None:
        log.info("Stopping WhatsApp channel")
        if self._bridge is not None:
            await self._bridge.stop()
        if self._ffmpeg_task is not None and not self._ffmpeg_task.done():
            self._ffmpeg_task.cancel()  # abandon an in-flight ffmpeg download on shutdown
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def on_event(self, event: str, data: dict[str, Any]) -> None:
        # Generic admin-driven actions (§5.4): log out / re-pair or force reconnect.
        # Action names are declared in ChannelCapabilities.actions and arrive as
        # channel.<action> events.
        if self._bridge is None:
            return
        if event == "channel.logout":
            await self._bridge.logout()
        elif event == "channel.reconnect":
            await self._bridge.reconnect()

    async def on_call(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        # Requests the core waits on (Phase 4: an extension's sends, e.g. HomeHiro's
        # alerts). Unlike send(), a failure is answered, never skipped silently.
        if name == WHATSAPP_CALL_SEND:
            return await self._call_send(params)
        if name == WHATSAPP_CALL_CHECK:
            return await self._call_check(params)
        if name == WHATSAPP_CALL_REACT:
            return await self._call_react(params)
        raise ChannelCallNotSupported(name)

    async def _call_send(self, params: dict[str, Any]) -> dict[str, Any]:
        bridge = self._require_bridge()
        to = str(params.get("to") or "").strip()
        if not to:
            raise ChannelCallRefused("invalid_params", "Who to send to is missing")
        # Decoded before the send, so bad input is "invalid_params", not "failed".
        image = _b64_param(params, "image_b64")
        voice = _b64_param(params, "voice_b64")
        waveform = _b64_param(params, "waveform_b64") or b""
        card = _link_card(params.get("card"))
        try:
            sent = await bridge.send_for_extension(
                to,
                text=str(params.get("text") or ""),
                image=image,
                voice=voice,
                voice_seconds=float(params.get("voice_seconds") or 0),
                waveform=waveform,
                card=card,
            )
        except WhatsAppNotConnected as exc:
            raise ChannelCallRefused(WHATSAPP_ERROR_NOT_CONNECTED, str(exc)) from exc
        except ValueError as exc:
            raise ChannelCallRefused("invalid_params", str(exc)) from exc
        except Exception as exc:  # WhatsApp refused or the send failed: say so
            log.error(f"❌ WhatsApp send for an extension failed — {to}", error=str(exc), exc_info=True)
            raise ChannelCallRefused(WHATSAPP_ERROR_FAILED, f"WhatsApp didn't send it: {exc}") from exc
        await self._say_sent_as(str(params.get("message_id") or ""), [sent])
        return {"sent": True}

    async def _call_react(self, params: dict[str, Any]) -> dict[str, Any]:
        """Hiro's emoji on a message the person sent on WhatsApp."""
        bridge = self._require_bridge()
        to, message_id = str(params.get("to") or "").strip(), str(params.get("message_id") or "")
        emoji = str(params.get("emoji") or "")
        if not to or not emoji or not message_id.startswith(WHATSAPP_MESSAGE_ID_PREFIX):
            raise ChannelCallRefused("invalid_params", "A reaction needs a chat, a WhatsApp message and an emoji")
        try:
            await bridge.react(to, message_id.removeprefix(WHATSAPP_MESSAGE_ID_PREFIX), emoji)
        except WhatsAppNotConnected as exc:
            raise ChannelCallRefused(WHATSAPP_ERROR_NOT_CONNECTED, str(exc)) from exc
        except Exception as exc:  # WhatsApp refused it: the core says so, and the words go without it
            raise ChannelCallRefused(WHATSAPP_ERROR_FAILED, f"WhatsApp didn't take the emoji: {exc}") from exc
        return {"sent": True}

    async def _say_sent_as(self, message_id: str, sent: list[str]) -> None:
        """Tell the core the ids WhatsApp gave a message of Hiro's (its words, its voice note): a person's reply to it
        or emoji on it names one of them. Never raises: the message has gone, and an error here would send it again."""
        ids = [f"{WHATSAPP_MESSAGE_ID_PREFIX}{one}" for one in sent if one]
        if not message_id or not ids:
            return
        try:
            await self.emit_event(EVENT_CHANNEL_SENT_AS, {"message_id": message_id, "ids": ids})
        except Exception as exc:
            log.warning("⚠️ The core wasn't told a message's WhatsApp id — a reply to it or an emoji on it won't find it",
                        msg_id=message_id, error=str(exc))

    async def _call_check(self, params: dict[str, Any]) -> dict[str, Any]:
        bridge = self._require_bridge()
        numbers = [str(n).strip() for n in params.get("numbers") or [] if str(n).strip()]
        if not numbers:
            raise ChannelCallRefused("invalid_params", "No numbers to check")
        try:
            answers = await bridge.check_numbers(numbers)
        except WhatsAppNotConnected as exc:
            raise ChannelCallRefused(WHATSAPP_ERROR_NOT_CONNECTED, str(exc)) from exc
        except Exception as exc:
            log.error("❌ WhatsApp number check failed", error=str(exc), exc_info=True)
            raise ChannelCallRefused(WHATSAPP_ERROR_FAILED, f"WhatsApp didn't answer the check: {exc}") from exc
        return {"answers": answers}

    def _require_bridge(self) -> WhatsAppBridge:
        if self._bridge is None:
            raise ChannelCallRefused(WHATSAPP_ERROR_NOT_CONNECTED, "WhatsApp hasn't started yet")
        return self._bridge

    async def send(self, message: UnifiedMessage) -> None:
        # Outbound dispatch. A reply arrives as a "message" (text) and, when the
        # character has TTS, additionally as an "event" (message.voiced) carrying
        # the spoken audio — P2 handles the former, P7 the latter.
        if self._bridge is None:
            log.warning("⚠️ WhatsApp send skipped — bridge not started")
            return
        # Reply target: the server's reply envelope leaves recipient_id unset
        # (broadcast) but copies inbound metadata — so the WhatsApp chat JID we
        # stashed on the inbound message round-trips back here.
        jid = _reply_jid(message)
        if not jid:
            log.warning("⚠️ WhatsApp send skipped — no reply target", kind=message.message_type)
            return
        if message.message_type == MESSAGE_TYPE_EVENT:
            await self._send_event(message, jid)
        elif message.message_type == MESSAGE_TYPE_MESSAGE:
            await self._send_text_message(message, jid)

    async def deliver(self, message: UnifiedMessage) -> None:
        """A reply the core hands over as a call (Ground B, phase 6): answered taken once WhatsApp took it. Offline is
        "not sent now" (the core sends it again when WhatsApp is back); a chat WhatsApp refuses for good (blocked, not
        on WhatsApp), or a reply with no chat to go to, is refused, never sent again."""
        if message.message_type != MESSAGE_TYPE_MESSAGE:
            await self.send(message)
            return
        if self._bridge is None:
            raise ChannelNotSent("WhatsApp hasn't started yet")
        jid = _reply_jid(message)
        text = _first_text_body(message.content)
        if not jid or not text:
            raise ChannelRefused("no WhatsApp chat to reply to" if not jid else "no text to send")
        voice = _voice_in(message.content) if self._audio_out else None
        quote = _quote_in(message)
        reply_id = message.routing.id
        if reply_id in self._beside_left:
            # A fix: the core hands all the words over again, and its voice note has been heard: only the rest goes
            text, voice, quote = self._beside_left[reply_id], None, None
        sent: list[str] = []
        try:
            spoken = await self._deliver_voice(voice, jid, quote) if voice is not None else None
            if spoken is not None and voice is not None:
                await self._say_sent_as(reply_id, [spoken])
                text = str(voice.metadata.get(AUDIO_WORDS_BESIDE) or "")
                if text:
                    self._beside_left[reply_id] = text
                quote = None  # the voice note shows it
            if text:
                sent.append(await self._bridge.deliver_text(jid, text, _card_in(message.content), quote))
        except WhatsAppNotConnected as exc:
            raise ChannelNotSent(str(exc)) from exc
        except Exception as exc:  # WhatsApp refused it, after the send's own retry: for good, or for now
            if _refused_for_good(exc):
                self._beside_left.pop(reply_id, None)
                raise ChannelRefused(f"WhatsApp refused the chat: {exc}") from exc
            log.warning(f"⚠️ WhatsApp didn't send the reply — {jid}; the core sends it again when WhatsApp is back",
                        error=str(exc))
            raise ChannelNotSent(f"WhatsApp didn't send it: {exc}") from exc
        self._beside_left.pop(reply_id, None)
        if text:
            log.info(f"⬆️ WhatsApp sent — {jid} · text", preview=text[:80])
        self._read_answered(message)
        await self._say_sent_as(reply_id, sent)

    async def _deliver_voice(self, voice: ContentItem, jid: str, quote: Quote | None) -> str | None:
        """The voice note that stands for a reply's words, as WhatsApp's id of it ("" when it isn't known); None when it
        can't be made or sent, and the words go instead. Raises ``WhatsAppNotConnected`` while offline: the core sends
        the reply's words once WhatsApp is back."""
        try:
            ogg = await transcode_to_ogg_opus(base64.b64decode(voice.body, validate=True))
            sent = await self._bridge.deliver_audio(jid, ogg, quote)
        except WhatsAppNotConnected:
            raise
        except Exception as exc:  # it couldn't be made, or WhatsApp refused it: the reply's words go; logged
            log.warning(f"⚠️ WhatsApp voice note not sent — {jid}; the reply goes as text", error=str(exc))
            return None
        log.info(f"⬆️ WhatsApp sent — {jid} · voice", size=len(ogg))
        return sent

    async def _send_text_message(self, message: UnifiedMessage, jid: str) -> None:
        text = _first_text_body(message.content)
        if not text:
            log.warning("⚠️ WhatsApp send skipped — no text body", jid=jid)
            return
        sent = await self._bridge.send_text(jid, text)
        log.info(f"⬆️ WhatsApp sent — {jid} · text", preview=text[:80])
        self._read_answered(message)
        await self._say_sent_as(message.routing.id, [sent])

    async def _send_event(self, message: UnifiedMessage, jid: str) -> None:
        # message.received (the core's tick) marks the message read when Hiro answers it; message.voiced is a voice
        # reply. Other events (transcribed) are device-facing modality mirrors, no-ops here.
        event = message.event
        if event is not None and event.type == EVENT_TYPE_MESSAGE_RECEIVED:
            await self._on_core_tick(message, event)
            return
        if event is None or event.type != EVENT_TYPE_MESSAGE_VOICED:
            return
        if not self._audio_out:
            log.info("WhatsApp voice reply suppressed — audio_out disabled", jid=jid)
            return
        await self._send_voice_note(event, jid)

    async def _on_core_tick(self, message: UnifiedMessage, event: EventPayload) -> None:
        if not event.data.get(EVENT_DATA_KEPT, True):
            # Not kept yet (its sender's lane was full, or the save failed): held still, it goes again in a moment;
            # it stays unread until the core keeps and answers it
            if event.ref_id:
                tasks.keep(self._hand_again_later(event.ref_id), name=f"whatsapp-again-{event.ref_id}")
            return
        if self._held is not None and event.ref_id:
            await self._held.release(event.ref_id)
        wa_msg_id = str(message.routing.metadata.get(WA_MSG_ID_METADATA_KEY) or "")
        if not wa_msg_id or self._bridge is None:
            return
        # Hiro answers it: blue ticks when its reply is relayed (_read_answered), not now: the turn can still fail
        # (Ground B, phase 6). One the core reports as missed stays unread.
        if not event.data.get(EVENT_DATA_ANSWERING, True):
            self._bridge.forget_unread(wa_msg_id)

    def _read_answered(self, message: UnifiedMessage) -> None:
        """The reply went: the message it answers gets its blue ticks (the reply carries its WhatsApp id)."""
        wa_msg_id = str(message.routing.metadata.get(WA_MSG_ID_METADATA_KEY) or "")
        if wa_msg_id and self._bridge is not None:
            self._bridge.mark_read(wa_msg_id)

    async def _hand_again_later(self, msg_id: str) -> None:
        """A message the core answered not kept yet goes again after a moment, while it is still held."""
        await asyncio.sleep(_HAND_AGAIN_AFTER_S)
        message = self._held.get(msg_id) if self._held is not None else None
        if message is None:
            return
        log.info("⬇️ WhatsApp hands the core again a message it didn't keep yet", msg_id=msg_id)
        await self._hand_held(message)

    async def _send_voice_note(self, event: EventPayload, jid: str) -> None:
        audio_b64 = str(event.data.get("audio") or "")
        if not audio_b64:
            log.warning("⚠️ WhatsApp voiced event carried no audio", jid=jid)
            return
        try:
            mp3 = base64.b64decode(audio_b64)
        except (ValueError, binascii.Error) as exc:
            log.warning("⚠️ WhatsApp voiced audio was not valid base64", error=str(exc))
            return
        # A native voice-note bubble requires OGG/Opus + PTT (design §9); the TTS
        # pipeline yields MP3, so transcode. On failure, fall back to a file so the
        # user still hears the reply (just not as a voice bubble).
        try:
            ogg = await transcode_to_ogg_opus(mp3)
        except TranscodeError as exc:
            log.warning(
                "⚠️ WhatsApp voice transcode failed — sending audio as file",
                error=str(exc),
                jid=jid,
            )
            await self._send_voice_fallback(mp3, event, jid)
            return
        sent = await self._bridge.send_audio(jid, ogg, ptt=True)
        log.info(f"⬆️ WhatsApp sent — {jid} · voice", size=len(ogg))
        await self._say_sent_as(str(event.ref_id or ""), [sent])

    async def _send_voice_fallback(self, mp3: bytes, event: EventPayload, jid: str) -> None:
        mime = str(event.data.get("mime_type") or "audio/mpeg")
        ext = "mp3" if "mpeg" in mime else "ogg"
        try:
            await self._bridge.send_document(jid, mp3, filename=f"reply.{ext}", mimetype=mime)
            log.info(f"⬆️ WhatsApp sent — {jid} · voice (file fallback)", size=len(mp3))
        except Exception as exc:  # external send boundary — surface, don't crash send()
            log.error("❌ WhatsApp voice fallback failed", error=str(exc), exc_info=True, jid=jid)

    # -- bridge callbacks --------------------------------------------------

    async def _handle_qr(self, code: str) -> None:
        # No Admin UI yet (that's P4). ASCII-in-a-log is unreliable to scan and the
        # code rotates every ~20s, so also write a clean PNG (overwritten each
        # rotation) the user can open and scan. Emit the raw code for the future UI.
        png_path = self._write_qr_png(code)
        if png_path:
            log.info(f"📱 Scan the WhatsApp QR image to link the account → {png_path}")
        else:
            ascii_qr = _render_ascii_qr(code)
            if ascii_qr:
                log.info(f"📱 Scan this WhatsApp QR to link the account:\n{ascii_qr}")
        # §5.4 — generic pairing event; `kind` tells the UI how to render it (QR here).
        await self.emit_event("channel.pairing", {"kind": "qr", "qr": code})

    def _write_qr_png(self, code: str) -> str:
        """Write the current QR to ``<session dir>/qr.png``; empty str on failure."""
        try:
            import qrcode  # optional dep declared in pyproject

            path = Path(self._session_db).parent / "qr.png"
            qrcode.make(code).save(str(path))
            return str(path)
        except Exception as exc:  # image write is a convenience, never fatal
            log.warning("⚠️ Could not write QR png", error=str(exc))
            return ""

    async def _handle_status(self, state: str, detail: dict[str, Any]) -> None:
        log.info(f"WhatsApp status — {state}", **detail)
        # §5.4 — generic connection-status event (channel name injected server-side).
        await self.emit_event("channel.status", {"state": state, **detail})

    async def _handle_inbound(self, inbound: dict[str, Any]) -> None:
        # Hiro answers one-to-one messages only: a message in a group is ignored (Michel's decision, Permissions
        # phase 3; groups get a design of their own)
        msg_id = _held_id(inbound)
        if inbound.get("is_group"):
            log.info("WhatsApp inbound ignored — a group message", chat=inbound.get("chat_jid"))
            await self._release(msg_id)
            return
        # Allow-list is closed by default: only explicitly permitted numbers reach
        # the agent (unknown/LID-only senders with no phone match are dropped).
        pn = _normalize_number(inbound.get("sender_pn", ""))
        if pn not in self._allowed_senders:
            log.info(
                "WhatsApp inbound ignored — sender not permitted (allow-list closed)",
                sender=inbound.get("sender_jid"),
                allowed=len(self._allowed_senders),
            )
            await self._release(msg_id)  # one held before its sender was taken off the list goes too
            return
        kind = "emoji" if inbound.get("reaction") else "voice" if inbound.get("has_audio") else "text"
        preview = inbound.get("text", "")[:80]
        log.info(
            f"⬇️ WhatsApp received — {inbound.get('pushname') or inbound.get('sender_user')} · {kind}",
            preview=preview,
            sender=inbound.get("sender_jid"),
            msg_id=inbound.get("msg_id"),
        )
        # Held as taken, before it is read (Ground B, phase 6): WhatsApp has confirmed it already, so a message the
        # plugin fails to read stays held and goes again at the next sign-in
        if self._held is not None and msg_id:
            await self._held.hold(msg_id, inbound)
        try:
            um = self._read_inbound(inbound, kind)
        except Exception:  # anything in the reading: the message stays held, said with its traceback
            log.error("❌ WhatsApp message couldn't be read — held, handed again at the next sign-in", msg_id=msg_id,
                      exc_info=True)
            return
        if um is None:
            await self._release(msg_id)
            return
        if um.message_type == MESSAGE_TYPE_EVENT:
            await self.emit(um)  # an emoji: kept by the core, and no turn follows it, so it starts no story
            return
        # The message's story starts here (the logging plan): its id is the message's own, and the frame carries this
        # step on to the core, as the devices plugin's does
        with message_story.hop("whatsapp.receive", um.routing.metadata, um.routing.id, area="WHATSAPP", kind=kind):
            await self.emit(um)

    async def _release(self, msg_id: str) -> None:
        if self._held is not None and msg_id:
            await self._held.release(msg_id)

    def _read_inbound(self, inbound: dict[str, Any], kind: str) -> UnifiedMessage | None:
        """WhatsApp's message as the core's frame: a message, or the event of an emoji put on one. None when it has no
        text, audio or emoji (ignored, said)."""
        text = inbound.get("text") or ""
        reaction = inbound.get("reaction") or {}
        content: ContentItem | None = None
        # Build the content item: a voice note (P6) → audio, otherwise text. The
        # server's STT node transcribes audio; anything else with no text is dropped.
        if inbound.get("audio_b64"):
            content = ContentItem(
                content_type="audio",
                body=inbound["audio_b64"],
                metadata={
                    "mime_type": inbound.get("audio_mime", "audio/ogg"),
                    "duration_ms": int(inbound.get("audio_seconds", 0)) * 1000,
                    "size": inbound.get("audio_size", 0),
                },
            )
        elif text:
            content = ContentItem(content_type="text", body=text)
        elif not reaction:
            log.info("WhatsApp message ignored — no text or audio", kind=kind)
            return None
        metadata: dict[str, Any] = {
            # Round-trip the reply target JID so the reply's send() can address it —
            # the server copies inbound metadata onto the outbound reply. reply_jid
            # prefers the phone-number JID over LID (see wa_client).
            "wa_chat_jid": inbound.get("reply_jid") or inbound.get("chat_jid", ""),
            # WhatsApp's own id: the core's tick names the message by it, so it is marked read once Hiro answers it
            WA_MSG_ID_METADATA_KEY: inbound.get("msg_id", ""),
        }
        # The sender's number (digits): the core finds the person by it (people.whatsapp), whose conversation and
        # memory the turn uses (Permissions phase 3). The sender id is WhatsApp's own, often a LID, not the number.
        if sender_number := _normalize_number(inbound.get("sender_pn", "")):
            metadata["sender_number"] = sender_number
        if content is not None and (quoted := inbound.get("quoted")):
            metadata[METADATA_REPLY_TO] = _reply_to(quoted, inbound)
        routing = MessageRouting(
            channel="whatsapp",
            direction="inbound",
            sender_id=inbound.get("sender_jid", ""),
            recipient_id="server",
            metadata=metadata,
        )
        if msg_id := _held_id(inbound):
            # WhatsApp's own id names the message, so one it hands over twice (after a reconnect) is kept and answered
            # once: the core never answers an id it has already
            routing.id = msg_id
        if sent_at := int(inbound.get("sent_at") or 0):
            # When the person sent it, not when it reached us: WhatsApp holds messages while the core is off and hands
            # them over at its start, and the core answers only recent ones (Michel, Dec 3, 2026)
            routing.timestamp = datetime.fromtimestamp(sent_at, timezone.utc)
        if content is None:
            return UnifiedMessage(message_type=MESSAGE_TYPE_EVENT, routing=routing, event=EventPayload(
                type=EVENT_TYPE_MESSAGE_EMOJI, ref_id=f"{WHATSAPP_MESSAGE_ID_PREFIX}{reaction.get('id', '')}",
                data={EVENT_DATA_EMOJI: reaction.get("emoji", "")}))
        return UnifiedMessage(routing=routing, content=[content])


def _reply_to(quoted: dict[str, str], inbound: dict[str, Any]) -> dict[str, str]:
    """The message a person's message quotes, as the core names it. In a one-to-one chat its writer is the person or
    Hiro; the person's address there can be their number or WhatsApp's own id for them."""
    writer = _normalize_number(str(quoted.get("writer") or "").partition("@")[0].partition(":")[0])
    persons = {_normalize_number(str(inbound.get(key) or "").partition(":")[0]) for key in ("sender_pn", "sender_user")}
    return {"id": f"{WHATSAPP_MESSAGE_ID_PREFIX}{quoted['id']}", "by": "person" if writer in persons - {""} else "hiro",
            "words": str(quoted.get("words") or "")}


def _held_id(inbound: dict[str, Any]) -> str:
    """The id a message goes to the core under, and the core's tick names: WhatsApp's own, prefixed."""
    wa_msg_id = str(inbound.get("msg_id") or "")
    return f"{WHATSAPP_MESSAGE_ID_PREFIX}{wa_msg_id}" if wa_msg_id else ""


def _b64_param(params: dict[str, Any], key: str) -> bytes | None:
    """Decode a base64 call parameter; None when absent, refused when not base64."""
    raw = params.get(key)
    if not raw:
        return None
    try:
        return base64.b64decode(str(raw), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ChannelCallRefused("invalid_params", f"{key} isn't valid base64") from exc


# Words in a WhatsApp send error that mean the chat refuses messages for good: no account, blocked, not allowed
_FOR_GOOD = ("not on whatsapp", "not-authorized", "not authorized", "forbidden", "blocked", "403")


def _refused_for_good(exc: Exception) -> bool:
    """Whether WhatsApp's send error says the chat refuses messages for good (never sent again), not for now."""
    words = str(exc).lower()
    return any(w in words for w in _FOR_GOOD)


def _reply_jid(message: UnifiedMessage) -> str:
    """Resolve the WhatsApp chat JID to reply to from an outbound envelope."""
    return message.routing.recipient_id or str(message.routing.metadata.get("wa_chat_jid") or "")


def _normalize_number(raw: str) -> str:
    """Reduce a phone number / JID user part to bare digits for allow-list matching."""
    return "".join(ch for ch in raw if ch.isdigit())


def _link_card(raw: Any) -> LinkCard | None:
    """The card of a link in a message's words, as the core made it; None for none. One that can't be read never
    holds back its message; logged."""
    if raw is None:
        return None
    try:
        return LinkCard(url=str(raw["url"]), title=str(raw["title"]), line=str(raw.get("line") or ""),
                        picture=_b64_param(raw, "picture_b64") or b"", width=int(raw.get("width") or 0),
                        height=int(raw.get("height") or 0))
    except (ChannelCallRefused, AttributeError, KeyError, TypeError, ValueError):
        log.warning("⚠️ WhatsApp: a link's card can't be read — its message goes without it", exc_info=True)
        return None


def _card_in(content: list[ContentItem]) -> LinkCard | None:
    """The card a reply carries beside its words; None for none."""
    return next((_link_card(item.metadata) for item in content if item.content_type == CONTENT_TYPE_LINK_CARD), None)


def _quote_in(message: UnifiedMessage) -> Quote | None:
    """The earlier message a reply of Hiro's quotes; None for none, and for one WhatsApp never had (written on the chat
    page): the reply goes without it."""
    quoted = message.routing.metadata.get(METADATA_REPLY_TO)
    if not isinstance(quoted, dict):
        return None
    by_hiro = quoted.get("by") == "hiro"
    message_id = str(quoted.get("sent_as" if by_hiro else "id") or "")
    if not message_id.startswith(WHATSAPP_MESSAGE_ID_PREFIX):
        return None
    return Quote(message_id.removeprefix(WHATSAPP_MESSAGE_ID_PREFIX), str(quoted.get("words") or ""), by_hiro=by_hiro)


def _voice_in(content: list[ContentItem]) -> ContentItem | None:
    """The voice that stands for a reply's words; None for none."""
    return next((item for item in content if item.content_type == CONTENT_TYPE_AUDIO), None)


def _first_text_body(content: list[ContentItem]) -> str:
    """Return the first non-empty text item body, or ''."""
    for item in content:
        if item.content_type == "text" and item.body:
            return item.body
    return ""


def _render_ascii_qr(code: str) -> str:
    """Render a pairing string as an ASCII QR block; empty string if unavailable."""
    try:
        import qrcode  # optional dep declared in pyproject

        qr = qrcode.QRCode(border=1)
        qr.add_data(code)
        qr.make(fit=True)
        buf = io.StringIO()
        qr.print_ascii(out=buf, invert=True)
        return buf.getvalue()
    except Exception as exc:  # rendering is a convenience, never fatal
        log.warning("⚠️ Could not render ASCII QR; raw code emitted only", error=str(exc))
        return ""
