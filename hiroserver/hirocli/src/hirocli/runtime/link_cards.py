"""The card of a link Hiro sends, from the message's side (Hiro Harness, "The web"): made in the background once the
message is kept, saved with it, and shown wherever the message is.

- **The device app and the admin** show the words at once. When the card is saved, the person's devices are told with
  ``message.content_added``; the admin's open chat reads the message again while it waits for its card.
- **WhatsApp can't add to a message it sent,** so there the card is part of it: the message's place waits a few seconds
  at most, then goes, with its card or without. The wait is the place's own earliest time, so no send line stands still
  for it, and a core that stops meanwhile sends the message without its card when it is back. When another message, or
  the reply's own voice, is ready for that chat, the waiting one goes first, as it is.

A card that can't be made, or a failure here, leaves the message as it is. What a card holds, and which links get one:
``services/web/card.py``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons.log import Logger

from ..domain import link_cards, reply_delivery
from ..services.web import card, shown
from ..services.web.card import Link
from ..services.web.shown import TurnWeb
from .envelope_factory import EnvelopeFactory

if TYPE_CHECKING:
    from ..domain.reply_delivery import DeliveryRow
    from ..domain.said import Kind
    from .server_context import ServerContext

log = Logger.get("LINK_CARD")

# How long a WhatsApp message waits for its card, and how long its place says so: past it the outbox sends it, when
# the one that waits for the card is gone (the core stopped)
WAIT_S = 5.0
PLACE_WAITS_S = 12.0
# How long making one may take: in the device app and the admin it may join later than on WhatsApp. An open chat reads
# the message again for longer than that, so a card made at the last moment is seen
MAKE_LIMIT_S = 20.0
READ_AGAIN_S = 60.0


@dataclass(frozen=True)
class ToMake:
    """The card a message is to have: its link, and the chat that showed it."""

    link: Link
    chat: TurnWeb

    @staticmethod
    def place_waits(now: datetime) -> datetime:
        """When the message's WhatsApp place goes at the latest."""
        return now + timedelta(seconds=PLACE_WAITS_S)

    @staticmethod
    def details(now: datetime) -> dict[str, str]:
        """What the message says while its card is being made."""
        return link_cards.awaited(now + timedelta(seconds=READ_AGAIN_S))


async def to_make(workspace_path: Path, kind: Kind, words: str, conversation_id: int | None) -> ToMake | None:
    """The card a message of ``kind`` is to have; None when it has no link that gets one. Never raises: the message
    goes either way."""
    if not kind.cards or conversation_id is None or "://" not in words:
        return None
    turn = shown.current()  # the reply's own turn: what its tools showed may not be saved yet
    chat = turn if turn is not None and turn.channel_id == conversation_id else TurnWeb(workspace_path, conversation_id)
    try:
        link = await asyncio.to_thread(card.link_of, words, chat)
    except Exception:  # a failed read of the chat leaves the card out; logged
        log.error("❌ Link card: whether the message's link may have one couldn't be read — it goes without",
                  conversation=conversation_id, exc_info=True)
        return None
    if link is None:
        log.info("🔗 Link card not made — nobody showed the message's first link in this chat",
                 conversation=conversation_id)
        return None
    return ToMake(link, chat)


@dataclass
class _Held:
    """A message whose place on ``channel`` waits for its card; ``frame``: a reply's, which its send line takes."""

    row_id: int
    external_id: str
    conversation_id: int
    channel: str
    frame: UnifiedMessage | None
    going: asyncio.Task[None] | None = None
    in_line: bool = False  # let go, and behind what its send line holds


