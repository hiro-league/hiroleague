"""The outbox (Ground B, phase 10): what waits to reach a person is sent again, one job per channel.

A message the one way to speak saved has a place for each way it goes out (``domain/reply_delivery.py``). A place
that couldn't go now waits, with its next try (a wait that grows: a minute, doubling to an hour) and its trying time
(the owner's "How long a message keeps trying", or a reply's answer window). The outbox is a part of the job table
(part ``outbox``, one job per channel, keyed by the channel's name): its job is due at the channel's earliest next try,
and its run hands the channel's due places to the channel's send line, oldest first (``OutboundPipeline.
resend_waiting``); a place past its trying time is expired there. The outbox never sends itself.

- **A channel signs in** (or a device of the person connects, for the device app): every waiting place of the channel
  is due now, and so is its job.
- **At start, before any send line opens,** a place left handed over by a stop is settled: on WhatsApp it is unsure
  (WhatsApp can't say whether it went: never sent again), on the device app it waits again (the app keeps a message
  by its id, so a second copy is harmless). Then each channel with waiting places gets its job.

The rounds are the story ``core.outbox_round``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.timestamps import utc_now

from ..domain import reply_delivery, wake_ups
from ..domain.jobs_view import JobDetails
from .scheduler import JobRun, Later

if TYPE_CHECKING:
    from .outbound_pipeline import OutboundPipeline

log = Logger.get("OUTBOX")

PART = "outbox"


def _what(channel: str) -> str:
    return f"Send again what waits for {channel}"


def wake(workspace_path: Path, channel: str, at: datetime) -> None:
    """The channel's outbox looks again at ``at``, or sooner when it is due sooner already (blocking). A job that is
    running is set again too: its round then runs once more, and finds what this one waits for."""
    job = wake_ups.get(workspace_path, PART, channel)
    if job is not None and job.at <= at and job.running_since is None:
        return
    when = min(at, job.at) if job is not None else at
    wake_ups.set_job(workspace_path, PART, channel, when, what=_what(channel))


def describe(workspace_path: Path) -> Callable[[wake_ups.Job], JobDetails]:
    """How the Background work page shows a channel's outbox job: its channel and how many of its messages wait."""
    return partial(_details, workspace_path)


def _details(workspace_path: Path, job: wake_ups.Job) -> JobDetails:
    waiting = reply_delivery.waiting_on(workspace_path, job.purpose, limit=10_000)
    return JobDetails([("Channel", job.purpose), ("Messages waiting", str(len(waiting)))], "/chats")


def settle_handed_over(workspace_path: Path) -> dict[str, int]:
    """At start, before any send line opens: every place a stop left handed over is settled (unsure, or waiting
    again where the receiver keeps a message by its id), and each channel with waiting places gets its job. Answers
    how many became each state (blocking)."""
    settled: dict[str, int] = {}
    for row in reply_delivery.handed_over(workspace_path):
        state = reply_delivery.WAITING if row.channel in reply_delivery.KEPT_BY_ID else reply_delivery.UNSURE
        if reply_delivery.move(workspace_path, row.id, row.channel, state, from_state=reply_delivery.HANDED_OVER):
            settled[state] = settled.get(state, 0) + 1
    now = utc_now()
    for channel in reply_delivery.channels_waiting(workspace_path):
        at = reply_delivery.next_due(workspace_path, channel)
        if at is not None:
            wake(workspace_path, channel, max(at, now))
    return settled


async def settle_at_start(workspace_path: Path) -> None:
    """:func:`settle_handed_over` as a round of its own, told when it settled anything."""
    from . import stories

    try:
        settled = await asyncio.to_thread(settle_handed_over, workspace_path)
    except Exception:  # the core starts all the same: a place left handed over is then never sent again
        log.error("❌ Outbox: the messages a stop left handed over couldn't be settled", exc_info=True)
        return
    if not settled:
        return
    count = sum(settled.values())
    unsure, again = settled.get(reply_delivery.UNSURE, 0), settled.get(reply_delivery.WAITING, 0)
    title = f"{count} messages settled at start: {unsure} unsure, {again} waiting again"
    with stories.started(stories.OUTBOX_ROUND, "server.settle", area="OUTBOX", own=True, title=title):
        log.info(f"Outbox: {title}", unsure=unsure, waiting=again)


class Outbox:
    """The outbox of one running core: its jobs' handler, and what a channel signing in does."""

    def __init__(self, workspace_path: Path, lines: OutboundPipeline) -> None:
        self._path = workspace_path
        self._lines = lines

    def signed_in(self, channel: str) -> None:
        """A channel is ready to send (signed in, or its outside service back; a device connected, for the device
        app): its waiting places are due now. Called on the loop."""
        tasks.keep(asyncio.to_thread(self._due_now, channel), name=f"outbox-{channel}")

    def _due_now(self, channel: str) -> None:
        now = utc_now()
        if reply_delivery.due_now(self._path, channel, now):
            wake(self._path, channel, now)

    async def run_job(self, run: JobRun) -> Later | None:
        """One round for a channel: its due places go, oldest first; the job comes back at the next one's try."""
        channel = run.purpose
        waiting = await self._lines.resend_waiting(channel)
        at = await asyncio.to_thread(reply_delivery.next_due, self._path, channel)
        if at is None:
            return None
        log.debug(f"Outbox: {waiting} message(s) still wait for {channel}", channel=channel, next_try=at.isoformat())
        return Later(max(at, utc_now()))
