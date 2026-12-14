"""Hiro's face after its message on WhatsApp (Hiro Row 1 - Body, phase 8).

Once a WhatsApp message that carries a feeling is sent (a reply, or a copy to a number: a reminder, a check-in, a
message Hiro starts), the rule (``services/face/when.py``) says whether its face goes. If so, the face is drawn in the
background (``services/face/recorder.py``) and sent as a picture to the same chat, through the same WhatsApp send as
every message, so the switchboard and its limits apply. The words never wait for the face, and a face that can't be
drawn or sent leaves the message as it went.

Drawing takes a browser's whole attention for some seconds: one face is drawn at a time.
"""

from __future__ import annotations

import asyncio
import base64
import os
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any

from hiro_commons.log import Logger
from hiro_commons.timestamps import utc_now

from ..constants import ENV_ADMIN_UI_URL
from ..domain import reply_delivery
from ..services.face import recorder
from ..services.face.when import Sent, face_for

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("FACE.WHATSAPP")

# How a picture goes out: WhatsApp's send (the pipeline's), given who, the words (none), the sending's id, the media
SendWhatsApp = Callable[[str, str, str, Mapping[str, Any]], Awaitable[Any]]


def chat_of(to: str) -> str:
    """The chat a number or a WhatsApp id names, the same however it is written ("+20 10…", "2010…@s.whatsapp.net",
    "2010…:86@s.whatsapp.net"). Pure."""
    user = to.partition("@")[0].split(":", 1)[0].split(".", 1)[0]
    return "".join(ch for ch in user if ch.isdigit()) or to


class FaceOnWhatsApp:
    """Sends Hiro's face after a WhatsApp message, when the rule says it goes."""

    def __init__(self, ctx: ServerContext, send: SendWhatsApp) -> None:
        self._ctx = ctx
        self._send = send
        self._last: dict[str, Sent] = {}
        self._drawing = asyncio.Lock()
        self._jobs: set[asyncio.Task[None]] = set()
        self._unavailable_said = False

    def after_sent(self, to: str, expression: Mapping[str, Any] | None, sending_id: str) -> None:
        """A WhatsApp message to ``to`` was sent: its face follows when the rule says so."""
        chat = chat_of(to)
        now = utc_now()
        face = face_for(expression, self._last.get(chat), now)
        if face is None:
            return
        feeling, strength = face
        # Kept now, not once sent: two replies close together don't both get the face.
        self._last[chat] = Sent(feeling, now)
        job = asyncio.get_running_loop().create_task(self._face(to, feeling, strength, sending_id),
                                                     name=f"face-{sending_id}")
        self._jobs.add(job)
        job.add_done_callback(self._ended)

    def _ended(self, job: asyncio.Task[None]) -> None:
        self._jobs.discard(job)
        if not job.cancelled() and job.exception() is not None:
            exc = job.exception()
            log.error("❌ Face: sending Hiro's face failed", error=str(exc),
                      exc_info=(type(exc), exc, exc.__traceback__))

    async def _face(self, to: str, feeling: str, strength: float, sending_id: str) -> None:
        page = recorder.page_address(self._ctx.config.admin_port, os.environ.get(ENV_ADMIN_UI_URL, ""))
        try:
            async with self._drawing:
                picture = await recorder.picture(page, feeling, strength)
        except recorder.FaceUnavailable as exc:
            # Said once: a core without the face's browser sends words only, every time
            if not self._unavailable_said:
                self._unavailable_said = True
                log.warning(f"⚠️ Face: Hiro's face isn't sent on WhatsApp — {exc}")
            return
        except recorder.FaceFailed as exc:
            log.warning(f"⚠️ Face: Hiro's {feeling} face wasn't drawn — the message went without it",
                        error=str(exc), sending_id=sending_id)
            return
        media = {"image_b64": base64.b64encode(picture).decode("ascii")}
        handed = await self._send(to, "", f"{sending_id}-face", media)
        if getattr(handed, "state", None) == reply_delivery.SENT:
            log.info(f"⬆️ Face: Hiro's {feeling} face sent after its message", feeling=feeling, strength=strength,
                     sending_id=sending_id)
        else:
            log.warning(f"⚠️ Face: Hiro's {feeling} face wasn't sent — the message went without it",
                        state=getattr(handed, "state", None), sending_id=sending_id)

    async def stop(self) -> None:
        """Ends the faces still drawing or sending (the server stops)."""
        for job in list(self._jobs):
            job.cancel()
        await asyncio.gather(*self._jobs, return_exceptions=True)


__all__ = ["FaceOnWhatsApp", "chat_of"]
