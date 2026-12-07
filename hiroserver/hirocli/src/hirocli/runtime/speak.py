"""One way for Hiro to speak (Ground B, phase 8): every message Hiro sends a person goes through here.

Whoever asks (the turn's reply, a reply that never ran, the missed-messages notice, Delivery's reminders, check-ins and
part notices, an app's message through ``notify``, the owner's voice try) hands over one shape, :class:`Saying` ("What
Hiro says"), and names one of the declared :data:`KINDS`. This module then:

1. **Stops a second copy:** a sending id kept already is not kept or sent again.
2. **Words it** in the character's voice when the kind can be worded and the asker gave an instruction (one AI call,
   spent under the kind's use for the person). When the character can't write, the plain words go; with none, nothing
   is kept or sent.
3. **Keeps it** in the person's conversation before it leaves, with one mark (:data:`SAID_KEY`: its kind, who asked,
   what about, Mind B's stamp) and the delivery state of a WhatsApp copy (``domain/reply_delivery.py``). A keep that
   fails is an ERROR: the message still goes, once.
4. **Sends it** on its kind's ways out: the channel the person wrote on (a reply: its send line hands it over), the
   device app's chat, WhatsApp (the switchboard decides whether a send is real here).
5. **Tells open pages** the conversation changed.

Only this module keeps a message Hiro sends or hands one to a channel; the send lines (``outbound_pipeline.py``) send
again what it kept. ``runtime/tests/test_one_way_to_speak.py`` lists the doors and refuses any other caller.

Each turn reads its history from the chat: :func:`in_history` says which of Hiro's messages it shows, and the label of
one that wasn't a reply ("a reminder, Today 8:00 AM"); memory reads the chat by the same rule.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import WHATSAPP_CALL_SEND, WHATSAPP_ERROR_NOT_CONNECTED
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons import switchboard
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened

from ..domain import reply_delivery
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY
from ..domain.said import (
    APP,
    APP_MESSAGE,
    CHECK_IN,
    KINDS,
    MISSED_NOTICE,
    NEVER_RAN,
    PART_STATE,
    REMINDER,
    REPLY,
    SAID_KEY,
    STARTED,
    TO_ALWAYS,
    VOICE_TRY,
    WHATSAPP,
    WRITTEN_ON,
    Kind,
)
from ..services.ai_ask.gate import spending

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("SPEAK")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

@dataclass
class Saying:
    """What Hiro says: the one shape every asker hands over.

    ``for_person`` is the person's id ("" = the owner). ``conversation_id`` is where a reply is kept (the one the
    person wrote in); for the rest the one way finds the person's own conversation. ``words`` are sent as written, or
    what goes when the character can't write; ``instruction`` is what the character is asked to say. ``answers`` is
    the person's message a reply answers. ``details`` are more of the row's metadata (a reply's run record)."""

    kind: str
    for_person: str = ""
    by: str = ""
    words: str = ""
    instruction: str = ""
    sending_id: str = ""
    conversation_id: int | None = None
    answers: UnifiedMessage | None = None
    media: Mapping[str, Any] = field(default_factory=dict)
    about: str = ""
    why: str = ""
    stamp: Mapping[str, Any] | None = None
    code: str = ""
    whatsapp: bool = True  # False: no WhatsApp copy now (a notice's copy held for quiet hours)
    to_number: str = ""  # a number nobody in the family list has (whatsapp.send): sent, never kept
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class Spoken:
    """What happened: kept (and its row), where it reached, the WhatsApp copy's state, the words that went, whether
    the character wrote them, and words for a person when it wasn't sent."""

    sending_id: str
    kept: bool = False
    row_id: int | None = None
    sent_to: list[str] = field(default_factory=list)
    whatsapp: str = ""
    words: str = ""
    worded: bool = False
    already: bool = False
    name: str = ""
    number: str = ""
    error: str = ""
    error_code: str = ""  # the WhatsApp plugin's reason, when it wasn't sent there

    @property
    def sent(self) -> bool:
        return self.already or bool(self.sent_to) or self.whatsapp == reply_delivery.WAITING


class NotWorded(RuntimeError):
    """The character couldn't write it, and there are no plain words to send instead."""


__all__ = ["APP_MESSAGE", "CHECK_IN", "MISSED_NOTICE", "NEVER_RAN", "PART_STATE", "REMINDER", "REPLY", "STARTED",
           "VOICE_TRY", "NotWorded", "Saying", "Spoken", "send_whatsapp", "speak"]


def kind_of(name: str) -> Kind:
    try:
        return KINDS[name]
    except KeyError:
        raise ValueError(f"No kind of message is called {name!r} (one of: {', '.join(KINDS)})") from None


def mark(saying: Saying, kind: Kind) -> dict[str, Any]:
    """The one mark a kept message carries."""
    said: dict[str, Any] = {"kind": kind.name, "by": saying.by or kind.by}
    if kind.started:
        said["started"] = True  # the admin's chat shows the mark of what Hiro started; the gate counts these kinds
    for key, value in (("about", saying.about), ("why", saying.why), ("code", saying.code)):
        if value:
            said[key] = value
    if saying.stamp:
        said["stamp"] = dict(saying.stamp)
    return said


def _kept_already(workspace_path: Path, sending_id: str) -> bool:
    """Whether a message with this sending id is kept in a conversation already (blocking)."""
    from ..domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        return conn.execute("SELECT 1 FROM messages WHERE external_id = ?", (sending_id,)).fetchone() is not None


@dataclass(frozen=True)
class _Where:
    conversation_id: int | None
    name: str  # what Hiro calls them
    number: str  # the WhatsApp number this kind goes to, "" for none


def _digits(number: str) -> str:
    return "".join(ch for ch in (number or "") if ch.isdigit())


def _where(workspace_path: Path, saying: Saying, kind: Kind) -> _Where:
    """The person's conversation, what Hiro calls them and the number this kind goes to (blocking)."""
    from ..domain.conversation_channel import person_conversation
    from ..domain.people import get_person, list_people
    from ..domain.talkers import chat_user_for, owner_person

    people = list_people(workspace_path)
    if saying.to_number:
        person = next((p for p in people if p.whatsapp and _digits(p.whatsapp) == _digits(saying.to_number)), None)
        if person is None:  # nobody in the family list: sent, never kept
            return _Where(None, saying.to_number, _digits(saying.to_number))
    else:
        person = get_person(workspace_path, saying.for_person) if saying.for_person else owner_person(people)
    conversation_id = saying.conversation_id
    if conversation_id is None:
        user_id = chat_user_for(workspace_path, person, people)
        conversation_id = int(person_conversation(workspace_path, user_id).id) if user_id is not None else None
    if person is None:
        return _Where(conversation_id, "you", "")
    wants = kind.whatsapp_to == TO_ALWAYS or person.whatsapp_reminders
    return _Where(conversation_id, person.hiro_calls_them, _digits(person.whatsapp) if wants else "")


async def speak(ctx: ServerContext, saying: Saying, emit: EmitOutbound | None = None) -> Spoken:
    """Word, keep and send one message (see the module). Raises :class:`NotWorded` when the character couldn't write
    it and there are no plain words; ``ValueError`` for an unknown kind."""
    kind = kind_of(saying.kind)
    path = Path(ctx.workspace_path)
    saying.sending_id = saying.sending_id or f"said-{uuid.uuid4()}"
    out = Spoken(sending_id=saying.sending_id)
    if await asyncio.to_thread(_kept_already, path, saying.sending_id):
        log.info(f"Speak: {kind.name} already sent — not sent again", sending_id=saying.sending_id)
        out.already = out.kept = True
        return out
    where = await asyncio.to_thread(_where, path, saying, kind)
    out.name = where.name
    out.words, out.worded = await _words(ctx, saying, kind, where)
    if WRITTEN_ON in kind.ways:
        return await _reply(ctx, saying, kind, out, emit)
    number = where.number if WHATSAPP in kind.ways and saying.whatsapp else ""
    number = _whatsapp_here(number, where.name, saying.sending_id)
    out.number = number
    body = _kept_words(out.words, saying.media)
    if where.conversation_id is not None and body:
        states = {}
        if number:
            states = reply_delivery.waiting(WHATSAPP, to=number)
            states[reply_delivery.DELIVERY_KEY] = reply_delivery.HANDED_OVER
        out.row_id = await _keep(path, where.conversation_id, body, saying, kind, states)
        out.kept = out.row_id is not None
    if number:
        out.whatsapp, out.error, out.error_code = await send_whatsapp(ctx, number, out.words, where.name, saying.sending_id,
                                                      media=saying.media)
        if out.whatsapp == reply_delivery.SENT:
            out.sent_to.append(WHATSAPP)
        elif out.whatsapp == reply_delivery.WAITING and not kind.waits:
            out.whatsapp = reply_delivery.REFUSED  # this kind ends not sent: the asker hears so now
        if out.row_id is not None:
            await asyncio.to_thread(reply_delivery.move, path, out.row_id, out.whatsapp,
                                    from_state=reply_delivery.HANDED_OVER)
    elif WHATSAPP in kind.ways and kind.ways == (WHATSAPP,) and saying.whatsapp:
        out.error = f"{where.name} has no WhatsApp number"
    if APP in kind.ways and where.conversation_id is not None and emit is not None:
        if await _to_app(emit, where.conversation_id, out.words, saying, kind):
            out.sent_to.append(APP)
    if out.row_id is not None:
        await _sent_to(path, out.row_id, where.conversation_id, out.sent_to)
    return out


async def _reply(ctx: ServerContext, saying: Saying, kind: Kind, out: Spoken, emit: EmitOutbound | None) -> Spoken:
    """A reply: kept waiting on the channel the person wrote on, then handed to that channel's send line, which
    writes what came of it (Ground B, phase 6). A reply that couldn't be kept still goes out."""
    from .graph_event_subscriber import _build_reply_envelope

    answers = saying.answers
    if answers is None:
        raise ValueError(f"A {kind.name} names the message it answers")
    frame = _build_reply_envelope(answers, out.words, saying.sending_id)
    conversation_id = saying.conversation_id
    if conversation_id is None:
        from ..domain.conversation_channel import resolve_chat_channel_from_metadata

        try:
            conversation_id = int((await asyncio.to_thread(resolve_chat_channel_from_metadata, ctx.workspace_path,
                                                           answers.routing.metadata)).id)
        except Exception:
            log.error(f"❌ Speak: the conversation of a {kind.name} couldn't be found — it goes out unkept",
                      sending_id=saying.sending_id, exc_info=True)
    if conversation_id is not None:
        states = reply_delivery.waiting(answers.routing.channel)
        out.row_id = await _keep(Path(ctx.workspace_path), conversation_id, out.words, saying, kind,
                                 {"in_reply_to": answers.routing.id, **states})
        out.kept = out.row_id is not None
    if emit is not None:
        await emit(frame)
        out.sent_to.append(answers.routing.channel)
    return out


async def _words(ctx: ServerContext, saying: Saying, kind: Kind, where: _Where) -> tuple[str, bool]:
    """The words that go out, and whether the character wrote them (the one wording step)."""
    plain = saying.words.strip()
    if not kind.write_as or not saying.instruction.strip():
        return plain, False
    agent = ctx.agent_manager
    try:
        if agent is None:
            raise RuntimeError("Hiro isn't running, so his character can't write it")
        with spending(use=kind.use, person_id=saying.for_person, label=saying.why):
            written, _character = await agent.write_as_character(
                where.conversation_id, kind.write_as.format(name=where.name, instruction=saying.instruction.strip()))
    except Exception as exc:  # no model, its limit used, or the call failed
        if plain:
            log.warning(f"⚠️ Speak: the character couldn't word {kind.label or kind.name} — the plain words go",
                        error=str(exc), sending_id=saying.sending_id)
            return plain, False
        log.warning(f"⚠️ Speak: the character couldn't word {kind.label or kind.name} — not sent",
                    error=str(exc), sending_id=saying.sending_id)
        raise NotWorded(f"Hiro couldn't write it: {exc}") from exc
    return written, True


def _kept_words(words: str, media: Mapping[str, Any]) -> str:
    """What the conversation shows for a message with a picture or a voice note."""
    if media.get("image_b64"):
        return f"{words} (with a picture)" if words else "(a picture)"
    if media.get("voice_b64"):
        transcript = str(media.get("transcript") or "").strip()
        return f"(voice note) {transcript}" if transcript else "(a voice note)"
    return words


async def _keep(workspace_path: Path, conversation_id: int, body: str, saying: Saying, kind: Kind,
                extra: Mapping[str, Any]) -> int | None:
    """Kept in the conversation, with its mark; the row's id, or None when it couldn't be (an ERROR: it still
    goes)."""
    from ..domain.message_store import save_message

    metadata = {**saying.details, SAID_KEY: mark(saying, kind), "sent_to": [], **extra}
    try:
        return await save_message(workspace_path, external_id=saying.sending_id, channel_id=conversation_id,
                                  sender_type="agent", sender_id="server", content_type="text", body=body,
                                  metadata=metadata)
    except Exception:
        log.error(f"❌ Speak: {kind.label or kind.name} not kept in the conversation — it still goes, and Hiro's "
                  "next turn won't see it", sending_id=saying.sending_id, exc_info=True)
        return None


async def _sent_to(workspace_path: Path, row_id: int, conversation_id: int | None, sent_to: list[str]) -> None:
    """Where it reached, on its row; open pages are told the conversation changed. Best effort: it went out."""
    from ..domain.conversation_channel import notify_conversation_channel_changed, update_last_message_at
    from ..domain.message_store import patch_message_metadata

    try:
        await patch_message_metadata(workspace_path, row_id, {"sent_to": sent_to})
        if conversation_id is not None:
            await asyncio.to_thread(update_last_message_at, workspace_path, conversation_id)
            await asyncio.to_thread(notify_conversation_channel_changed, workspace_path, conversation_id)
    except Exception:
        log.error("❌ Speak: where a message reached couldn't be written on its row", row_id=row_id, exc_info=True)


def _whatsapp_here(number: str, name: str, sending_id: str) -> str:
    """The number, when WhatsApp sends here (real, or a test environment's stand-in); "" when the switchboard has it
    off."""
    if not number:
        return ""
    mode = switchboard.mode("whatsapp")
    if mode in (switchboard.REAL, switchboard.FAKE):
        return number
    log.warning(f"⚠️ Speak: not sent on WhatsApp to {name} — WhatsApp is {mode} here", sending_id=sending_id)
    return ""


async def send_whatsapp(ctx: ServerContext, number: str, words: str, name: str, sending_id: str, *,
                        media: Mapping[str, Any] | None = None, why: str = "") -> tuple[str, str, str]:
    """One WhatsApp send: (sent | waiting (WhatsApp isn't running or connected now) | unsure (it may have arrived:
    never sent again), words for a person when it wasn't sent, the plugin's reason). A test environment's stand-in
    only logs it.
    Also what a notice's copy held for quiet hours calls when they end."""
    from .extension_manager import ChannelCallError
    from .whatsapp_for_extensions import SEND_TIMEOUT_S, WHATSAPP_CHANNEL

    sent_media = {k: v for k, v in (media or {}).items() if k != "transcript"}
    if switchboard.mode("whatsapp") == switchboard.FAKE:
        log.info(f"Speak: WhatsApp is a stand-in here — the message to {name} is only logged",
                 sending_id=sending_id, chars=len(words))
        return reply_delivery.SENT, "", ""
    channels = ctx.extension_manager
    try:
        if channels is None:
            raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")
        await channels.call_channel(WHATSAPP_CHANNEL, WHATSAPP_CALL_SEND, {"to": number, "text": words, **sent_media},
                                    timeout=SEND_TIMEOUT_S)
    except ChannelCallError as exc:
        reason = "WhatsApp isn't running in HiroLeague" if exc.reason == "not_running" else str(exc)
        if exc.reason in ("not_running", WHATSAPP_ERROR_NOT_CONNECTED):
            log.info(f"Speak: the WhatsApp copy to {name} isn't sent now — WhatsApp isn't connected",
                     error=exc.reason, sending_id=sending_id, why=why)
            return reply_delivery.WAITING, reason, exc.reason
        # A send that timed out or failed in WhatsApp may have arrived: never sent again
        log.warning(f"⚠️ Speak: not sent on WhatsApp to {name} — not sent again, since it may have arrived",
                    error=str(exc), sending_id=sending_id, why=why)
        return reply_delivery.UNSURE, reason, exc.reason
    log.info(f"⬆️ Speak: sent on WhatsApp to {name}", sending_id=sending_id, chars=len(words), why=why,
             kind="picture" if "image_b64" in sent_media else "voice" if "voice_b64" in sent_media else "text")
    return reply_delivery.SENT, "", ""


async def _to_app(emit: EmitOutbound, conversation_id: int, words: str, saying: Saying, kind: Kind) -> bool:
    """The device app's chat: a frame for the conversation's person (the outbound queue finds their devices; one
    that isn't on reads it from its history)."""
    frame = UnifiedMessage(
        routing=MessageRouting(id=saying.sending_id, channel=MANDATORY_CHANNEL_NAME, direction="outbound",
                               sender_id="server", metadata={CHAT_CHANNEL_ID_METADATA_KEY: str(conversation_id),
                                                             SAID_KEY: mark(saying, kind)}),
        content=[ContentItem(content_type="text", body=words)],
    )
    try:
        await emit(frame)
    except Exception as exc:  # the queue refused it: the app's chat isn't reached
        log.warning("⚠️ Speak: not sent to the device app", error=str(exc), sending_id=saying.sending_id)
        return False
    return True
