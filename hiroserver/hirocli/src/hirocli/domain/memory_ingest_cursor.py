"""Per-conversation memory-ingestion watermark (``memory_ingest_cursors`` in data.db).

Windowed batch ingestion (docs/memory-eval-vs-chat-parity.md → "Ingestion — implementation
design"): chat accumulates N exchanges and ingests them as ONE two-speaker memory episode. This
cursor marks the last message (by ``external_id``) that has been folded into long-term memory for
a conversation channel, so the batching controller can read only the *pending* turns
(``message_store.list_messages(after_id=...)``) and advance the watermark past exactly what it
ingested — never re-ingesting a turn.

The store holds only a position, NOT the window size N — so changing ``memory.extraction.*`` prefs
mid-conversation is safe (the controller re-reads N each turn; the cursor is N-independent).

A window's failed tries are counted by its conversation's save job (``services/memory/memory_saves.py``, Ground B
phase 10): the cursor's ``failing_window`` and ``failed_tries`` columns stay, no longer written.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db

log = Logger.get("DATA_STORE.MEMORY_CURSOR")


def get_cursor(workspace_path: Path, channel_id: int) -> dict[str, Any] | None:
    """Return ``{"last_ingested_id", "last_ingested_at"}`` for a channel, or ``None`` when no
    turn has been ingested yet (a fresh conversation, or one that predates windowed ingestion)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT last_ingested_id, last_ingested_at FROM memory_ingest_cursors "
            "WHERE channel_id = ?",
            (int(channel_id),),
        ).fetchone()
    return dict(row) if row is not None else None


def advance_cursor(
    workspace_path: Path,
    channel_id: int,
    *,
    last_ingested_id: str,
    last_ingested_at: str,
) -> None:
    """Move the watermark to ``last_ingested_id`` (the ``external_id`` of the newest message just
    folded into memory) and record its ``created_at`` (``last_ingested_at``, used by the idle
    save job). Upsert — one row per channel. Advancing only ever happens AFTER a successful ingest, so
    a crash mid-ingest leaves the cursor where it was and the window is retried, never skipped."""
    ensure_data_db(workspace_path)
    now = utc_iso(utc_now())
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.execute(
            """
            INSERT INTO memory_ingest_cursors (channel_id, last_ingested_id, last_ingested_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                last_ingested_id = excluded.last_ingested_id,
                last_ingested_at = excluded.last_ingested_at,
                updated_at       = excluded.updated_at
            """,
            (int(channel_id), str(last_ingested_id), str(last_ingested_at), now),
        )
        conn.commit()
    log.info(
        "✅ memory cursor — advanced · channel=%s · last=%s",
        channel_id,
        last_ingested_id,
    )


# The job table's part for a conversation's memory save, and its key (``services/memory/memory_saves.py``)
SAVE_PART = "memory"
SAVE_WHAT = "Save a conversation to memory"


def save_purpose(channel_id: int) -> str:
    return f"conversation-{int(channel_id)}"


def channel_of_save(purpose: str) -> int | None:
    """The conversation a save job is for, or None for a key that isn't one."""
    head, _, tail = purpose.partition("-")
    return int(tail) if head == "conversation" and tail.isdigit() else None


def saves_for_pending(conn: sqlite3.Connection, now: str) -> int:
    """At start, once (Ground B phase 10: memory saves move onto the job table): a save job, due now, for every
    conversation with turns not yet saved, which the hourly sweep used to find. Only while the job table has never
    held a memory save (no job, no run): from then on each turn sets its conversation's job. Answers the jobs added."""
    return conn.execute(
        """
        INSERT OR IGNORE INTO wake_ups (part, purpose, at, every_s, version, created_at, updated_at, what, data)
        SELECT ?, 'conversation-' || c.channel_id, ?, 0, 1, ?, ?, ?, json_object('channel', c.channel_id)
        FROM memory_ingest_cursors c JOIN messages m ON m.channel_id = c.channel_id
        WHERE NOT EXISTS (SELECT 1 FROM wake_ups WHERE part = ?)
          AND NOT EXISTS (SELECT 1 FROM wake_up_runs WHERE part = ?)
        GROUP BY c.channel_id
        HAVING MAX(m.created_at) > c.last_ingested_at
        """,
        (SAVE_PART, now, now, now, SAVE_WHAT, SAVE_PART, SAVE_PART),
    ).rowcount


def last_message_at(workspace_path: Path, channel_id: int) -> str:
    """The time of the conversation's newest message ("" when it has none): its save's job waits until the
    conversation has been quiet long enough."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT MAX(created_at) FROM messages WHERE channel_id = ?", (int(channel_id),)).fetchone()
    return str(row[0] or "") if row else ""


# -- memory extraction's bookmark (Hiro Row 1 - Mind B) -----------------------------------------------------------------

# The job table's part for memory extraction (``services/memory/extraction_jobs.py``): a conversation's job has the
# save's key (:func:`save_purpose`), and the daily sweep its own
EXTRACTION_PART = "memory_extraction"
EXTRACTION_WHAT = "Read a conversation for what Hiro knows"
SWEEP_PURPOSE = "sweep"
SWEEP_WHAT = "Remove short-term items that are over"


def get_read_to(workspace_path: Path, channel_id: int) -> dict[str, Any] | None:
    """Where memory extraction has read a conversation to, ``{"last_read_id", "last_read_at"}``, or ``None`` when it
    has never read it. Beside the long-term write's cursor, and apart from it: each moves at its own pace."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT last_read_id, last_read_at FROM memory_extraction_cursors WHERE channel_id = ?",
                           (int(channel_id),)).fetchone()
    return dict(row) if row is not None else None


def read_to_in(conn: sqlite3.Connection, channel_id: int, *, last_read_id: str, last_read_at: str) -> None:
    """Move memory extraction's bookmark, inside the caller's transaction: with the edits it made, so a stop never
    leaves edits written and their exchanges unread."""
    conn.execute(
        """
        INSERT INTO memory_extraction_cursors (channel_id, last_read_id, last_read_at, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            last_read_id = excluded.last_read_id,
            last_read_at = excluded.last_read_at,
            updated_at   = excluded.updated_at
        """,
        (int(channel_id), str(last_read_id), str(last_read_at), utc_iso(utc_now())),
    )


def set_read_to(workspace_path: Path, channel_id: int, *, last_read_id: str, last_read_at: str) -> None:
    """Move memory extraction's bookmark by itself (a conversation's first, or past exchanges it gave up on)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        read_to_in(conn, channel_id, last_read_id=last_read_id, last_read_at=last_read_at)
        conn.commit()


__all__ = [
    "EXTRACTION_PART", "EXTRACTION_WHAT", "SAVE_PART", "SAVE_WHAT", "SWEEP_PURPOSE", "SWEEP_WHAT", "advance_cursor",
    "channel_of_save", "get_cursor", "get_read_to", "last_message_at", "read_to_in", "save_purpose",
    "saves_for_pending", "set_read_to",
]
