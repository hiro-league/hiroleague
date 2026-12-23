"""Messages Hiro did not answer in time, and the one notice that tells the person (Michel, Dec 3, 2026).

A message is answered only while it is young: sent within ``chat.answer_window_min``. An older one, such as a WhatsApp
message held while the core was off, or one that waited past the window for Hiro to start, is kept in the history,
marked failed, and not run (no paid call). So is a message a stop cut off before its answer went out, found by the
sweep at the next start. Each conversation then gets one notice listing what was missed; the person sends again what
they still need. A conversation's misses that arrive together (WhatsApp hands its held messages over in a burst) make
one notice: each miss sets the conversation's notice job (Ground B phase 10) a few seconds later, so a burst ends in one
notice, and a stop before it goes leaves the job for the next start. When the channel had a long outage, the notice says
from when until when Hiro was off it (``channel_links.py``).

The notice is saved waiting on its channel (Ground B, phase 6: the start's sweep sent it when Hiro was ready, while
WhatsApp, starting beside it, often wasn't, and it was lost): its channel's send line hands it over when the channel
is connected, or takes it when the channel signs in, inside the answer window counted from when it was saved.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from hiro_channel_sdk.constants import CONTENT_TYPE_TEXT
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now

from ..domain import wake_ups
from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY
from ..domain.data_store import data_db_path, ensure_data_db
from ..domain.jobs_view import JobDetails
from ..domain.message_store import (
    COMPLETED,
    FAILED,
    PROCESSING,
    ROUTING_KEY,
    list_unfinished_inbound,
    patch_message_metadata,
)
from .comm_log import comm_peer_label

if TYPE_CHECKING:
    from .scheduler import JobRun
    from .server_context import ServerContext

log = Logger.get("AGENT.MISSED")

EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]

# A conversation's misses that arrive within this of each other make one notice
NOTICE_QUIET_S = 3.0
# The job table's part for a conversation's notice; its key is the conversation
PART = "missed"
# How far back the start's sweep looks: a turn a stop cut off long ago (before this sweep existed) is history, not
# something to tell the person about now
SWEEP_LOOKBACK = timedelta(days=1)

MISSED = "missed"  # sent too long ago, or Hiro was not ready within the window
INTERRUPTED = "interrupted"  # a stop cut its turn off before the answer went out
_ERROR_WORDS = {
    MISSED: "Sent while Hiro was away; not answered.",
    INTERRUPTED: "Hiro stopped before answering it.",
}


def age_s(msg: UnifiedMessage, now: datetime | None = None) -> float:
    """Seconds since the message was sent (its routing time: WhatsApp's own send time, a device's arrival)."""
    return ((now or utc_now()) - msg.routing.timestamp).total_seconds()


def within_window(msg: UnifiedMessage, window_min: int, now: datetime | None = None) -> bool:
    """Whether the message is still young enough to be answered."""
    return age_s(msg, now) < window_min * 60


def notice_words(sent: list[datetime], now: datetime | None = None, *, away: str = "") -> str:
    """The one notice for a conversation's missed messages, with when they were sent (12-hour, with the day).
    ``away``: the sentence saying from when until when Hiro was off the channel, when that is known."""
    first, last = min(sent), max(sent)
    before, while_away = (f"{away} ", "") if away else ("", ", while I was away")
    if len(sent) == 1:
        return (
            f"{before}I missed your message from {human_datetime(first, now)}{while_away}. "
            "Send it again if you still need it."
        )
    return (
        f"{before}I missed {len(sent)} messages you sent between {human_datetime(first, now)} and "
        f"{human_datetime(last, now)}{while_away}. Send again what you still need."
    )


def _routing_data(msg: UnifiedMessage) -> dict[str, Any]:
    """The message a notice answers, as its job keeps it: where a reply to it goes."""
    r = msg.routing
    return {"id": r.id, "channel": r.channel, "sender_id": r.sender_id, "timestamp": utc_iso(r.timestamp),
            "metadata": dict(r.metadata or {})}


def _answers(data: dict[str, Any]) -> UnifiedMessage:
    last = data.get("last") or {}
    return UnifiedMessage(
        routing=MessageRouting(id=str(last.get("id") or ""), channel=str(last.get("channel") or ""),
                               direction="inbound", sender_id=str(last.get("sender_id") or ""),
                               timestamp=parse_iso8601_utc(str(last.get("timestamp") or utc_iso(utc_now()))),
                               metadata=dict(last.get("metadata") or {})),
        content=[ContentItem(content_type=CONTENT_TYPE_TEXT, body="")],
    )


def gather(workspace_path: Path, key: str, msg: UnifiedMessage, now: datetime) -> None:
    """Add one miss to its conversation's notice job, due :data:`NOTICE_QUIET_S` from now (blocking). A notice already
    going out (its job running) told the misses before: this one starts the next notice."""
    sent_at = utc_iso(msg.routing.timestamp)
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT data, running_since FROM wake_ups WHERE part = ? AND purpose = ?",
                           (PART, key)).fetchone()
        data = json.loads(row["data"] or "{}") if row is not None and not row["running_since"] else {}
        if not data:
            # The notice's own id, kept across its tries: a try after a failure never says it twice
            data = {"notice_id": f"reply-{uuid.uuid4()}", "sent": [], "last": None}
        data["sent"] = [*data["sent"], sent_at]
        if data["last"] is None or sent_at >= str(data["last"].get("timestamp") or ""):
            data["last"] = _routing_data(msg)
        wake_ups.set_in(conn, PART, key, now + timedelta(seconds=NOTICE_QUIET_S),
                        what="Tell a person the messages Hiro missed", data=data)
        conn.commit()
    wake_ups.tell(workspace_path)


def describe(job: wake_ups.Job) -> JobDetails:
    """How the Background work page shows a notice's job: how many messages it tells of."""
    return JobDetails([("Messages missed", str(len(job.data.get("sent") or [])))], "/chats")


