"""Telling the owner that a part of the core went down, and that it is back (Ground B, phase 6).

Part health (``part_health.py``) calls :meth:`PartNotices.tell` once when a part goes down (past its restarts allowed)
and once when it is back. Each is one event of the event hub, the kind :data:`~.event_hub.PART_STATE`, for the owner:
it passes the gate as the house's own notice, and Delivery sends it in plain words to the owner's WhatsApp, where it
waits for quiet hours to end (Michel, Dec 7, 2026). It is in no chat (Michel, Dec 25, 2026): the admin's pages and
the owner's phone show what is wrong now as a warning (``problems.py``), which is all there is when WhatsApp is the part
that is down, or the owner has no WhatsApp number. It is never marked as started by Hiro, so it never uses up the
owner's limits. One that couldn't be sent is in the logs and on the Events page, and isn't tried again.

An AI profile close to its daily limit (``services/ai_ask/limit_warning.py``) is told the same way, once a day: what is
used, and what happens at the limit. Its WhatsApp copy isn't sent when quiet hours end after midnight, since the limit
starts again then. No AI writes any of these, so none uses the limit it tells of.

A channel's connection to its service (``channel_links.py``) is told the same way, once it has been down long enough:
that it is down, with why and what helps, and that Hiro is back, with from when until when he was off it. A return
the missed-messages notice already told the owner of isn't said twice.

Each notice is the story ``core.part_state``, titled with the part and its state ("The devices channel is down,
trying every 60 s").
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import human_datetime, utc_iso, utc_now

from ..domain.data_store import data_db_path
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.said import MISSED_NOTICE
from ..services.ai_ask.limit_warning import warning_for
from . import stories
from .delivery import ABOUT, CONNECTION, PART, TEXT, TURN, USER, WHY
from .event_hub import PART_STATE
from .part_health import CAME_BACK, WENT_DOWN
from .scheduler import NEVER, SKIP

if TYPE_CHECKING:
    from ..domain.wake_ups import Job
    from .event_hub import EventHub
    from .scheduler import Registration

log = Logger.get("PARTS")

# After a channel is back, its held messages arrive in a burst and their notice waits a few seconds to gather them
# (``missed_messages.NOTICE_QUIET_S``): the owner's own is looked for after this long
BACK_WAIT_S = 20.0

# A notice's turn when a job of a part has no tries left
GAVE_UP = "gave up"
# A notice's turn when an AI profile is close to its daily limit
LIMIT_CLOSE = "limit close"

# How the owner reads each part's name, and what waits while it is down
# The core itself, as a notice names it when it was ended for a stuck main loop (Ground B, phase 12)
CORE = "core"
_NAMES = {"devices": "The devices channel", "whatsapp": "WhatsApp", "gateway": "The phones' gateway", CORE: "Hiro's core",
          # The core's own parts started again when they end with an error (server_process)
          "channel connections": "The watch over the channels' connections",
          "scheduler": "Hiro's job runner", "AI background": "Hiro's AI background work", "metrics": "The metrics"}
_WAITS = {
    "devices": "Phone chat and reminders on phones wait until it is back.",
    "gateway": "Phone chat and reminders on phones wait until it is back.",
    "whatsapp": "WhatsApp chats wait until it is back.",
}


def part_name(part: str) -> str:
    return _NAMES.get(part, f"The {part} channel")


def notice_title(part: str, turn: str, wait_s: float) -> str:
    """The story's title, and the start of the notice: "The devices channel is down, trying every 60 s"."""
    name = part_name(part)
    if turn == WENT_DOWN:
        return f"{name} is down, trying every {wait_s:.0f} s"
    return f"{name} is back"


def notice_words(part: str, turn: str, wait_s: float) -> str:
    """What the owner reads, in plain words."""
    name = part_name(part)
    if turn == WENT_DOWN:
        waits = _WAITS.get(part, "What it carries waits until it is back.")
        return (f"{name} keeps stopping, so it is down. Hiro keeps trying to start it every {wait_s:.0f} s, and you "
                f"can start it again on the Extensions page. {waits}")
    return f"{name} is back and working again."


def away_words(channel: str, since: datetime, until: datetime, now: datetime | None = None) -> str:
    """The time Hiro was off a channel: "I was off WhatsApp from Mon, Dec 21, 11:20 PM until Today, 4:01 PM."."""
    return f"I was off {part_name(channel)} from {human_datetime(since, now)} until {human_datetime(until, now)}."


def link_words(channel: str, turn: str, since: datetime, until: datetime | None, why: str,
               now: datetime | None = None) -> str:
    """What the owner reads when a channel's connection is down, or back."""
    if turn == WENT_DOWN or until is None:
        return f"{part_name(channel)} has been down since {human_datetime(since, now)}. {why}"
    return f"I'm back. {away_words(channel, since, until, now)}"


