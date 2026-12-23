"""The core reads a page itself, or the picture of a link's card (Hiro Harness, "The web"): one GET through the guard,
within a size and a time.

- **Every hop is checked** (``guard.py``): the address asked and each one it redirects to, and the connection goes to
  the very address checked. The page's certificate is still checked against its name.
- **It carries nothing of the person's:** no cookie, no language, no address it came from, no proxy setting of the
  machine's.
- **It stops** at a page's size (what was read by then is kept, and said to be cut) and at the time limit.
"""

from __future__ import annotations

import asyncio
import zlib
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from . import guard
from .addresses import one_form

# A page's limits: how long it may take whole, how much of it is read, how many times it may send elsewhere
TIME_LIMIT_S = 15.0
_STEP_S = 8.0  # one connection, or one wait for more of the page
SIZE_LIMIT = 3_000_000
REDIRECTS = 5

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; web-reader/1.0)",
    "Accept-Encoding": "gzip, deflate",
}


@dataclass(frozen=True)
class Wanted:
    """What is asked of an address: the kinds that are taken, how much of one is read, and its name in a refusal."""

    name: str
    accept: str
    kinds: tuple[str, ...]
    size_limit: int


PAGE = Wanted("page of words", "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
              ("text/html", "application/xhtml+xml", "text/plain", "text/markdown"), SIZE_LIMIT)
PICTURE = Wanted("picture", "image/jpeg,image/png,image/webp;q=0.9,image/*;q=0.5",
                 ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif", "image/avif"), 6_000_000)


class NotRead(Exception):
    """The page can't be read here: ``why`` is for the log, and never holds the address."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Fetched:
    address: str  # where it was in the end
    kind: str  # its type, "text/html"
    charset: str | None  # as its answer names it
    body: bytes
    cut: bool  # longer than what is read of a page


def _transport() -> httpx.AsyncBaseTransport:
    """The connection out (tests lead it to a server on this computer)."""
    return httpx.AsyncHTTPTransport(trust_env=False)


async def fetch(address: str, wanted: Wanted = PAGE) -> Fetched:
    """What is at ``address`` (in its one form), a page unless a picture is ``wanted``. :class:`guard.InsideHome` when
    it, or one it redirects to, leads inside the home; :class:`NotRead` when it doesn't answer, refuses, or is
    something else."""
    try:
        async with asyncio.timeout(TIME_LIMIT_S), httpx.AsyncClient(
            transport=_transport(), timeout=_STEP_S, follow_redirects=False, trust_env=False,
        ) as client:
            for _ in range(REDIRECTS + 1):
                there = await _hop(client, address, wanted)
                if isinstance(there, Fetched):
                    return there
                address = there
        raise NotRead(f"it redirects more than {REDIRECTS} times")
    except TimeoutError as exc:
        raise NotRead(f"no whole page within {TIME_LIMIT_S:.0f} s") from exc
    except (httpx.HTTPError, httpx.InvalidURL, OSError, UnicodeError, zlib.error) as exc:
        raise NotRead(type(exc).__name__) from exc


async def _hop(client: httpx.AsyncClient, address: str, wanted: Wanted) -> Fetched | str:
    """One request: what is wanted, or the address it redirects to."""
    parts = urlsplit(address)
    host = parts.hostname or ""
    ip = await guard.reachable(host, parts.port or (443 if parts.scheme == "https" else 80))
    request = client.build_request(
        "GET", httpx.URL(address).copy_with(host=str(ip)), headers={**_HEADERS, "Accept": wanted.accept, "Host": parts.netloc},
        extensions={"sni_hostname": host},
    )
    answer = await client.send(request, stream=True)
    try:
        if answer.has_redirect_location:
            there = one_form(urljoin(address, answer.headers["location"]))
            if there is None:
                raise NotRead("it redirects to something that is no web address")
            return there
        if answer.status_code != 200:
            raise NotRead(f"it answered {answer.status_code}")
        kind = answer.headers.get("content-type", "text/html").split(";")[0].strip().lower()
        if kind not in wanted.kinds:
            raise NotRead(f"it is no {wanted.name} ({kind[:40]})")
        body, cut = await _read(answer, wanted.size_limit)
        return Fetched(address=address, kind=kind, charset=answer.charset_encoding, body=body, cut=cut)
    finally:
        await answer.aclose()


async def _read(answer: httpx.Response, size_limit: int) -> tuple[bytes, bool]:
    """The body, unpacked here a bounded piece at a time (a small packed answer can unpack to gigabytes), and whether
    it was cut at the size limit."""
    packing = answer.headers.get("content-encoding", "").strip().lower()
    if packing not in ("", "identity", "gzip", "x-gzip", "deflate"):
        raise NotRead("it is packed in a way it wasn't asked for")
    unpack = None if packing in ("", "identity") else zlib.decompressobj(wbits=47)  # gzip or zlib, by its first bytes
    body = bytearray()
    async for piece in answer.aiter_raw():
        room = size_limit + 1 - len(body)
        body += piece[:room] if unpack is None else unpack.decompress(piece, room)
        if len(body) > size_limit:
            return bytes(body[:size_limit]), True
    return bytes(body), False
