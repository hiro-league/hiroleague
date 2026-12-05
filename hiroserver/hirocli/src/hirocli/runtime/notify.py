"""Notify — Hiro tells people something (the plan's Phase 5).

An extension asks the core (``notify``; HomeHiro's "Tell through Hiro" automation step:
"Joe just got home"). Hiro sends it on the medium asked (WhatsApp for now), either as
given (style "exact") or written by its character in its own words ("character"). A
message to the owner is also written to the owner's conversation and to Hiro's thread
(as in Phase 4), so a reply ("where is he now?") follows on. Each person is sent to on
their own: one failing doesn't stop the others.

One operation, two callers: the ``notify`` extension request (below) and ``NotifyTool``
(tools/notify.py). Later, the core's own rules and schedules call the same function.

Text or voice note: always text for now. Hiro's replies answer in kind (a voice note
gets a voice note), which a notification has nothing to answer.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import (
    METHOD_NOTIFY,
    NOTIFY_MAX_RECIPIENTS,
    NOTIFY_MEDIUM_WHATSAPP,
    NOTIFY_STYLE_CHARACTER,
    NOTIFY_STYLE_EXACT,
    WHATSAPP_CALL_SEND,
    WHATSAPP_ERROR_FAILED,
)
from hiro_commons.log import Logger

from ..domain.people import get_person
from ..services.ai_ask.gate import spending
from .extension_manager import ChannelCallError
from .request_handler import EXTENSIONS_ONLY, RequestContext, RequestRefused, gate
from .whatsapp_for_extensions import (
    SEND_TIMEOUT_S,
    WHATSAPP_CHANNEL,
    owner_number,
    record_for_owner,
    sender_label,
)

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("NOTIFY")

STYLES = (NOTIFY_STYLE_EXACT, NOTIFY_STYLE_CHARACTER)
MEDIUMS = (NOTIFY_MEDIUM_WHATSAPP,)

# What the character is asked to write (style "character"). The facts are the
# extension's; the words are the character's.
_WRITE_INSTRUCTION = (
    "Write a short WhatsApp message to {name} that tells them the following, in your own "
    "voice and words. Keep every fact and add none. Reply with the message only.\n\n"
    "What to tell: {text}"
)


@dataclass
class Recipient:
    person_id: str
    name: str  # what Hiro calls them
    number: str  # digits with the country code, "" = they have none


@dataclass
class NotifyResult:
    person: str
    name: str
    sent: bool
    error: str | None = None


class NotifyInvalid(ValueError):
    """The request can't be carried out as asked (nothing sent)."""


def parse_recipients(raw: Any, workspace_path: Path) -> list[Recipient]:
    """``[{person}, ...]`` → recipients from the family list; raises NotifyInvalid.

    Phase 6: a recipient is a person in the core's family list; the core finds their
    number (it used to be given a name and a number).
    """
    if not isinstance(raw, list) or not raw:
        raise NotifyInvalid("Who to tell is missing: a list of {person}")
    if len(raw) > NOTIFY_MAX_RECIPIENTS:
        raise NotifyInvalid(f"At most {NOTIFY_MAX_RECIPIENTS} people at a time")
    out = []
    for item in raw:
        person_id = str(item.get("person") or "") if isinstance(item, dict) else ""
        if not person_id:
            raise NotifyInvalid("Each recipient is {person}: a person id from the family list")
        person = get_person(workspace_path, person_id)
        if person is None:
            raise NotifyInvalid(f"Nobody with id {person_id} is in the family list")
        out.append(Recipient(person_id=person.person_id, name=person.hiro_calls_them, number=person.whatsapp))
    return out


# Permissions phase 8: an app tells people only through notify, so it carries what whatsapp.send did: a picture or a
# voice note (base64), with the voice note's length and waveform, and its transcript for the owner's conversation
MEDIA_KEYS = ("image_b64", "voice_b64", "voice_seconds", "waveform_b64", "transcript")


def media_of(params: dict[str, Any]) -> dict[str, Any]:
    """The picture or voice note an ask carries; raises NotifyInvalid for both at once."""
    media = {key: params[key] for key in MEDIA_KEYS if params.get(key) not in (None, "")}
    if media.get("image_b64") and media.get("voice_b64"):
        raise NotifyInvalid("Send a picture or a voice note, not both")
    return media


def check_request(medium: str, text: str, style: str, media: dict[str, Any] | None = None) -> None:
    """Raises NotifyInvalid for an unknown medium or style, or nothing to tell."""
    if medium not in MEDIUMS:
        raise NotifyInvalid(f"Unknown medium {medium!r} (one of: {', '.join(MEDIUMS)})")
    if style not in STYLES:
        raise NotifyInvalid(f"Unknown style {style!r} (one of: {', '.join(STYLES)})")
    if not text.strip() and not (media or {}).get("image_b64") and not (media or {}).get("voice_b64"):
        raise NotifyInvalid("Nothing to tell: the text is empty")


