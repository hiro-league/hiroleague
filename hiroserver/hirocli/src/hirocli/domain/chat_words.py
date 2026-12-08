"""A chat turn's words, read from the chat when the logs keep only ids (Hiro Row 1 - Ground B, phase 4).

When the owner doesn't keep conversation text in the logs (`logs.keep_conversation_text`), the run ledger and the
stories name a message by its id and keep only the words' size. The pages that show them (Graph Runs, Stories) read
the words here when they are opened: one batch per page, by the messages' indexed ids, from data.db opened read-only.
A message deleted since has no words to show, so the page keeps the size.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from hiro_commons.log import Logger

from .data_store import data_db_path

log = Logger.get("CHAT.WORDS")

# A reply is kept just after its message, in the same channel: it is looked for among the next ids only (other
# channels' messages in between included), so the search stays a short range of the primary key
REPLY_WINDOW = 200
# Ids per query, under SQLite's oldest limit of 999 parameters (a reply's range takes 3 more per message)
_BATCH = 200
# What a row holds in place of words that weren't kept (hiro_commons.logging_foundation.words.size_of)
_SIZE = re.compile(r"^\[\d+ (chars|items|fields)\]$")


@dataclass
class TurnWords:
    said: str  # the message's words
    reply: str = ""  # Hiro's reply's words, when it has one


def is_size(value: object) -> bool:
    """Whether a logged value is the size the logs keep in place of words (`"[42 chars]"`)."""
    return isinstance(value, str) and _SIZE.match(value) is not None


def turn_words(workspace_path: Path, message_ids: Iterable[str], *, replies: bool = True) -> dict[str, TurnWords]:
    """Each message's words (and its reply's, with `replies`), by the message's id (its routing id, `external_id`).
    A message not in the chat (deleted, or never kept) is left out. Blocking: call it off the event loop."""
    ids = list(dict.fromkeys(str(i) for i in message_ids if i))
    path = data_db_path(Path(workspace_path))
    if not ids or not path.exists():
        return {}
    found: dict[str, TurnWords] = {}
    try:
        # Read-only: a page reading the chat never writes it, and never waits on the server's writes
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
            for start in range(0, len(ids), _BATCH):
                _read_batch(conn, ids[start:start + _BATCH], found, replies=replies)
    except sqlite3.Error as exc:
        log.warning("Chat words: the chat couldn't be read, so the page shows the words' sizes", error=str(exc))
        return {}
    return found


def _read_batch(conn: sqlite3.Connection, ids: list[str], found: dict[str, TurnWords], *, replies: bool) -> None:
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT external_id, id, channel_id, body FROM messages WHERE external_id IN ({marks})",  # noqa: S608
        ids).fetchall()
    for external_id, _pk, _channel, body in rows:
        found[str(external_id)] = TurnWords(said=str(body or ""))
    if not replies or not rows:
        return
    ranges = " OR ".join("(channel_id = ? AND id > ? AND id <= ?)" for _ in rows)
    params: list[object] = []
    for _external_id, pk, channel, _body in rows:
        params += [channel, pk, pk + REPLY_WINDOW]
    asked = [str(r[0]) for r in rows]
    params += asked
    replied = conn.execute(
        f"SELECT json_extract(metadata, '$.in_reply_to'), body FROM messages WHERE ({ranges}) "  # noqa: S608
        f"AND sender_type = 'agent' AND json_extract(metadata, '$.in_reply_to') IN ({','.join('?' * len(asked))}) "
        "ORDER BY id", params).fetchall()
    for inbound, body in replied:
        turn = found.get(str(inbound))
        if turn is not None and not turn.reply:  # the first reply: a turn that was answered twice shows its first
            turn.reply = str(body or "")
