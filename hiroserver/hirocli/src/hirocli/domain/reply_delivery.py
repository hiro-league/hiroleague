"""A message's delivery state: one state for each place it goes, kept on its row in data.db (Ground B, phases 6 and 10).

A message the core sends a person (Hiro's replies, the "never ran" replies and the missed-message notices, a reminder,
a check-in, a part's notice, an app's message, the voice try) is saved first, with a **place** for each way it goes
out: the channel the person wrote on (a reply), the device app's chat, WhatsApp. Each place starts ``waiting``. Only a
channel's send line (``runtime/outbound_pipeline.py``) takes a place (``handed_over``); the channel's answer makes it
``sent``; a channel that couldn't send now makes it ``waiting`` again, with its failures counted and its next try set
(the outbox, ``runtime/outbox.py``, tries it then); a refusal for good makes it ``refused``; no answer in time makes it
``unsure``, never sent again. A place of a kind that doesn't wait ends ``refused`` instead of waiting. A waiting place
past its trying time is ``expired``; one its speaker took back (a part's "down" notice once it is back) is
``withdrawn``.

A place is a detail of the row (``metadata.places.<channel>``): its state, its failures in a row, its next try, its
trying time (``until``), its earliest time (the end of quiet hours, or a few seconds for its link's card), whether it
waits, and for a WhatsApp copy its number (``to``) and its words when the row's body says more (``text``). Every change is one SQL statement
(``json_set``), and taking a place is a compare-and-set, so two writers never lose one another's field. Each change
takes the turn of the writes on a message's path (``data_store.writing``). A row with no places (every message from
before phase 6) is never sent again.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db, writing
from .preferences.models_chat import DEFAULT_ANSWER_WINDOW_MIN

WAITING = "waiting"
HANDED_OVER = "handed_over"
SENT = "sent"
UNSURE = "unsure"
REFUSED = "refused"
EXPIRED = "expired"
WITHDRAWN = "withdrawn"
STATES = (WAITING, HANDED_OVER, SENT, UNSURE, REFUSED, EXPIRED, WITHDRAWN)

# The channels whose receiver keeps a message by its id, so a second copy is harmless: a place left handed over by a
# stop waits again there. Anywhere else (WhatsApp can't say whether it went) it is unsure, never sent again.
KEPT_BY_ID = frozenset({MANDATORY_CHANNEL_NAME})

PLACES_KEY = "places"
# A channel's name is a key in the row's JSON path: only these characters, so a path is never built from anything else
_CHANNEL = re.compile(r"^[A-Za-z0-9_-]+$")


def stamp(moment: datetime) -> str:
    """A moment as a place keeps it: UTC, to the second, ISO with ``Z``."""
    return utc_iso(moment.replace(microsecond=0))


def place(*, until: datetime, to: str = "", waits: bool = True, earliest: datetime | None = None, text: str = "",
          now: datetime | None = None) -> dict[str, Any]:
    """A place as a message is saved with: waiting, due now (or at ``earliest``), trying until ``until``."""
    details: dict[str, Any] = {"state": WAITING, "failures": 0, "next_try": stamp(now or utc_now()),
                               "until": stamp(until), "waits": waits}
    if to:
        details["to"] = to
    if earliest is not None:
        details["earliest"] = stamp(earliest)
    if text:
        details["text"] = text
    return details


def waiting(channel: str, *, until: datetime, to: str = "", waits: bool = True,
            earliest: datetime | None = None) -> dict[str, Any]:
    """The details a message with one place is saved with (a reply on the channel the person wrote on)."""
    return {PLACES_KEY: {_checked(channel): place(until=until, to=to, waits=waits, earliest=earliest)}}


@dataclass(frozen=True)
class DeliveryRow:
    """One place of a row: what the send line needs to hand it over, and the outbox to time it."""

    id: int
    external_id: str
    channel: str
    state: str
    to: str
    body: str
    created_at: str
    in_reply_to: str
    channel_id: int
    failures: int
    next_try: datetime
    until: datetime
    earliest: datetime | None
    waits: bool
    text: str
    said: dict[str, Any]
    # The earlier message it quotes (``domain/message_marks.py``), for its frame; {} for none
    reply_to: dict[str, Any] = field(default_factory=dict)
    # The feeling the message carries (Hiro Row 1 - Body), for its frame; {} for none
    expression: dict[str, Any] = field(default_factory=dict)

    @property
    def words(self) -> str:
        """The words that go out (the row's body may say more: "(with a picture)")."""
        return self.text or self.body

    @property
    def due(self) -> datetime:
        """When this place may be tried next."""
        return max(self.next_try, self.earliest) if self.earliest else self.next_try


# Each place of each message of Hiro's that has places, as one row
_FROM = (
    "FROM messages m, json_each(m.metadata, '$.places') p "
    "WHERE m.sender_type = 'agent' AND json_valid(m.metadata) AND json_type(m.metadata, '$.places') = 'object' "
)
_SELECT = (
    "SELECT m.id, m.external_id, p.key, p.value, m.body, m.created_at, "
    "coalesce(json_extract(m.metadata, '$.in_reply_to'), ''), m.channel_id, "
    "coalesce(json_extract(m.metadata, '$.said'), '{}'), "
    "coalesce(json_extract(m.metadata, '$.expression'), '{}'), "
    "coalesce(json_extract(m.metadata, '$.reply_to'), '{}') " + _FROM
)


def _moment(text: Any, default: datetime) -> datetime:
    try:
        return parse_iso8601_utc(str(text)) if text else default
    except ValueError:
        return default


def _row(values: tuple[Any, ...]) -> DeliveryRow:
    details = json.loads(values[3]) if isinstance(values[3], str) else {}
    created = _moment(values[5], utc_now())
    earliest = details.get("earliest")
    said = json.loads(values[8]) if isinstance(values[8], str) else {}
    felt = json.loads(values[9]) if isinstance(values[9], str) else {}
    reply_to = json.loads(values[10]) if isinstance(values[10], str) else {}
    return DeliveryRow(
        id=int(values[0]), external_id=str(values[1]), channel=str(values[2]), state=str(details.get("state") or ""),
        to=str(details.get("to") or ""), body=str(values[4] or ""), created_at=str(values[5]),
        in_reply_to=str(values[6] or ""), channel_id=int(values[7] or 0), failures=int(details.get("failures") or 0),
        next_try=_moment(details.get("next_try"), created), until=_moment(details.get("until"), created),
        earliest=_moment(earliest, created) if earliest else None, waits=bool(details.get("waits", True)),
        text=str(details.get("text") or ""), said=said if isinstance(said, dict) else {},
        expression=felt if isinstance(felt, dict) else {}, reply_to=reply_to if isinstance(reply_to, dict) else {},
    )


def _checked(channel: str) -> str:
    if not _CHANNEL.match(channel or ""):
        raise ValueError(f"A place's channel is a plain name, not {channel!r}")
    return channel


def _path(channel: str, field: str) -> str:
    return f'$.{PLACES_KEY}."{_checked(channel)}".{field}'


def by_external_id(workspace_path: Path, external_id: str, channel: str) -> DeliveryRow | None:
    """The place on ``channel`` of the message a frame carries by its id (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        values = conn.execute(f"{_SELECT} AND m.external_id = ? AND p.key = ? ORDER BY m.id DESC LIMIT 1",
                              (external_id, channel)).fetchone()
    return _row(values) if values else None


def place_of(workspace_path: Path, row_id: int, channel: str) -> DeliveryRow | None:
    """One place of a row (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        values = conn.execute(f"{_SELECT} AND m.id = ? AND p.key = ?", (row_id, channel)).fetchone()
    return _row(values) if values else None


def places_of(workspace_path: Path, external_id: str) -> dict[str, DeliveryRow]:
    """Every place of a message, by channel (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(f"{_SELECT} AND m.external_id = ?", (external_id,)).fetchall()
    return {row.channel: row for row in map(_row, rows)}


def waiting_on(workspace_path: Path, channel: str, *, due_by: datetime | None = None,
               limit: int = 200) -> list[DeliveryRow]:
    """A channel's waiting places, oldest first; with ``due_by``, only those due by then (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(f"{_SELECT} AND p.key = ? AND json_extract(p.value, '$.state') = ? ORDER BY m.id",
                            (channel, WAITING)).fetchall()
    places = [_row(values) for values in rows]
    if due_by is not None:
        places = [p for p in places if p.due <= due_by or p.until <= due_by]
    return places[:limit]


def next_due(workspace_path: Path, channel: str) -> datetime | None:
    """When the channel's outbox should look again: its earliest waiting place's next try (or the end of its trying
    time, when that comes first); None when nothing waits (blocking)."""
    places = waiting_on(workspace_path, channel, limit=10_000)
    return min((min(p.due, p.until) for p in places), default=None)


def channels_waiting(workspace_path: Path) -> list[str]:
    """The channels with a waiting place (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(f"SELECT DISTINCT p.key {_FROM} AND json_extract(p.value, '$.state') = ?",  # noqa: S608
                            (WAITING,)).fetchall()
    return sorted(str(r[0]) for r in rows)


def move(workspace_path: Path, row_id: int, channel: str, to_state: str, *, from_state: str | tuple[str, ...] | None = None,
         next_try: datetime | None = None) -> bool:
    """Set one place's state in one statement; with ``from_state``, only when it is in that state now (taking a place
    is a compare-and-set: two lines can't both take it). With ``next_try``, a try that didn't go: its failures go up by
    one and it is tried again then. Answers whether the place moved (blocking)."""
    if to_state not in STATES:
        raise ValueError(f"A delivery state is one of {STATES}, not {to_state!r}")
    ensure_data_db(workspace_path)
    state_path = _path(channel, "state")
    if next_try is None:
        sql = "UPDATE messages SET metadata = json_set(metadata, ?, ?) WHERE id = ?"
        params: tuple[Any, ...] = (state_path, to_state, row_id)
    else:
        failures_path = _path(channel, "failures")
        sql = ("UPDATE messages SET metadata = json_set(metadata, ?, ?, ?, "
               "coalesce(json_extract(metadata, ?), 0) + 1, ?, ?) WHERE id = ?")
        params = (state_path, to_state, failures_path, failures_path, _path(channel, "next_try"), stamp(next_try),
                  row_id)
    sql += " AND json_extract(metadata, ?) IS NOT NULL"
    params = (*params, state_path)
    if from_state is not None:
        froms = (from_state,) if isinstance(from_state, str) else from_state
        sql += f" AND json_extract(metadata, ?) IN ({', '.join('?' * len(froms))})"
        params = (*params, state_path, *froms)
    with writing(workspace_path) as conn:
        moved = conn.execute(sql, params).rowcount
    return moved > 0


def go_now(workspace_path: Path, row_id: int, channel: str) -> None:
    """A waiting place has no earliest time any longer: what it waited for came, or isn't waited for (blocking)."""
    state_path = _path(channel, "state")
    with writing(workspace_path) as conn:
        conn.execute("UPDATE messages SET metadata = json_remove(metadata, ?) WHERE id = ? "
                     "AND json_extract(metadata, ?) = ?", (_path(channel, "earliest"), row_id, state_path, WAITING))


def due_now(workspace_path: Path, channel: str, now: datetime) -> int:
    """Every waiting place of a channel is due now (it signed in); answers how many (blocking)."""
    ensure_data_db(workspace_path)
    state_path, next_path = _path(channel, "state"), _path(channel, "next_try")
    with writing(workspace_path) as conn:
        return conn.execute(
            "UPDATE messages SET metadata = json_set(metadata, ?, ?) WHERE sender_type = 'agent' "
            "AND json_valid(metadata) AND json_extract(metadata, ?) = ?",
            (next_path, stamp(now), state_path, WAITING)).rowcount


def handed_over(workspace_path: Path) -> list[DeliveryRow]:
    """Every place left handed over (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(f"{_SELECT} AND json_extract(p.value, '$.state') = ? ORDER BY m.id",
                            (HANDED_OVER,)).fetchall()
    return [_row(values) for values in rows]


def withdraw(workspace_path: Path, kind: str, code: str, channel: str) -> list[str]:
    """Take back the waiting places on ``channel`` of every message of ``kind`` about ``code`` (a part's "down" notice
    once it is back): each becomes withdrawn. Answers the messages' ids (blocking)."""
    ensure_data_db(workspace_path)
    state_path = _path(channel, "state")
    with writing(workspace_path) as conn:
        rows = conn.execute(
            "SELECT id, external_id FROM messages WHERE sender_type = 'agent' AND json_valid(metadata) "
            "AND json_extract(metadata, '$.said.kind') = ? AND json_extract(metadata, '$.said.code') = ? "
            "AND json_extract(metadata, ?) = ?", (kind, code, state_path, WAITING)).fetchall()
        for row_id, _external_id in rows:
            conn.execute("UPDATE messages SET metadata = json_set(metadata, ?, ?) WHERE id = ? "
                         "AND json_extract(metadata, ?) = ?", (state_path, WITHDRAWN, row_id, state_path, WAITING))
    return [str(r[1]) for r in rows]


def add_place(workspace_path: Path, row_id: int, place_name: str) -> None:
    """Add a place the message reached to its ``sent_to`` list, in one statement (blocking)."""
    ensure_data_db(workspace_path)
    with writing(workspace_path) as conn:
        conn.execute(
            "UPDATE messages SET metadata = json_set(metadata, '$.sent_to', "
            "json_insert(coalesce(json_extract(metadata, '$.sent_to'), json('[]')), '$[#]', ?)) WHERE id = ? "
            "AND NOT EXISTS (SELECT 1 FROM json_each(coalesce(json_extract(metadata, '$.sent_to'), '[]')) "
            "WHERE value = ?)",
            (place_name, row_id, place_name),
        )


# -- the one state from before, as one place (a start-time step of data.db: ``data_store.ensure_data_db``) ---------

# What the old rule gave a message: its answer window, counted from when it was saved (chat.answer_window_min's default)
_OLD_TRYING = timedelta(minutes=DEFAULT_ANSWER_WINDOW_MIN)
_OLD = ("sender_type = 'agent' AND json_valid(metadata) AND json_extract(metadata, '$.delivery') IS NOT NULL "
        "AND json_extract(metadata, '$.delivery_channel') IS NOT NULL AND json_extract(metadata, '$.places') IS NULL")


def places_for_old_states(conn: sqlite3.Connection) -> int:
    """Each message's one delivery state (its state, its channel, its number) becomes its one place, once
    (idempotent: a row with places is left as it is); answers the rows changed. Only the metadata changes: no row is
    added or removed. The caller commits."""
    rows = conn.execute(
        f"SELECT id, json_extract(metadata, '$.delivery'), json_extract(metadata, '$.delivery_channel'), "  # noqa: S608
        f"coalesce(json_extract(metadata, '$.delivery_to'), ''), created_at FROM messages WHERE {_OLD}").fetchall()
    for row_id, state, channel, to, created_at in rows:
        if not _CHANNEL.match(str(channel)):
            continue  # never written: a channel is a plain name
        saved = _moment(created_at, utc_now())
        details = place(until=saved + _OLD_TRYING, to=str(to), now=saved)
        details["state"] = str(state) if state in STATES else WAITING
        conn.execute(
            "UPDATE messages SET metadata = json_remove(json_set(metadata, '$.places', json_object(?, json(?))), "
            "'$.delivery', '$.delivery_channel', '$.delivery_to') WHERE id = ?",
            (str(channel), json.dumps(details), row_id))
    return len(rows)
