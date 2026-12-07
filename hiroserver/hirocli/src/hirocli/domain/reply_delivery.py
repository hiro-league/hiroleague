"""A reply's delivery state, kept on its message row in data.db (Ground B, phase 6).

A message the core sends a person through a channel (Hiro's replies, the "never ran" and error replies included, and
the missed-message notices; a reminder's WhatsApp copy) is saved first, as ``waiting``. Its channel's send line hands
it over (``handed_over``), and the plugin's answer makes it ``sent``; a plugin that couldn't send, or a connection that
closed, makes it ``waiting`` again; a refusal for good makes it ``refused``; no answer in time makes it ``unsure``,
never sent again. A waiting row older than the answer window, counted from when it was saved, is ``expired`` when its
line comes to it. Only the send line takes a row, so a reply is handed over once.

The state is a detail of the row (``metadata.delivery``), beside the channel it goes out on
(``metadata.delivery_channel``); a reminder's WhatsApp copy names its number too (``metadata.delivery_to``). Every
change is one SQL statement (``json_set``), and taking a row is a compare-and-set, so two writers never lose one
another's field. A row with no delivery state (every message from before) is never sent again.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .data_store import data_db_path, ensure_data_db

WAITING = "waiting"
HANDED_OVER = "handed_over"
SENT = "sent"
UNSURE = "unsure"
REFUSED = "refused"
EXPIRED = "expired"
STATES = (WAITING, HANDED_OVER, SENT, UNSURE, REFUSED, EXPIRED)

# How long a change of state waits for data.db's write lock (Ground B, phase 14). Python's 5 s was too short on a slow
# Windows 10 under load: the message saves, the turns' marks and these changes queue on the lock with no order, and a
# resend after a core kill failed on "database is locked", which left a waiting reply unsent. The changes run in a
# thread, never on the loop, so a longer wait holds up only their own send line.
WRITE_WAIT_S = 30.0
# The changes take turns here first, as the devices' writes do (domain/pairing.py): SQLite's busy wait keeps no queue
_writes = threading.Lock()

DELIVERY_KEY = "delivery"
CHANNEL_KEY = "delivery_channel"
TO_KEY = "delivery_to"


def waiting(channel: str, *, to: str = "") -> dict[str, Any]:
    """The details a reply is saved with: waiting, on ``channel`` (a WhatsApp copy to a number names it in ``to``)."""
    details: dict[str, Any] = {DELIVERY_KEY: WAITING, CHANNEL_KEY: channel}
    if to:
        details[TO_KEY] = to
    return details


@dataclass(frozen=True)
class DeliveryRow:
    """A row with a delivery state: what the send line needs to hand it over again."""

    id: int
    external_id: str
    state: str
    channel: str
    to: str
    body: str
    created_at: str
    in_reply_to: str
    channel_id: int


_COLUMNS = (
    "id, external_id, json_extract(metadata, '$.delivery'), json_extract(metadata, '$.delivery_channel'), "
    "coalesce(json_extract(metadata, '$.delivery_to'), ''), body, created_at, "
    "coalesce(json_extract(metadata, '$.in_reply_to'), ''), channel_id"
)


def _row(values: tuple[Any, ...]) -> DeliveryRow:
    return DeliveryRow(id=int(values[0]), external_id=str(values[1]), state=str(values[2] or ""),
                       channel=str(values[3] or ""), to=str(values[4] or ""), body=str(values[5] or ""),
                       created_at=str(values[6]), in_reply_to=str(values[7] or ""), channel_id=int(values[8] or 0))


def by_external_id(workspace_path: Path, external_id: str) -> DeliveryRow | None:
    """The row a frame carries by its id, when it has a delivery state (blocking)."""
    ensure_data_db(workspace_path)
    with sqlite3.connect(str(data_db_path(workspace_path))) as conn:
        values = conn.execute(
            f"SELECT {_COLUMNS} FROM messages WHERE external_id = ? AND sender_type = 'agent' "  # noqa: S608 — fixed columns
            "AND json_extract(metadata, '$.delivery') IS NOT NULL ORDER BY id DESC LIMIT 1",
            (external_id,),
        ).fetchone()
    return _row(values) if values else None


def waiting_on(workspace_path: Path, channel: str, *, limit: int = 200) -> list[DeliveryRow]:
    """A channel's waiting rows, oldest first (blocking)."""
    ensure_data_db(workspace_path)
    with sqlite3.connect(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(
            f"SELECT {_COLUMNS} FROM messages WHERE sender_type = 'agent' "  # noqa: S608 — fixed columns
            "AND json_extract(metadata, '$.delivery') = ? AND json_extract(metadata, '$.delivery_channel') = ? "
            "ORDER BY id LIMIT ?",
            (WAITING, channel, limit),
        ).fetchall()
    return [_row(values) for values in rows]


def move(workspace_path: Path, row_id: int, to_state: str, *, from_state: str | None = None) -> bool:
    """Set a row's state in one statement; with ``from_state``, only when it is in that state now (taking a row is a
    compare-and-set: two lines can't both take it). Answers whether the row moved (blocking)."""
    if to_state not in STATES:
        raise ValueError(f"A delivery state is one of {STATES}, not {to_state!r}")
    ensure_data_db(workspace_path)
    sql = "UPDATE messages SET metadata = json_set(metadata, '$.delivery', ?) WHERE id = ?"
    params: tuple[Any, ...] = (to_state, row_id)
    if from_state is not None:
        sql += " AND json_extract(metadata, '$.delivery') = ?"
        params = (*params, from_state)
    with _writing(workspace_path) as conn:
        moved = conn.execute(sql, params).rowcount
    return moved > 0


def add_place(workspace_path: Path, row_id: int, place: str) -> None:
    """Add a place the message reached to its ``sent_to`` list, in one statement (a reminder's WhatsApp copy sent
    again) (blocking)."""
    ensure_data_db(workspace_path)
    with _writing(workspace_path) as conn:
        conn.execute(
            "UPDATE messages SET metadata = json_set(metadata, '$.sent_to', "
            "json_insert(coalesce(json_extract(metadata, '$.sent_to'), json('[]')), '$[#]', ?)) WHERE id = ?",
            (place, row_id),
        )


@contextmanager
def _writing(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    """One change of state: its turn, then data.db with the longer wait; committed, and the connection closed."""
    with _writes, closing(sqlite3.connect(str(data_db_path(workspace_path)), timeout=WRITE_WAIT_S)) as conn, conn:
        yield conn
