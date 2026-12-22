"""Which web addresses this chat holds, and who gave them (Hiro Harness, "The web").

Hiro opens an address only when it stands in the chat: one the person wrote, or one a search or a page showed, that
day or earlier. One only Hiro wrote is refused: words a page hid for him can make him write an address that carries
what he knows about the person, and an address made that way was never shown.

- **The person's** are read from their messages.
- **A search's and a page's** are kept beside the tool's record, on the person's message (:data:`ADDRESSES`), since the
  record itself holds only the start of the tool's answer. A running turn keeps its own in :class:`TurnWeb` (the
  turn's scope sets it, ``runtime/agent_graph/turn_scope.py``): its record may not be written yet.
- **Only the person's** (:attr:`Given.public` False): one they pasted can be private, so it is never handed to an
  outside service. The links on a page only they gave count the same, for they can be private too. An address a search,
  or a page the web already shows, gave is public whoever else wrote it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened

from .addresses import host_of, names_a_page, spans, written_in

# What a tool's record keeps beside its answer: the addresses it showed, and whether they are only the person's
ADDRESSES = "addresses"
ONLY_THEIRS = "only_the_persons"


@dataclass(frozen=True)
class Given:
    """An address that stands in the chat; ``public``: a search or a public page showed it."""

    public: bool


@dataclass
class TurnWeb:
    """A running turn's chat, and the addresses its own searches and pages showed so far (public or not)."""

    workspace_path: Path
    channel_id: int
    shown: dict[str, bool] = field(default_factory=dict)

    def show(self, addresses: Iterable[str], *, public: bool) -> None:
        for address in addresses:
            self.shown[address] = public or self.shown.get(address, False)

    def given(self, address: str) -> Given | None:
        """Who gave ``address`` (in its one form); None when it stands nowhere in the chat (blocking)."""
        here = self.shown.get(address)
        if here:
            return Given(public=True)
        earlier = _earlier(self.workspace_path, self.channel_id, address)
        if earlier is None:
            return None if here is None else Given(public=False)
        return earlier

    def for_a_search(self, words: str) -> str:
        """``words`` without the page addresses only the person gave (blocking): a link they pasted never goes to a
        search service."""
        for written, forms in list(spans(words)):
            if any(names_a_page(f) for f in forms) and not any((g := self.given(f)) and g.public for f in forms):
                words = words.replace(written, " ")
        return " ".join(words.split())


def record(addresses: Iterable[str], *, public: bool) -> dict[str, Any]:
    """What a tool's record keeps of the addresses it showed."""
    kept: dict[str, Any] = {ADDRESSES: sorted(set(addresses))}
    return kept if public else {**kept, ONLY_THEIRS: True}


def _earlier(workspace_path: Path, channel_id: int, address: str) -> Given | None:
    """Who gave ``address`` in the chat's kept messages, the one being answered with them."""
    from ...domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    # The host is in every way of writing the address, but one in another alphabet, whose letters are read from the
    # messages themselves
    host = host_of(address)
    like = "" if host.startswith("xn--") or ".xn--" in host else host
    with opened(str(data_db_path(workspace_path))) as conn:
        kept = conn.execute(
            "SELECT metadata FROM messages WHERE channel_id = ? AND sender_type = 'user' AND json_valid(metadata) "
            f"AND instr(metadata, '\"{ADDRESSES}\"') AND instr(metadata, ?)",  # noqa: S608
            (channel_id, json.dumps(address))).fetchall()
        written = conn.execute(
            "SELECT body FROM messages WHERE channel_id = ? AND sender_type = 'user' AND instr(lower(body), ?)",
            (channel_id, like)).fetchall()
    theirs = False
    for (meta,) in kept:
        for one in _records(json.loads(meta)):
            if address in one[ADDRESSES]:
                if not one.get(ONLY_THEIRS):
                    return Given(public=True)
                theirs = True
    if theirs or any(address in written_in(str(body or "")) for (body,) in written):
        return Given(public=False)
    return None


def _records(meta: Any) -> Iterator[dict[str, Any]]:
    """What a message's tools kept of the addresses they showed."""
    agent = meta.get("agent") if isinstance(meta, dict) else None
    for tool in (agent.get("tools") if isinstance(agent, dict) else None) or []:
        kept = tool.get("kept") if isinstance(tool, dict) else None
        if isinstance(kept, dict) and isinstance(kept.get(ADDRESSES), list):
            yield kept


_TURN: ContextVar[TurnWeb | None] = ContextVar("hiro_turn_web", default=None)


def begin(turn: TurnWeb) -> Token[TurnWeb | None]:
    """From here, the web tools open what ``turn``'s chat holds; hand the token to :func:`end`."""
    return _TURN.set(turn)


def end(token: Token[TurnWeb | None]) -> None:
    _TURN.reset(token)


@contextmanager
def turn_web(turn: TurnWeb) -> Iterator[TurnWeb]:
    """A block that runs as one turn (tests)."""
    token = begin(turn)
    try:
        yield turn
    finally:
        end(token)


def current() -> TurnWeb | None:
    """The running turn's; None outside a turn."""
    return _TURN.get()