class MissedMessages:
    """Marks messages missed and sends each conversation one notice. Owned by the AgentManager."""

    def __init__(self, ctx: "ServerContext", emit_outbound: EmitOutbound) -> None:
        self._ctx = ctx
        self._emit = emit_outbound

    async def miss(self, msg: UnifiedMessage, inbound_pk: int | None, *, reason: str = MISSED,
                   agent: dict[str, Any] | None = None) -> None:
        """Mark the message's row failed (it is not run) and add it to its conversation's notice."""
        if inbound_pk is not None:
            # The row keeps what its turn had (a cut-off turn's tools, usage); its state says why it ended
            failed = {**(agent or {}), "status": FAILED, "current_step": None,
                      "error": {"code": reason, "message": _ERROR_WORDS[reason]}}
            await patch_message_metadata(self._ctx.workspace_path, inbound_pk, {"agent": failed})
        log.fineinfo(
            f"Message not answered ({reason}) — {comm_peer_label(msg, self._ctx)}",
            msg_id=msg.routing.id,
            age_s=round(age_s(msg)),
        )
        key = str((msg.routing.metadata or {}).get(CHAT_CHANNEL_ID_METADATA_KEY) or msg.routing.sender_id)
        await asyncio.to_thread(gather, Path(self._ctx.workspace_path), key, msg, utc_now())

    async def run_job(self, run: JobRun) -> None:
        """The runner's call for a conversation's notice, once its misses have been quiet a moment: the notice goes
        through the one way to speak, by its own id, so a try after a failure never says it twice."""
        sent = [parse_iso8601_utc(s) for s in run.data.get("sent") or []]
        if not sent or not run.data.get("last"):
            return
        await self._send_notice(_answers(run.data), sent, str(run.data.get("notice_id") or f"reply-{uuid.uuid4()}"))

    def _away(self, channel: str, sent: datetime) -> str:
        from .part_notices import away_words

        links = getattr(self._ctx, "channel_links", None)
        when = links.away_when(channel, sent) if links is not None else None
        return away_words(channel, *when) if when is not None else ""

    async def _send_notice(self, last: UnifiedMessage, sent: list[datetime], notice_id: str) -> None:
        from .speak import MISSED_NOTICE, Saying, speak

        # Through the one way to speak: kept in the conversation, so a device that reloads its history reads it too,
        # waiting on its channel so its send line can send it again; not in Hiro's history (the missed messages never
        # reached Hiro either)
        spoken = await speak(self._ctx, Saying(kind=MISSED_NOTICE.name, words=notice_words(sent, away=self._away(last.routing.channel, max(sent))),
                                               sending_id=notice_id, answers=last, code=MISSED), self._emit)
        if spoken.already:
            return
        log.info(
            f"📭 Missed messages reported — {comm_peer_label(last, self._ctx)} · {len(sent)}",
            missed=len(sent),
            first_sent=utc_iso(min(sent)),
            last_sent=utc_iso(max(sent)),
        )

    async def sweep(self, started_at: datetime) -> None:
        """At start: the messages the last stop left unanswered are marked failed and reported, once. A turn whose
        answer had gone out (its memory step was cut off) is marked answered instead."""
        rows = await list_unfinished_inbound(
            self._ctx.workspace_path,
            since=utc_iso(started_at - SWEEP_LOOKBACK),
            before=utc_iso(started_at),
        )
        reported = answered = 0
        for row in rows:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            agent = metadata.get("agent") if isinstance(metadata.get("agent"), dict) else {}
            if agent.get("reply_id"):
                await patch_message_metadata(
                    self._ctx.workspace_path, int(row["id"]), {"agent": {**agent, "status": COMPLETED}},
                )
                answered += 1
                continue
            msg = _message_of(row)
            reason = INTERRUPTED if agent.get("status") == PROCESSING else MISSED
            if msg is None:
                # Kept before rows said where their answer goes: marked, with no one to tell
                await patch_message_metadata(self._ctx.workspace_path, int(row["id"]), {
                    "agent": {**agent, "status": FAILED, "current_step": None,
                              "error": {"code": reason, "message": _ERROR_WORDS[reason]}},
                })
                continue
            await self.miss(msg, int(row["id"]), reason=reason, agent=agent)
            reported += 1
        if rows:
            log.info(
                f"Messages the last stop left unanswered — {reported} reported, {answered} answered already",
                reported=reported, answered=answered, found=len(rows),
            )


def _message_of(row: dict[str, Any]) -> UnifiedMessage | None:
    """The inbound message a row was kept from, as far as a reply needs it: where it came from and its routing."""
    metadata = row.get("metadata")
    routing = metadata.get(ROUTING_KEY) if isinstance(metadata, dict) else None
    if not isinstance(routing, dict):
        return None
    sent = routing.get("sent_at") or row["created_at"]
    return UnifiedMessage(
        routing=MessageRouting(
            id=str(row["external_id"]),
            channel=str(routing.get("channel") or ""),
            direction="inbound",
            sender_id=str(routing.get("sender_id") or row["sender_id"]),
            timestamp=parse_iso8601_utc(str(sent)),
            metadata=dict(routing.get("metadata") or {}),
        ),
        content=[ContentItem(content_type=CONTENT_TYPE_TEXT, body=str(row.get("body") or ""))],
    )
