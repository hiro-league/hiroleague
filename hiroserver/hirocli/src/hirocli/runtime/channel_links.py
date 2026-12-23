"""Whether each channel's outside service is connected, and since when it isn't (Michel, Dec 23, 2026).

Part health (``part_health.py``) follows a channel's *program*. WhatsApp refused Hiro's version for a day and a half
while its program ran well: nobody was told, and no page showed it but the channel's own settings. ``ChannelLinks``
follows the *connection*, from what the plugin says (``channel.status``): when it dropped, why in words, and when it
came back. A channel that never connected (not linked yet) has no record here: that is setup, not an outage.

The record is in the core's state file, so an outage across a restart is one outage, and it covers the time the core
itself was off: a clean stop writes when the connections ended, and while one is up the time is written every
:data:`SEEN_EVERY_S`, for a power cut. The owner is told once when a connection has been down :data:`TOLD_AFTER_S`, and
once when one that was down that long is back (``on_turn``: the part notices). A shorter drop, a deploy or the nightly
backup's restart, is never told. The admin's bar shows one after :data:`SHOWN_AFTER_S` (``problems.py``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from ..domain.config import ChannelLink, links_are, load_state
from .part_health import CAME_BACK, WENT_DOWN, PartHealth
from .state_file import StateFile

log = Logger.get("PARTS")

WATCH_EVERY_S = 60.0  # how often the connections are looked at
SEEN_EVERY_S = 300.0  # how often a connection that is up is written as seen
SHOWN_AFTER_S = 120.0  # down this long, the admin shows it: a reconnect takes seconds
TOLD_AFTER_S = 600.0  # down this long, the owner is told, and told when it is back

CONNECTED = "connected"
# Said on the way to being connected: neither up nor down
_ON_THE_WAY = frozenset({"paired"})

TRYING = "Hiro keeps trying to connect."
_WHY = {
    "logged_out": "Its account was unlinked. Link it again in its settings.",
    "banned": "It blocked the account for a while.",
    "replaced": "Another program took over its connection. Press Reconnect in its settings.",
    "error": "It couldn't connect. Press Reconnect in its settings.",
}

# Told on the loop: (channel, down or back, since when it was down, when it came back or None, why it is down)
OnTurn = Callable[[str, str, datetime, datetime | None, str], None]


def why_words(state: str, detail: dict[str, Any]) -> str:
    """Why a connection is down and what helps, in a sentence or two. An error the plugin gave a code has the plugin's
    own words; any other error's text is the service's, not for a person, and stays in the logs."""
    words = str(detail.get("message") or "").strip() if detail.get("code") and state == "error" else ""
    if words:
        return words[0].upper() + words[1:].rstrip(".") + "."
    return _WHY.get(state, TRYING)


class ChannelLinks:
    """Each channel's connection to its service, kept on the server's context and in the state file."""

    def __init__(self, workspace_path: Path, state_file: StateFile, part_health: PartHealth) -> None:
        self._state_file = state_file
        self._part_health = part_health
        self._on_turn: OnTurn | None = None
        self._links: dict[str, ChannelLink] = load_state(workspace_path).links
        self._started = utc_now()
        # The last core ended without a clean stop (a power cut): a connection is down since it was last seen up
        for link in self._links.values():
            link.down_since = link.down_since or link.seen_at

    def on_turn(self, handler: OnTurn) -> None:
        """Who tells the owner (the part notices): set once, at start."""
        self._on_turn = handler

    # -- what happens to a connection ---------------------------------------------------------------------------

    def status(self, channel: str, state: str, detail: dict[str, Any]) -> None:
        """The plugin said how its connection is."""
        if state == CONNECTED:
            self._up(channel)
        elif state not in _ON_THE_WAY:
            self.dropped(channel, why_words(state, detail))

    def dropped(self, channel: str, why: str) -> None:
        """The connection ended, or is still down for another reason. The first drop's time stays."""
        link = self._links.get(channel)
        if link is None or (link.down_since and link.why == why):
            return
        if not link.down_since:
            link.down_since = utc_iso(utc_now())
            log.warning(f"⚠️ Channel connection down — {channel}: {why}", channel=channel)
        link.why = why
        self._save()

    def _up(self, channel: str) -> None:
        now = utc_now()
        link = self._links.get(channel)
        since = parse_iso8601_utc(link.down_since) if link is not None and link.down_since else None
        if link is not None and since is None:
            return  # said again while it is up
        self._links[channel] = ChannelLink(seen_at=utc_iso(now))
        if link is not None and since is not None:
            long = link.told or (now - since).total_seconds() >= TOLD_AFTER_S
            if long:
                self._links[channel].last_from = link.down_since or ""
                self._links[channel].last_until = utc_iso(now)
            log.info(f"✅ Channel connection back — {channel}", channel=channel,
                     down_s=round((now - since).total_seconds()))
            # Its program was down too: part health says it is back, once it has run a while
            if long and not self._part_health.is_down(channel):
                self._tell(channel, CAME_BACK, since, now, "")
        self._save()

    def gone(self, channel: str) -> None:
        """Switched off, removed or logged out by the owner: no outage."""
        if self._links.pop(channel, None) is not None:
            self._save()

    def only(self, channels: Iterable[str]) -> None:
        """At start: the channels switched on. One switched off while the core was off is no outage."""
        for channel in set(self._links) - set(channels):
            self.gone(channel)

    def stopping(self) -> None:
        """The server ends: every connection ends now."""
        now = utc_iso(utc_now())
        for link in self._links.values():
            link.down_since = link.down_since or now
        self._save()

    # -- what is asked of it ------------------------------------------------------------------------------------

    def down(self, channel: str) -> ChannelLink | None:
        """A channel's connection when it has been down long enough to show, counted from the core's start at the
        earliest: a core just started is given its time to connect."""
        link = self._links.get(channel)
        if link is None or not link.down_since or self._down_here_s(link) < SHOWN_AFTER_S:
            return None
        return link

    def all_down(self) -> dict[str, ChannelLink]:
        return {name: link for name in sorted(self._links) if (link := self.down(name)) is not None}

    def away_when(self, channel: str, sent: datetime) -> tuple[datetime, datetime] | None:
        """The last long outage of a channel, from and until, when a message was sent during it."""
        link = self._links.get(channel)
        if link is None or not link.last_from or not link.last_until:
            return None
        since, until = parse_iso8601_utc(link.last_from), parse_iso8601_utc(link.last_until)
        return (since, until) if since <= sent <= until else None

    def _down_here_s(self, link: ChannelLink) -> float:
        return (utc_now() - max(parse_iso8601_utc(link.down_since or ""), self._started)).total_seconds()

    # -- the watch ----------------------------------------------------------------------------------------------

    async def watch(self, stop_event: asyncio.Event) -> None:
        """A part of the server: look at the connections until it stops."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=WATCH_EVERY_S)
            except TimeoutError:
                self.look()

    def look(self) -> None:
        """One round: a connection down long enough is told, once; one that is up is written as seen."""
        now = utc_now()
        changed = False
        for channel, link in self._links.items():
            if not link.down_since:
                if now - parse_iso8601_utc(link.seen_at) >= timedelta(seconds=SEEN_EVERY_S):
                    link.seen_at = utc_iso(now)
                    changed = True
                continue
            since = parse_iso8601_utc(link.down_since)
            if link.told or (now - since).total_seconds() < TOLD_AFTER_S or self.down(channel) is None:
                continue
            link.told = changed = True
            if not self._part_health.is_down(channel):  # its program is down: the owner was told that
                self._tell(channel, WENT_DOWN, since, None, link.why or TRYING)
        if changed:
            self._save()

    def _tell(self, channel: str, turn: str, since: datetime, until: datetime | None, why: str) -> None:
        if self._on_turn is None:
            return
        try:
            self._on_turn(channel, turn, since, until, why)
        except Exception:  # telling the owner never stops the channel's events
            log.error("❌ Parts: the owner couldn't be told a connection's state", channel=channel, turn=turn,
                      exc_info=True)

    def _save(self) -> None:
        self._state_file.change(links_are(self._links))