async def _body(server_ctx: ServerContext, who: Recipient, text: str, style: str, is_owner: bool) -> str:
    """The words that go out: as given, or the character's."""
    if style == NOTIFY_STYLE_EXACT:
        return text
    agent = server_ctx.agent_manager
    if agent is None:
        raise RuntimeError("Hiro isn't running, so its character can't write the message")
    channel_id = None
    if is_owner:
        # The owner talks to Hiro in the default (General) conversation: that conversation's character writes.
        from ..domain.conversation_channel import resolve_default_channel

        channel_id = int(resolve_default_channel(server_ctx.workspace_path).id)
    # The AI gate files the writing under the person told, and under who asked (an app, else Hiro), for "notify".
    with spending(use="notify", person_id=who.person_id):
        written, _character = await agent.write_as_character(
            channel_id, _WRITE_INSTRUCTION.format(name=who.name, text=text)
        )
    return written


async def notify(
    server_ctx: ServerContext,
    recipients: list[Recipient],
    *,
    medium: str,
    text: str,
    style: str,
    asked_by: str,
    media: dict[str, Any] | None = None,
) -> list[NotifyResult]:
    """Tell each person; one result per person, in the order given. Raises NotifyInvalid."""
    media = media or {}
    check_request(medium, text, style, media)
    sent_media = {k: v for k, v in media.items() if k != "transcript"}
    owner = owner_number(server_ctx)
    results: list[NotifyResult] = []
    for who in recipients:
        is_owner = bool(owner) and who.number == owner
        label = "the owner" if is_owner else who.name
        if not who.number:
            log.warning(f"⚠️ Notify not sent — {label} · for {asked_by}", error="no WhatsApp number")
            results.append(NotifyResult(who.person_id, who.name, False, f"{who.name} has no WhatsApp number"))
            continue
        try:
            body = await _body(server_ctx, who, text.strip(), style, is_owner) if text.strip() else ""
            channels = server_ctx.extension_manager
            if channels is None:
                raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
            await channels.call_channel(
                WHATSAPP_CHANNEL, WHATSAPP_CALL_SEND, {"to": who.number, "text": body, **sent_media},
                timeout=SEND_TIMEOUT_S,
            )
        except ChannelCallError as exc:
            reason = "WhatsApp isn't running in HiroLeague" if exc.reason == "not_running" else str(exc)
            log.warning(f"⚠️ Notify not sent — {label} · for {asked_by}", error=reason, style=style)
            results.append(NotifyResult(who.person_id, who.name, False, reason))
            continue
        except Exception as exc:  # the character couldn't write it (no model, the LLM failed)
            log.error(f"❌ Notify not sent — {label} · for {asked_by}", error=str(exc), style=style, exc_info=True)
            results.append(NotifyResult(who.person_id, who.name, False, f"Hiro couldn't write it: {exc}"))
            continue
        log.info(f"⬆️ Notify sent — {label} · for {asked_by}", style=style, medium=medium, chars=len(body))
        if is_owner:
            await record_for_owner(server_ctx, {"text": body, **media}, asked_by)
        results.append(NotifyResult(who.person_id, who.name, True))
    return results


async def handle_notify(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """The ``notify`` extension request (contract in hiro_channel_sdk.constants)."""
    gate("whatsapp", WHATSAPP_ERROR_FAILED)  # a test environment's switchboard
    try:
        recipients = await asyncio.to_thread(parse_recipients, params.get("to"), Path(ctx.server_ctx.workspace_path))
        with spending(source=sender_label(ctx)):  # the app pays for what Hiro writes for it
            results = await notify(
                ctx.server_ctx,
                recipients,
                medium=str(params.get("medium") or NOTIFY_MEDIUM_WHATSAPP),
                text=str(params.get("text") or ""),
                style=str(params.get("style") or NOTIFY_STYLE_EXACT),
                asked_by=sender_label(ctx),
                media=media_of(params),
            )
    except NotifyInvalid as exc:
        raise RequestRefused("invalid_params", str(exc)) from exc
    return {"results": [asdict(r) for r in results]}


# (method, handler, who may call it) — merged into request_methods' table.
NOTIFY_REQUEST_HANDLERS: tuple[tuple[str, Any, frozenset[str]], ...] = (
    (METHOD_NOTIFY, handle_notify, EXTENSIONS_ONLY),
)
