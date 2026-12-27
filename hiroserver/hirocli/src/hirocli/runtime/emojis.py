"""The emojis on messages: the one Hiro puts on a person's message, and the one a person puts on a message of the chat.

Hiro's comes with his answer (``domain/expression.py``, ``ReplyForm``), beside his words or in their place, and reaches
the person at a moment of its own, as people do it: never in the same second as the words. It is kept on the message,
where the chat page reads it, and on WhatsApp it goes as a reaction. An emoji that couldn't be kept or sent is said in
the log, and the words go either way.

A person's comes from the chat page, the phone app, the command line, or WhatsApp. It is kept and nothing more: it starts
no turn and wakes nothing. The next turn's history shows it.

Each change is told to the person's phones (``message.emojis``); one that was away asks for them when it is back
(``messages.emojis``, request_methods.py).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import (
    EVENT_CHANNEL_SENT_AS,
    EVENT_DATA_EMOJI,
    EVENT_TYPE_MESSAGE_EMOJI,
    WHATSAPP_MESSAGE_ID_PREFIX,
)
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.sqlite import busy

from ..domain import message_marks
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, parse_chat_channel_id
from ..domain.emoji import one_emoji
from ..domain.extensions import KIND_CHANNEL
from .chat_writer import NotAllowed, conversation_for, writer_of
from .comm_log import LOG_IN
from .envelope_factory import EnvelopeFactory

if TYPE_CHECKING:
    from .event_handler import EventHandler
    from .extension_manager import ExtensionManager
    from .server_context import ServerContext

log = Logger.get("EMOJIS")

# When Hiro's emoji lands, in seconds (from, to), picked afresh for each: before his words, this long ahead of them;
# after his words, this long behind their hand-over (WhatsApp shows "typing…" for a moment first);
# alone, once the person has seen their message arrive
BEFORE_WORDS_S = (1.0, 2.5)
AFTER_WORDS_S = (3.0, 6.0)
ALONE_S = (0.5, 1.5)

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]


class HirosEmoji:
    """Hiro's emoji on the message he answers, and when it lands. ``sleep`` and ``chance`` are the clock and the dice,
    given by the tests."""

    def __init__(self, ctx: ServerContext, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 chance: random.Random | None = None) -> None:
        self._ctx = ctx
        self._sleep = sleep
        self._chance = chance or random.Random()  # noqa: S311 (when an emoji lands is no secret)

    async def alone(self, inbound: UnifiedMessage, row_id: int | None, emoji: str) -> None:
        """An answer that is the emoji alone: it lands after a short moment, inside the turn, which ends with it."""
        await self._sleep(self._chance.uniform(*ALONE_S))
        await self.put(inbound, row_id, emoji)

    async def beside(self, inbound: UnifiedMessage, row_id: int | None, emoji: str, *, spoken: bool,
                     say: Callable[[], Awaitable[None]]) -> None:
        """An emoji with a reply (``say``). With a spoken one it lands at once, since a voice takes a while to make.
        With a written one, a little before the words or a little after, as it falls."""
        if spoken:
            self._keep(self.put(inbound, row_id, emoji), inbound)
            await say()
            return
        if self._chance.random() < 0.5:
            # Never waited for: a WhatsApp slow to take the emoji would hold the words back, past the turn's end
            self._keep(self.put(inbound, row_id, emoji), inbound)
            await self._sleep(self._chance.uniform(*BEFORE_WORDS_S))
            await say()
            return
        await say()
        self._keep(self._after(inbound, row_id, emoji), inbound)

    async def _after(self, inbound: UnifiedMessage, row_id: int | None, emoji: str) -> None:
        await self._sleep(self._chance.uniform(*AFTER_WORDS_S))
        await self.put(inbound, row_id, emoji)

    @staticmethod
    def _keep(putting: Any, inbound: UnifiedMessage) -> None:
        tasks.keep(putting, name=f"emoji-{inbound.routing.id}")

    async def put(self, inbound: UnifiedMessage, row_id: int | None, emoji: str) -> None:
        """Keep the emoji on the person's message and, when they wrote on WhatsApp, react to it there. Never raises: the
        words matter more, and what failed is logged."""
        from .whatsapp_for_extensions import WHATSAPP_CHANNEL

        msg_id = inbound.routing.id
        try:
            if row_id is None:
                log.warning("⚠️ Hiro's emoji isn't in the chat — its message couldn't be kept", msg_id=msg_id)
            else:
                emojis = await asyncio.to_thread(message_marks.set_emoji, Path(self._ctx.workspace_path), row_id,
                                                 message_marks.BY_HIRO, emoji)
                await _tell_phones(self._ctx, inbound.routing.metadata.get(CHAT_CHANNEL_ID_METADATA_KEY), msg_id, emojis)
                log.info("Hiro put an emoji on a message", msg_id=msg_id, emoji=emoji)
        except Exception:
            log.error("❌ Hiro's emoji couldn't be kept on its message", msg_id=msg_id, exc_info=True)
        if inbound.routing.channel != WHATSAPP_CHANNEL or not msg_id.startswith(WHATSAPP_MESSAGE_ID_PREFIX):
            return
        chat = str(inbound.routing.metadata.get("wa_chat_jid") or "")
        try:
            await self._ctx.send_lines.react(chat, msg_id, emoji)
        except Exception:
            log.error("❌ Hiro's emoji couldn't be sent on WhatsApp", msg_id=msg_id, exc_info=True)


class UnknownMessage(ValueError):
    """An emoji for a message the person's conversation doesn't hold; its words are for a person."""


async def _tell_phones(ctx: ServerContext, conversation: Any, message_id: str, emojis: dict[str, str]) -> None:
    """Tell the conversation's person's phones the emojis a message has now."""
    if conversation:
        await ctx.send_lines.enqueue(EnvelopeFactory.emojis_event(parse_chat_channel_id(conversation), message_id, emojis))


async def persons_emoji(ctx: ServerContext, conversation_id: int, message_id: str, emoji: str) -> dict[str, str]:
    """A person's emoji on a message of their conversation, Hiro's or their own; "" takes it off. Kept, then told to
    their phones; answers the message's emojis. Whoever asks has checked that the conversation is that person's."""
    kept_id, emojis = await asyncio.to_thread(_put_persons_emoji, Path(ctx.workspace_path), conversation_id, message_id, emoji)
    await _tell_phones(ctx, conversation_id, kept_id, emojis)
    return emojis


def _put_persons_emoji(workspace_path: Path, conversation_id: int, message_id: str, emoji: str) -> tuple[str, dict[str, str]]:
    """The message's own id and its emojis, once the person's is kept on it (blocking)."""
    if emoji and not one_emoji(emoji):
        raise ValueError("Pick one emoji.")
    found = message_marks.find(workspace_path, conversation_id, message_id)
    if found is None:
        raise UnknownMessage("That message isn't in this chat.")
    return found.message_id, message_marks.set_emoji(workspace_path, found.row_id, message_marks.BY_PERSON, one_emoji(emoji))


class EmojisIn:
    """What a channel relays: a person's emoji on a message, and the ids it gave Hiro's own messages."""

    def __init__(self, ctx: ServerContext, emit: EmitOutbound) -> None:
        self._ctx = ctx
        self._emit = emit

    def register(self, persons: EventHandler, channels: ExtensionManager) -> None:
        persons.register(EVENT_TYPE_MESSAGE_EMOJI, self.emoji)
        channels.register_event_handler(EVENT_CHANNEL_SENT_AS, self.sent_as, kinds=frozenset({KIND_CHANNEL}))

    async def emoji(self, msg: UnifiedMessage) -> None:
        """A person's emoji from a channel, held to the same rule as a message of theirs. Its tick says it is dealt with,
        so the channel lets it go; only a busy database makes it come again."""
        assert msg.event is not None  # the event handler matched its type
        target, emoji = str(msg.event.ref_id or ""), str(msg.event.data.get(EVENT_DATA_EMOJI) or "")
        kept = True
        try:
            conversation_id = await asyncio.to_thread(self._conversation, msg)
            await persons_emoji(self._ctx, conversation_id, target, emoji)
            log.info(f"{LOG_IN} An emoji was {'put on' if emoji else 'taken off'} a message", emoji=emoji, target=target)
        except NotAllowed as exc:
            log.info(f"{LOG_IN} An emoji dropped — {exc.reason}", target=target)
        except UnknownMessage:
            log.info(f"{LOG_IN} An emoji dropped — its message isn't in the person's chat", emoji=emoji, target=target)
        except ValueError:
            log.info(f"{LOG_IN} An emoji dropped — it isn't one emoji", target=target)
        except Exception as exc:
            if not busy(exc):
                raise
            kept = False
            log.warning(f"⚠️ {LOG_IN} The database was busy past its wait — an emoji isn't kept yet, its channel hands "
                        "it again", target=target)
        await self._emit(EnvelopeFactory.ack_event(msg, answering=False, kept=kept))

    def _conversation(self, msg: UnifiedMessage) -> int:
        """The conversation of the person it comes from (blocking)."""
        path = Path(self._ctx.workspace_path)
        return int(conversation_for(path, msg, writer_of(path, msg)).id)

    async def sent_as(self, _extension_id: str, _event: str, data: dict[str, Any]) -> None:
        """The ids a channel gave a message of Hiro's, kept on it. A message with no row (a number nobody in the family
        list has) has nothing to keep them on."""
        message_id = str(data.get("message_id") or "")
        ids = [str(one) for one in data.get("ids") or [] if one]
        if message_id and ids:
            await asyncio.to_thread(partial(message_marks.add_sent_as, Path(self._ctx.workspace_path), message_id, ids))


__all__ = ["AFTER_WORDS_S", "ALONE_S", "BEFORE_WORDS_S", "EmojisIn", "HirosEmoji", "UnknownMessage",
           "persons_emoji"]
