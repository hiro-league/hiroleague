"""What the person and Hiro said since reminders reached the person: what a next look reads beside the reminders
(``agent.look``), so it knows an answer they gave, and what Hiro has asked already.

It starts at the oldest of the reminders read: each one's last message to the person (due, an early alert or a check-in
alike), and of those the earliest. From there it is every message of the person's conversation, theirs and Hiro's,
given whole; what the house says (a notice, a reply that never ran) isn't Hiro's and stays out (``domain/said.py``). A
message of theirs that Hiro never answered is in: they said it.

Synchronous over short connections: call it off the loop.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc

from ...domain.data_store import data_db_path
from ...domain.message_store import _sync_list
from ...domain.reminders import Reminder, ReminderRecord, is_sending_of
from ...domain.said import in_history
from ..memory.extraction import Said

HIRO = "Hiro"


@dataclass(frozen=True)
class SaidSince:
    """``since``: when the oldest of the reminders last reached the person (the house's time), None when none has;
    ``lines``: what was said after it, oldest first."""

    since: datetime | None = None
    lines: list[Said] = field(default_factory=list)


def _last_sent(records: Sequence[ReminderRecord]) -> ReminderRecord | None:
    return next((r for r in reversed(records) if r.what == "sent"), None)


def _message_of(workspace_path: Path, channel_id: int, record: ReminderRecord) -> tuple[str, str]:
    """When a sending's own message was kept in the conversation, and its id. The record is written once the send
    answered: a quick reply can be kept before it. With no such message any more, the record's own time."""
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute("SELECT created_at, external_id FROM messages WHERE channel_id = ? AND external_id LIKE ?",
                            (channel_id, f"%:{record.moment}")).fetchall()
    return next(((str(at), str(sent)) for at, sent in rows if is_sending_of(str(sent), record.reminder_id,
                                                                          record.moment)), (record.created_at, ""))


def said_since(workspace_path: Path, user_id: int, reminders: Sequence[tuple[Reminder, Sequence[ReminderRecord]]], *,
               person: str) -> SaidSince:
    """What ``person`` and Hiro said since the oldest of ``reminders`` last reached them (blocking)."""
    from ...domain.conversation_channel import person_conversation
    from ...runtime.agent_graph.chat_history import person_words

    sent = [record for _, records in reminders if (record := _last_sent(records)) is not None]
    if not sent:
        return SaidSince()
    channel_id = int(person_conversation(workspace_path, user_id).id)
    at, message_id = min(_message_of(workspace_path, channel_id, record) for record in sent)
    lines = []
    for row in _sync_list(workspace_path, channel_id, after=at, after_id=message_id or None, limit=None):
        theirs = row.get("sender_type") == "user"
        marks = row.get("metadata")
        if not theirs and not in_history(marks if isinstance(marks, dict) else None):
            continue
        words = person_words(row) if theirs else str(row.get("body") or "")
        lines.append(Said(person if theirs else HIRO, parse_iso8601_utc(str(row["created_at"])).astimezone(),
                          " ".join(words.split())))
    return SaidSince(since=parse_iso8601_utc(at).astimezone(), lines=lines)
