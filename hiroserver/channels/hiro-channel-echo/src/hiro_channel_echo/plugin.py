"""Echo channel plugin.

Useful for development and integration testing of the plugin system.
Any outbound message sent to this channel is immediately echoed back
as an inbound message, with "[echo]" prepended to each text content item.

It is also the stand-in channel of the core's stress suite (Ground B, phase 6), switched by calls the suite sends it:

- ``echo.mode``: how a reply handed over (``channel.deliver``) goes: ``echo`` (the default: reflected back, as above),
  ``record`` (kept, to be read back), ``slow`` (recorded after ``delay_s``), ``not_sent`` (it can't send now),
  ``refuse`` (refused for good) or ``hang`` (never answered);
- ``echo.say``: emit ``count`` messages from ``sender`` (``voice`` adds a voice note), each held until the core's tick
  says it is kept; one the core answers "not kept yet" goes again a moment later, as WhatsApp's do;
- ``echo.received``: the replies and frames it took, what it holds still, how many it answered "not sent", and
  whether the core's settings have come (a case waits for them before it sets a mode);
- ``echo.stop``: the process ends at once, as a crash does (killing it is the suite's own).

Its settings may name the mode it starts in (``mode``), so a stand-in started again keeps it; with
``HIRO_ECHO_TAKEN_FILE`` in its environment, each reply it takes is also written there, one id a line, so the suite
counts across restarts.
"""

from __future__ import annotations

import asyncio
import base64
import os
from typing import Any

from hiro_channel_sdk.base import ChannelNotSent, ChannelPlugin, ChannelRefused
from hiro_channel_sdk.constants import EVENT_DATA_KEPT, EVENT_TYPE_MESSAGE_RECEIVED, MESSAGE_TYPE_EVENT
from hiro_channel_sdk.models import ChannelInfo, ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import tasks
from hiro_commons.log import Logger

from . import __version__

log = Logger.get("ECHO")

MODES = ("echo", "record", "slow", "not_sent", "refuse", "hang")
_AGAIN_AFTER_S = 0.2


