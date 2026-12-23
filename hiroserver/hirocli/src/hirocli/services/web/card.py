"""The card of a link Hiro sends (Hiro Harness, "The web"): a small picture, a title and a line about the page.

Hiro only writes the link; code makes its card, once, with no AI call. A message has one card, its first link's.

- **Only for an address that stands in the chat** (``shown.py``): one only Hiro wrote gets none, for the reason he may
  not open it, and is never asked for.
- **From what the page says of itself** for a shared link (``page.shared``), read through the guard as any page is. A
  page that says nothing, refuses or sends on to another page: the title the search gave for that address, alone. With
  neither, there is no card.
- **Its picture** is asked for through the same guard, and only the core's own small copy is kept, so the phone and the
  browser never ask the site.
- **Inside the home:** a link that leads there, or a page that sends on to there, gets no card, whatever a search said;
  a card whose picture is there goes without it.
"""

from __future__ import annotations

import asyncio
import io
import time
from dataclasses import dataclass
from urllib.parse import urljoin

from PIL import Image, ImageOps

from hiro_commons.log import Logger

from . import fetch, guard, page
from .addresses import one_form, same_page, spans
from .page import Shared
from .shown import TurnWeb

log = Logger.get("WEB.CARD")

# The small copy: its longest side, and the most it weighs (WhatsApp carries it inside the message)
PICTURE_SIDE = 600
PICTURE_BYTES = 60_000
_QUALITIES = (82, 70, 55, 40)
# Smaller than this is a mark or a counter, not a picture of the page; more points than this isn't unpacked
_LEAST_SIDE = 80
_MOST_POINTS = 40_000_000


@dataclass(frozen=True)
class Link:
    """A link that may have a card: as it stands in the message, and in its one form."""

    written: str
    address: str


@dataclass(frozen=True)
class Picture:
    """The core's own small copy of a page's picture."""

    jpeg: bytes
    width: int
    height: int


@dataclass(frozen=True)
class Card:
    url: str  # the link as the message holds it
    title: str
    line: str = ""
    picture: Picture | None = None


def link_of(words: str, chat: TurnWeb) -> Link | None:
    """The first link of a message, when its address stands in the chat (blocking); None when the message has none, or
    only Hiro wrote it. A link is an address with its scheme: "main.py" is a name, not one."""
    written, forms = next(((w, f) for w, f in spans(words) if "://" in w), ("", frozenset()))
    # The longest reading first: what a sentence puts after an address isn't always the address's own
    for end in range(len(written), 0, -1):
        address = one_form(written[:end])
        if address in forms and chat.given(address) is not None:
            return Link(written[:end], address)
    return None


async def make(link: Link, chat: TurnWeb) -> Card | None:
    """The link's card, or None when nothing says what its page is. No line names the address."""
    started = time.perf_counter()
    said, at, why = Shared(), link.address, "it says nothing of itself"
    try:
        there = await fetch.fetch(link.address)
        if same_page(there.address, link.address):
            said, at = await asyncio.to_thread(page.shared, there), there.address
        else:
            why = "it sends on to another page"
    except guard.InsideHome:
        log.warning("🛑 Link card not made — the link, or where it sends to, is inside the home", why="inside_home",
                    elapsed_ms=_ms(started))
        return None
    except fetch.NotRead as exc:
        why = exc.why
    if not said.title:
        found = await asyncio.to_thread(chat.found, link.address)
        if found is None:
            log.info(f"🔗 Link card not made — {why}, and no search found the page", why=why, elapsed_ms=_ms(started))
            return None
        # A fix: the search's own line of a page was often its cookie notice, and the card showed it
        said = Shared(title=found.title, line=said.line, picture=said.picture)
    picture = await _picture(urljoin(at, said.picture)) if said.picture else None
    log.info(f"🔗 Link card made — {'with' if picture else 'without'} a picture", picture_bytes=len(picture.jpeg) if picture else 0,
             elapsed_ms=_ms(started))
    return Card(url=link.written, title=said.title, line=said.line, picture=picture)


async def _picture(address: str) -> Picture | None:
    """The small copy of the picture at ``address``; None when it can't be had: the card goes without
    it."""
    asked = one_form(address)
    why = "its address is no web address"
    try:
        if asked is not None:
            there = await fetch.fetch(asked, fetch.PICTURE)
            if not there.cut:
                return await asyncio.to_thread(small, there.body)
            why = "it is too big"
    except guard.InsideHome:
        log.warning("🛑 Link card's picture refused — it is inside the home", why="inside_home")
        return None
    except (fetch.NotRead, NoPicture) as exc:
        why = str(exc)
    log.info(f"🔗 Link card without its picture — {why}", why=why)
    return None


class NoPicture(Exception):
    """What a page names as its picture can't be shown as one."""


def small(body: bytes) -> Picture:
    """The core's own small copy, a JPEG on white, turned the right way up (blocking)."""
    try:
        with Image.open(io.BytesIO(body)) as opened:
            if min(opened.size) < _LEAST_SIDE or opened.width * opened.height > _MOST_POINTS:
                raise NoPicture("it is too small or too large to show")
            opened.draft("RGB", (PICTURE_SIDE * 2, PICTURE_SIDE * 2))  # a big JPEG is read smaller, in a tenth of the time
            seen = ImageOps.exif_transpose(opened).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise NoPicture(f"it can't be read ({type(exc).__name__})") from exc
    seen.thumbnail((PICTURE_SIDE, PICTURE_SIDE), Image.Resampling.LANCZOS)
    flat = Image.new("RGB", seen.size, (255, 255, 255))
    flat.paste(seen, mask=seen.getchannel("A"))
    copy = b""
    for quality in _QUALITIES:
        out = io.BytesIO()
        flat.save(out, format="JPEG", quality=quality, optimize=True)
        copy = out.getvalue()
        if len(copy) <= PICTURE_BYTES:
            break
    return Picture(copy, *flat.size)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)