def _told_of_missed(workspace_path: Path, user_id: int, since: datetime) -> bool:
    """Whether a person got a missed-messages notice since a time (blocking)."""
    with opened(data_db_path(workspace_path)) as conn:
        return conn.execute(
            "SELECT 1 FROM messages m JOIN channels c ON c.id = m.channel_id WHERE c.user_id = ? AND m.created_at >= ? "
            "AND m.sender_type = 'agent' AND json_valid(m.metadata) AND json_extract(m.metadata, '$.said.kind') = ? "
            "LIMIT 1", (user_id, utc_iso(since), MISSED_NOTICE.name)).fetchone() is not None


def _owner(workspace_path: Path) -> tuple[str, int] | None:
    """The owner's person id and chat user (blocking); None when the family list has no owner yet."""
    from ..domain.people import list_people
    from ..domain.talkers import chat_user_for, owner_person

    people = list_people(workspace_path)
    owner = owner_person(people)
    user_id = chat_user_for(workspace_path, owner, people)
    if user_id is None:
        return None
    return (owner.person_id if owner is not None else ""), user_id


class PartNotices:
    """Hands each change of a part's state to the event hub, as a notice for the owner."""

    def __init__(self, workspace_path: Path, hub: EventHub) -> None:
        self._path = workspace_path
        self._hub = hub

    def tell(self, part: str, turn: str, wait_s: float) -> None:
        """Part health's call, on the loop: the notice runs on its own, so the part's supervisor never waits on it."""
        self._pages_read_again()
        tasks.keep(self.send(part, turn, wait_s), name=f"part-notice-{part}-{turn}")

    def _pages_read_again(self) -> None:
        """The warning on the owner's phone follows a part's state (the admin's pages ask by themselves)."""
        get_domain_event_bus().publish(DomainEvent(DomainEventType.PROBLEMS_CHANGED, self._path, {}))

    async def send(self, part: str, turn: str, wait_s: float) -> str:
        """Send one notice through the hub; answers what became of it (sent, failed, or why it wasn't sent)."""
        if turn not in (WENT_DOWN, CAME_BACK):
            raise ValueError(f"A part's state is down or back, not {turn!r}")
        title = notice_title(part, turn, wait_s)
        with stories.started(stories.PART_STATE, "parts.notice", title=title, area="PARTS", own=True, part=part,
                             turn=turn):
            owner = await asyncio.to_thread(_owner, self._path)
            if owner is None:
                log.warning(f"⚠️ Parts: {title} — nobody told, the family list has no owner yet", part=part)
                return "no owner"
            person_id, user_id = owner
            now = utc_now()
            event = PART_STATE.event(
                for_person=person_id, sending_id=f"part:{part}:{turn}:{utc_iso(now)}",
                carries={USER: user_id, TEXT: notice_words(part, turn, wait_s), ABOUT: part_name(part),
                         WHY: "A part's state", PART: part, TURN: turn},
            )
            outcome = await self._hub.receive(event)
            log.info(f"Parts: the notice for the owner — {title}: {outcome.what}", part=part, turn=turn, outcome=outcome.what)
            return outcome.what

    def tell_link(self, channel: str, turn: str, since: datetime, until: datetime | None, why: str) -> None:
        """The channel connections' call, on the loop: the notice runs on its own."""
        self._pages_read_again()
        tasks.keep(self.send_link(channel, turn, since, until, why), name=f"link-notice-{channel}-{turn}")

    async def send_link(self, channel: str, turn: str, since: datetime, until: datetime | None, why: str) -> str:
        """Send one notice of a channel's connection; answers what became of it."""
        title = f"{part_name(channel)}'s connection is {'down' if turn == WENT_DOWN else 'back'}"
        if until is not None:
            await asyncio.sleep(BACK_WAIT_S)
        with stories.started(stories.PART_STATE, "parts.notice", title=title, area="PARTS", own=True, part=channel,
                             turn=turn):
            owner = await asyncio.to_thread(_owner, self._path)
            if owner is None:
                log.warning(f"⚠️ Parts: {title} — nobody told, the family list has no owner yet", part=channel)
                return "no owner"
            person_id, user_id = owner
            if until is not None and await asyncio.to_thread(_told_of_missed, self._path, user_id, until):
                log.info(f"Parts: {title} — the owner's missed-messages notice said it", part=channel, turn=turn)
                return "said already"
            event = PART_STATE.event(
                for_person=person_id, sending_id=f"link:{channel}:{turn}:{utc_iso(since)}",
                carries={USER: user_id, TEXT: link_words(channel, turn, since, until, why), ABOUT: part_name(channel),
                         WHY: "A part's state", PART: channel, TURN: turn, CONNECTION: channel},
            )
            outcome = await self._hub.receive(event)
            log.info(f"Parts: the notice for the owner — {title}: {outcome.what}", part=channel, turn=turn, outcome=outcome.what)
            return outcome.what

    def tell_core_restarted(self, in_a_row: int) -> None:
        """The core was ended for a stuck main loop and its service started it again (Ground B, phase 12): one notice
        for the owner, at the start after it."""
        tasks.keep(self._send_core_restarted(in_a_row), name="part-notice-core")

    async def _send_core_restarted(self, in_a_row: int) -> str:
        title = "Hiro's core stopped answering and was started again"
        with stories.started(stories.PART_STATE, "parts.notice", title=title, area="PARTS", own=True, part=CORE,
                             turn=CAME_BACK):
            owner = await asyncio.to_thread(_owner, self._path)
            if owner is None:
                log.warning(f"⚠️ Parts: {title} — nobody told, the family list has no owner yet", part=CORE)
                return "no owner"
            person_id, user_id = owner
            now = utc_now()
            words = ("Hiro's core stopped answering for a long while, so it was ended and started again. It works "
                     "again; anything that was running then was cut, and the Logs page says where it was held.")
            event = PART_STATE.event(
                for_person=person_id, sending_id=f"part:{CORE}:{CAME_BACK}:{utc_iso(now)}",
                carries={USER: user_id, TEXT: words, ABOUT: part_name(CORE), WHY: "A part's state", PART: CORE,
                         TURN: CAME_BACK},
            )
            outcome = await self._hub.receive(event)
            log.info(f"Parts: the notice for the owner — {title}: {outcome.what}", part=CORE, in_a_row=in_a_row,
                     outcome=outcome.what)
            return outcome.what

    async def limit_close(self, event: DomainEvent) -> None:
        """An AI profile came close to its daily limit (the bus)."""
        if event.workspace_path == self._path:
            await self.send_limit(str(event.payload["profile_id"]))

    async def send_limit(self, profile_id: str) -> str:
        """Tell the owner once that a profile is close to its daily limit; answers what became of it."""
        warning = await asyncio.to_thread(warning_for, self._path, profile_id)
        if warning is None:  # the limit was raised, or the warning switched off, since the call that found it
            return "no longer close"
        part = f"limit:{profile_id}"
        with stories.started(stories.PART_STATE, "parts.notice", title=warning.title, area="PARTS", own=True, part=part,
                             turn=LIMIT_CLOSE):
            owner = await asyncio.to_thread(_owner, self._path)
            if owner is None:
                log.warning(f"⚠️ Parts: {warning.title} — nobody told, the family list has no owner yet", part=part)
                return "no owner"
            person_id, user_id = owner
            event = PART_STATE.event(
                for_person=person_id, sending_id=f"limit:{warning.key}", loses_value_at=warning.day_ends,
                carries={USER: user_id, TEXT: f"{warning.title}: {warning.spending}. {warning.then}",
                         ABOUT: warning.label, WHY: "An AI limit is close", PART: part, TURN: LIMIT_CLOSE},
            )
            outcome = await self._hub.receive(event)
            log.info(f"Parts: the notice for the owner — {warning.title}: {outcome.what}", part=part, outcome=outcome.what,
                     spent_today=round(warning.spent, 4), limit=warning.limit, goes_on_with=warning.goes_on_with)
            return outcome.what

    async def job_gave_up(self, registration: Registration, job: Job, error: str) -> None:
        """The runner's call when a job of a part that asked for it has no tries left: one notice for the owner, in
        the same way as a part's state (Ground B phase 10)."""
        name = job.what or job.purpose
        title = f"{registration.label}: \"{name}\" keeps failing"
        if registration.ending == NEVER:
            then = "Hiro keeps trying it every hour."
        elif registration.ending == SKIP:
            then = "Hiro skipped it."
        else:
            then = "It waits on the Background work page, where you can run it again or clear it."
        text = (f"{registration.label}: \"{name}\" failed {registration.allowed} times in a row. The last error: "
                f"{error} {then}")
        with stories.started(stories.PART_STATE, "parts.notice", title=title, area="PARTS", own=True,
                             part=registration.part, turn=GAVE_UP):
            owner = await asyncio.to_thread(_owner, self._path)
            if owner is None:
                log.warning(f"⚠️ Parts: {title} — nobody told, the family list has no owner yet", part=registration.part)
                return
            person_id, user_id = owner
            event = PART_STATE.event(
                for_person=person_id, sending_id=f"job:{registration.part}:{job.purpose}:{utc_iso(utc_now())}",
                carries={USER: user_id, TEXT: text, ABOUT: registration.label, WHY: "A job that keeps failing",
                         PART: f"job:{registration.part}:{job.purpose}", TURN: GAVE_UP},
            )
            outcome = await self._hub.receive(event)
            log.info(f"Parts: the notice for the owner — {title}: {outcome.what}", part=registration.part, outcome=outcome.what)