class EchoChannel(ChannelPlugin):
    """Trivial channel that reflects every outbound message back as inbound; the stress suite's stand-in."""

    def __init__(self) -> None:
        self._mode = "echo"
        self._delay_s = 0.0
        self._taken: list[dict[str, Any]] = []  # replies and frames taken, in order
        self._held: dict[str, UnifiedMessage] = {}  # emitted, not kept by the core yet
        self._not_sent = 0  # replies answered "can't send now"
        self._configured = False  # the core's settings came

    @property
    def info(self) -> ChannelInfo:
        return ChannelInfo(
            name="echo",
            version=__version__,
            description="Echo channel — reflects sent messages back as received.",
        )

    async def on_configure(self, config: dict[str, Any]) -> None:
        log.info("EchoChannel configured", config=config)
        mode = str(config.get("mode") or "")
        if mode in MODES:
            self._mode, self._delay_s = mode, float(config.get("delay_s") or 0.0)
        self._configured = True

    async def on_start(self) -> None:
        log.info("✅ EchoChannel started")
        # At each sign-in what the core hasn't kept goes again, as WhatsApp's held messages do
        for message in list(self._held.values()):
            await self.emit(message)

    async def on_stop(self) -> None:
        log.info("EchoChannel stopped")

    async def send(self, message: UnifiedMessage) -> None:
        """Reflect the outbound message back as an inbound echo; with a stand-in mode, record it. A tick lets go of
        the message it names, or sends it again when the core didn't keep it yet."""
        if message.message_type == MESSAGE_TYPE_EVENT and message.event is not None:
            if message.event.type == EVENT_TYPE_MESSAGE_RECEIVED:
                self._ticked(message.event.ref_id or "", bool(message.event.data.get(EVENT_DATA_KEPT, True)))
            return
        if self._mode != "echo":
            self._take(message)
            return
        echoed_content = [
            ContentItem(
                content_type=item.content_type,
                # Prefix text items with "[echo]"; pass other content types through unchanged.
                body=f"[echo] {item.body}" if item.content_type == "text" else item.body,
                metadata=item.metadata,
            )
            for item in message.content
        ]
        log.debug("EchoChannel reflecting message", items=len(echoed_content))
        echo = UnifiedMessage(
            routing=MessageRouting(
                channel=message.routing.channel,
                direction="inbound",
                sender_id=f"echo:{message.routing.recipient_id or 'server'}",
                recipient_id=message.routing.sender_id,
                metadata=message.routing.metadata,
            ),
            content=echoed_content,
        )
        await self.emit(echo)

    async def deliver(self, message: UnifiedMessage) -> None:
        """A reply handed over as a call, answered as the stand-in mode says."""
        if self._mode == "echo":
            await self.send(message)
        elif self._mode == "record":
            self._take(message)
        elif self._mode == "slow":
            await asyncio.sleep(self._delay_s)
            self._take(message)
        elif self._mode == "not_sent":
            self._not_sent += 1
            raise ChannelNotSent("the stand-in can't send now")
        elif self._mode == "refuse":
            raise ChannelRefused("the stand-in refuses it for good")
        else:  # hang: never answered
            await asyncio.Event().wait()

    async def on_call(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        if name == "echo.mode":
            mode = str(params.get("mode") or "echo")
            if mode not in MODES:
                return {"error": f"unknown mode {mode}"}
            self._mode, self._delay_s = mode, float(params.get("delay_s") or 0.0)
            log.info(f"EchoChannel mode — {mode}", delay_s=self._delay_s)
            return {"mode": mode}
        if name == "echo.say":
            return {"said": await self._say(params)}
        if name == "echo.received":
            return {"taken": self._taken, "held": list(self._held), "not_sent": self._not_sent,
                    "configured": self._configured}
        if name == "echo.stop":
            log.info("EchoChannel ends now, as a crash does")
            asyncio.get_running_loop().call_later(0.05, os._exit, 3)
            return {}
        return await super().on_call(name, params)

    async def _say(self, params: dict[str, Any]) -> list[str]:
        sender = str(params.get("sender") or "someone")
        prefix = str(params.get("id_prefix") or sender)
        start = int(params.get("start") or 0)
        metadata = dict(params.get("metadata") or {})
        ids = []
        for n in range(start, start + int(params.get("count") or 1)):
            content = [ContentItem(content_type="text", body=f"{prefix} {n}")]
            if params.get("voice"):
                content = [ContentItem(content_type="audio", body=base64.b64encode(bytes(256)).decode(),
                                       metadata={"mime_type": "audio/ogg", "description": f"{prefix} {n}"})]
            message = UnifiedMessage(routing=MessageRouting(id=f"{prefix}-{n}", channel="echo", direction="inbound",
                                                            sender_id=sender, metadata=dict(metadata)),
                                     content=content)
            self._held[message.routing.id] = message
            await self.emit(message)
            ids.append(message.routing.id)
        return ids

    def _ticked(self, msg_id: str, kept: bool) -> None:
        if kept:
            self._held.pop(msg_id, None)
        elif msg_id in self._held:
            tasks.keep(self._again(msg_id), name=f"echo-again-{msg_id}")

    async def _again(self, msg_id: str) -> None:
        await asyncio.sleep(_AGAIN_AFTER_S)
        message = self._held.get(msg_id)
        if message is not None:
            await self.emit(message)

    def _take(self, message: UnifiedMessage) -> None:
        self._taken.append({"id": message.routing.id, "type": message.message_type,
                            "body": message.content[0].body if message.content else "",
                            "to": message.routing.recipient_id or ""})
        if taken_file := os.environ.get("HIRO_ECHO_TAKEN_FILE", ""):
            with open(taken_file, "a", encoding="utf-8") as out:  # a line per reply, small: the suite's count
                out.write(f"{message.routing.id}\n")