class LinkCards:
    """Makes the messages' cards, and lets the messages that wait for one go. ``enqueue`` puts a frame on its send
    line; ``hand_place`` hands one place of a kept message over now."""

    def __init__(self, ctx: ServerContext, enqueue: Callable[[UnifiedMessage], Awaitable[None]],
                 hand_place: Callable[[int, str], Awaitable[Any]]) -> None:
        self._ctx = ctx
        self._enqueue = enqueue
        self._hand_place = hand_place
        self._held: dict[int, _Held] = {}
        self._jobs: set[asyncio.Task[None]] = set()

    def hold(self, row_id: int, external_id: str, conversation_id: int, channel: str,
             frame: UnifiedMessage | None = None) -> None:
        """The message's place on ``channel`` waits for its card: :meth:`make` follows."""
        self._held[row_id] = _Held(row_id, external_id, conversation_id, channel, frame)

    def make(self, asked: ToMake, row_id: int, external_id: str, conversation_id: int) -> None:
        """Make the kept message's card in the background, its words having gone to the person's devices."""
        self._start(self._run(asked, row_id, external_id, conversation_id), f"link-card-{external_id}")

    async def _run(self, asked: ToMake, row_id: int, external_id: str, conversation_id: int) -> None:
        making = self._start(self._card(asked, row_id, external_id, conversation_id), f"link-card-made-{external_id}")
        held = self._held.get(row_id)
        if held is not None:
            await asyncio.wait({making}, timeout=WAIT_S)
            if not making.done() and held.going is None:
                log.info(f"🔗 Link card not ready within {WAIT_S:g} s — the message goes on {held.channel} without it",
                         msg_id=external_id, channel=held.channel)
            await self._let_go(held, on_its_line=True)

    async def _card(self, asked: ToMake, row_id: int, external_id: str, conversation_id: int) -> None:
        path = Path(self._ctx.workspace_path)
        made = None
        try:
            async with asyncio.timeout(MAKE_LIMIT_S):
                made = await card.make(asked.link, asked.chat)
        except TimeoutError:
            log.info(f"🔗 Link card not made — it took more than {MAKE_LIMIT_S:g} s", msg_id=external_id)
        except Exception:  # a page this code can't take leaves the message without its card; logged
            log.error("❌ Link card: making one failed — the message stays without it", msg_id=external_id,
                      exc_info=True)
        if made is None:
            await asyncio.to_thread(link_cards.no_card, path, row_id)
            return
        content = await asyncio.to_thread(link_cards.keep, path, made, row_id=row_id, external_id=external_id,
                                          conversation_id=conversation_id)
        if content is None:
            log.info("🔗 Link card dropped — its message was deleted meanwhile", msg_id=external_id)
            return
        await self._enqueue(EnvelopeFactory.content_added_event(conversation_id, external_id, content))

    # -- the messages that wait for their card -----------------------------------------------------------------------

    def on_its_line(self, external_id: str) -> None:
        """The frame of a message let go is its send line's turn now."""
        self._held = {k: h for k, h in self._held.items() if not (h.in_line and h.external_id == external_id)}

    async def go_before(self, row: DeliveryRow) -> None:
        """Another message of the chat is ready to go: those kept before it that wait for their card go first, as
        they are."""
        await self._first([h for h in self._held.values() if h.conversation_id == row.channel_id
                           and h.channel == row.channel and h.row_id < row.id])

    async def go_before_its_voice(self, external_id: str, channel: str) -> None:
        """A message's voice is ready to go: the message goes first, as it is."""
        await self._first([h for h in self._held.values() if h.external_id == external_id and h.channel == channel])

    async def _first(self, held: list[_Held]) -> None:
        for one in sorted(held, key=lambda h: h.row_id):
            if one.going is None:
                log.info("🔗 Link card not waited for — something else follows in the chat, so its message goes now",
                         msg_id=one.external_id, channel=one.channel)
            await self._let_go(one, on_its_line=False)

    async def _let_go(self, held: _Held, *, on_its_line: bool) -> None:
        """The held place goes, once however many ask; whoever asks waits until it went. ``on_its_line``: a reply
        takes its turn on its send line, behind what is being sent there; what is about to pass it there takes it out
        of the line (a place goes once)."""
        while True:
            if held.going is None or (held.in_line and not on_its_line):
                held.in_line = False
                held.going = self._start(self._go(held, on_its_line), f"link-card-goes-{held.external_id}")
            going = held.going
            await asyncio.wait({going})
            # Put in its line while this one waited: it would go after what is about to pass it there
            if going is held.going and (on_its_line or not held.in_line):
                return

    async def _go(self, held: _Held, on_its_line: bool) -> None:
        await asyncio.to_thread(reply_delivery.go_now, self._ctx.workspace_path, held.row_id, held.channel)
        if on_its_line and held.frame is not None:
            held.in_line = True
            await self._enqueue(held.frame)
            return
        try:
            await self._hand_place(held.row_id, held.channel)
        finally:
            self._held.pop(held.row_id, None)

    # -- the jobs ----------------------------------------------------------------------------------------------------

    def _start(self, work: Any, name: str) -> asyncio.Task[None]:
        job = asyncio.get_running_loop().create_task(work, name=name)
        self._jobs.add(job)
        job.add_done_callback(self._ended)
        return job

    def _ended(self, job: asyncio.Task[None]) -> None:
        self._jobs.discard(job)
        if not job.cancelled() and (exc := job.exception()) is not None:
            log.error("❌ Link card: its job failed — a message that waited for it goes with the outbox",
                      error=str(exc), exc_info=(type(exc), exc, exc.__traceback__))

    async def settled(self) -> None:
        """Until every card asked for is made or given up, and every message let go (tests)."""
        while self._jobs:
            await asyncio.wait(set(self._jobs))

    async def stop(self) -> None:
        """Ends what is being made (the server stops): a message that waits goes without its card at the next start."""
        jobs = list(self._jobs)
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


__all__ = ["LinkCards", "ToMake", "to_make"]
