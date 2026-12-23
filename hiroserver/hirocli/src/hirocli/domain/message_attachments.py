"""Message attachment persistence for history-reloadable media."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now

from .blob_store import DEFAULT_CHUNK_SIZE, chunk_count_for_size
from .data_store import data_db_path, data_dir, ensure_data_db, json_keys_set


def attachment_ref(message_external_id: str, slot_index: int) -> str:
    """Return the deterministic logical ref for one message attachment slot."""
    return f"message_attachment:{message_external_id}:{slot_index}"


def attachment_item(message_external_id: str, attachment: Mapping[str, Any]) -> dict[str, Any]:
    """An attachment's row as the piece of its message's content it is, for every reader of the chat. One with no file
    (a link's card with no picture) names none."""
    metadata: dict[str, Any] = {}
    if isinstance(attachment.get("metadata"), dict):
        metadata.update(attachment["metadata"])
    if attachment["blob_id"]:
        size = int(attachment["size"])
        metadata.update(blob_id=attachment["blob_id"], size=size, media_type=attachment["media_type"],
                        chunk_size=DEFAULT_CHUNK_SIZE, chunk_count=chunk_count_for_size(size, DEFAULT_CHUNK_SIZE))
    if attachment.get("duration_ms") is not None:
        metadata["duration_ms"] = attachment["duration_ms"]
    return {"content_type": attachment["content_type"],
            "body": attachment_ref(message_external_id, int(attachment["slot_index"])), "metadata": metadata}


def media_file_path(workspace_path: Path, media_path: str) -> Path:
    """Resolve a data-relative attachment media path to an absolute path."""
    return data_dir(workspace_path) / media_path


def insert_attachment(
    workspace_path: Path,
    *,
    message_pk: int,
    slot_index: int,
    content_type: str,
    blob_id: str,
    media_type: str,
    size: int,
    media_path: str,
    filename: str | None = None,
    duration_ms: int | None = None,
    metadata: dict[str, Any] | None = None,
    created_at: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Insert a tracked attachment row and return its integer PK. With ``conn``, inside the caller's save (committed
    with it)."""
    ts = created_at or utc_iso(utc_now())
    meta_json = json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":"))
    if conn is not None:
        return _insert(conn, (message_pk, slot_index, content_type, blob_id, media_type, size, media_path, filename,
                              duration_ms, meta_json, ts))
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as own:
        row_id = _insert(own, (message_pk, slot_index, content_type, blob_id, media_type, size, media_path, filename,
                               duration_ms, meta_json, ts))
        own.commit()
        return row_id


def _insert(conn: sqlite3.Connection, values: tuple[Any, ...]) -> int:
    cursor = conn.execute(
            """
            INSERT INTO message_attachments
                (message_pk, slot_index, content_type, blob_id, media_type, size,
                 media_path, filename, duration_ms, metadata, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
    return cursor.lastrowid  # type: ignore[return-value]


def update_attachment_metadata(
    workspace_path: Path,
    *,
    message_pk: int,
    slot_index: int,
    metadata_patch: dict[str, Any],
) -> None:
    """Merge ``metadata_patch`` into the attachment row at ``(message_pk, slot)``.

    Used by the STT subscriber to backfill ``metadata.transcript`` after
    speech-to-text completes for an audio attachment that was already
    persisted by the ingest subscriber. Missing rows are a no-op (the
    attachment may not have been written yet for non-binary slots).
    """
    if not metadata_patch:
        return
    ensure_data_db(workspace_path)
    # One statement (Ground B, phase 6): read, changed and written back, a field another writer set could be lost
    expression, values = json_keys_set("metadata", metadata_patch)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.execute(
            f"UPDATE message_attachments SET metadata = {expression} WHERE message_pk = ? AND slot_index = ?",  # noqa: S608
            (*values, message_pk, slot_index),
        )
        conn.commit()


def list_attachments_for_message(
    workspace_path: Path,
    message_pk: int,
) -> list[dict[str, Any]]:
    """Return attachments for one message, ordered by slot."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT * FROM message_attachments
            WHERE message_pk = ?
            ORDER BY slot_index ASC
            """,
            (message_pk,),
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_attachment(
    workspace_path: Path,
    *,
    message_pk: int,
    slot_index: int,
) -> dict[str, Any] | None:
    """Return one attachment by owning message PK and slot."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM message_attachments
            WHERE message_pk = ? AND slot_index = ?
            """,
            (message_pk, slot_index),
        ).fetchone()
    return _row_to_dict(row) if row is not None else None


def get_attachment_by_message_external_id(
    workspace_path: Path,
    *,
    message_external_id: str,
    slot_index: int,
    user_id: int | None = None,
) -> dict[str, Any] | None:
    """Return one attachment by public message id and slot; with ``user_id``, only from that chat user's
    conversations (a device asks for its person's, Permissions phase 3)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT a.*
            FROM message_attachments a
            JOIN messages m ON m.id = a.message_pk
            JOIN channels c ON c.id = m.channel_id
            WHERE m.external_id = ? AND a.slot_index = ? AND (? IS NULL OR c.user_id = ?)
            """,
            (message_external_id, slot_index, user_id, user_id),
        ).fetchone()
    return _row_to_dict(row) if row is not None else None


def find_by_blob_id(workspace_path: Path, blob_id: str, user_id: int | None = None) -> dict[str, Any] | None:
    """Return the tracked attachment for a blob id.

    Each attachment row owns its own bytes (no cross-row blob sharing — see
    `docs/channel-messages-clear-design.md`), so this lookup returns at most
    one row. ``LIMIT 1`` + ``ORDER BY id`` is retained as a defensive guard:
    if a future bug somehow inserts two rows with the same digest, callers
    still see the older one deterministically.

    Joins ``messages`` so callers (logging in particular) can refer to the
    public ``message_external_id`` without a second round-trip. With ``user_id``, only from that chat user's
    conversations (Permissions phase 3): the same bytes in two people's conversations are two rows.
    """
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT a.*, m.external_id AS message_external_id
            FROM message_attachments a
            JOIN messages m ON m.id = a.message_pk
            JOIN channels c ON c.id = m.channel_id
            WHERE a.blob_id = ? AND (? IS NULL OR c.user_id = ?)
            ORDER BY a.id ASC
            LIMIT 1
            """,
            (blob_id, user_id, user_id),
        ).fetchone()
    return _row_to_dict(row) if row is not None else None


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    if d.get("metadata"):
        try:
            d["metadata"] = json.loads(d["metadata"])
        except (json.JSONDecodeError, TypeError):
            pass
    return d
