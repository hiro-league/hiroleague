"""Telling the owner that a part of the core went down, and that it is back (Ground B, phase 6).

Part health (``part_health.py``) calls :meth:`PartNotices.tell` once when a part goes down (past its restarts allowed)
and once when it is back. Each is one event of the event hub, the kind :data:`~.event_hub.PART_STATE`, for the owner:
it passes the gate as the house's own notice, and Delivery sends it in plain words to the owner's chat and, when the
owner has a WhatsApp number, to WhatsApp (whose copy waits for quiet hours to end; Michel, Dec 7, 2026). It is never
marked as started by Hiro, so it never uses up the owner's limits. When WhatsApp is the part that is down, the chat
has the notice. It never waits as a row: a notice that couldn't be sent is in the logs and on the Events page.

Each notice is the story ``core.part_state``, titled with the part and its state ("The devices channel is down,
trying every 60 s").
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.timestamps import utc_iso, utc_now

from . import stories
from .delivery import ABOUT, PART, TEXT, TURN, USER, WHY
from .event_hub import PART_STATE
from .part_health import CAME_BACK, WENT_DOWN
from .scheduler import NEVER, SKIP

if TYPE_CHECKING:
    from ..domain.wake_ups import Job
    from .event_hub import EventHub
    from .scheduler import Registration

log = Logger.get("PARTS")

# A notice's turn when a job of a part has no tries left
GAVE_UP = "gave up"

# How the owner reads each part's name, and what waits while it is down
# The core itself, as a notice names it when it was ended for a stuck main loop (Ground B, phase 12)
CORE = "core"
_NAMES = {"devices": "The devices channel", "whatsapp": "WhatsApp", "gateway": "The phones' gateway", CORE: "Hiro's core",
          # The core's own parts started again when they end with an error (server_process)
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
        tasks.keep(self.send(part, turn, wait_s), name=f"part-notice-{part}-{turn}")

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
            log.info(f"Parts: the owner told — {title}: {outcome.what}", part=part, turn=turn, outcome=outcome.what)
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
            log.info(f"Parts: the owner told — {title}: {outcome.what}", part=CORE, in_a_row=in_a_row,
                     outcome=outcome.what)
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
            log.info(f"Parts: the owner told — {title}: {outcome.what}", part=registration.part, outcome=outcome.what)
