"""Skill uses (the harness plan, phase 1): each stretch of one skill with one person, in data.db's ``skill_uses``.

A use belongs to one conversation. It starts at the message where Hiro read the skill (the person's message, for a
reply; Hiro's own, for a conversation Hiro started with it) and is in use until it is ended, one of three ways:

- **left** (:data:`LEFT`): Hiro left it in a reply, with why (:data:`WHY_WORDS`) and Hiro's own note on where it
  stopped;
- **quiet** (:data:`QUIET`): its conversation went quiet, or its chat was cleared or deleted. Memory extraction then
  says in a line where it stopped (:func:`stands_in`), as it does for a use that goes on;
- **switched off** (:data:`OFF`): the owner switched the skill off while it was in use. It stops at once, and nothing
  new is kept of it.

``ended_in`` is the message it ended at: the person's message whose reply left it, or the last message of the
conversation as it ended. At most one use of a skill is open in one conversation with one character. Reading the
skill again later opens a new use.

Which uses are over is judged by ``services/skills/uses.py``; this module only keeps them. With the questions a skill
asked (``domain/skill_records.py``) they are the skill's record, kept per person and character for as long as the
person's memories: ``skill_records.clear`` removes both.

Functions are synchronous over short connections: call them off the loop. Those that write on a message's path take
its turn (``data_store.writing``); those ending in ``_in`` work inside the caller's transaction.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db, writing
from .said import SAID_KEY, STARTED, in_history

# How a use ended
LEFT, QUIET, OFF = "left", "quiet", "off"
# Why Hiro left a skill, as ``skill_leave`` takes it, and in words
LOST_INTEREST, INTERRUPTED = "lost_interest", "interrupted"
NOTHING_LEFT, TEXT_SAYS_DONE = "nothing_left", "its_text_says_done"
WHY_WORDS = {LOST_INTEREST: "they lost interest", INTERRUPTED: "it was interrupted before it was finished",
             NOTHING_LEFT: "it had nothing left to do", TEXT_SAYS_DONE: "it ended as its text says"}
# The longest where a use stands is kept: a few sentences
MOST_STANDS = 600


@dataclass(frozen=True)
class SkillUse:
    """One use of one skill with one person. ``ended`` "" is a use still open. ``by_hiro``: it began in a conversation
    Hiro started (else in a reply)."""

    id: int
    user_id: int
    character_id: str
    skill: str
    channel_id: int
    read_at: str
    by_hiro: bool
    began: str
    stands: str = ""
    ended: str = ""
    how: str = ""
    why: str = ""
    ended_in: str = ""

    @property
    def open(self) -> bool:
        return not self.ended


@dataclass(frozen=True)
class Leave:
    """A skill left in a reply: why (a key of :data:`WHY_WORDS`) and where it stopped, in Hiro's words."""

    why: str
    where: str


@dataclass(frozen=True)
class Over:
    """A use that code ends: when and at which message, because its conversation went quiet (``how``: :data:`QUIET`) or
    its skill was switched off (:data:`OFF`)."""

    use: SkillUse
    at: str
    message_id: str
    how: str = QUIET


def _from_row(row: sqlite3.Row) -> SkillUse:
    return SkillUse(id=int(row["id"]), user_id=int(row["user_id"]), character_id=row["character_id"],
                    skill=row["skill"], channel_id=int(row["channel_id"]), read_at=row["read_at"],
                    by_hiro=bool(row["by_hiro"]), began=row["began"], stands=row["stands"], ended=row["ended"],
                    how=row["how"], why=row["why"], ended_in=row["ended_in"])


def _stands(words: str) -> str:
    return " ".join(str(words or "").split())[:MOST_STANDS]


# -- reading ------------------------------------------------------------------------------------------------------------


def _read(workspace_path: Path, where: str, values: Sequence[object]) -> list[SkillUse]:
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"SELECT * FROM skill_uses WHERE {where} ORDER BY id", values).fetchall()  # noqa: S608
    return [_from_row(r) for r in rows]


def chats_using(workspace_path: Path, skills: Iterable[str]) -> list[int]:
    """The chats where one of these skills is in use, by its record (blocking)."""
    among = json.dumps(sorted(skills))
    return sorted({u.channel_id for u in _read(
        workspace_path, "ended = '' AND skill IN (SELECT value FROM json_each(?))", (among,))})


def open_in(workspace_path: Path, channel_id: int) -> list[SkillUse]:
    """The uses open in a chat, in the order the skills were read, whichever character it was with (blocking)."""
    return _read(workspace_path, "channel_id = ? AND ended = ''", (int(channel_id),))


def of_person(workspace_path: Path, user_id: int, character_id: str) -> list[SkillUse]:
    """Every use of a person's with a character, across their chats, the oldest first (blocking)."""
    return _read(workspace_path, "user_id = ? AND character_id = ?", (int(user_id), character_id))


def touching(workspace_path: Path, channel_id: int, character_id: str, since: str, until: str) -> list[SkillUse]:
    """The uses of a chat that touch the exchanges from ``since`` to ``until`` (ISO, UTC), open or ended, the oldest
    first (blocking)."""
    return _read(workspace_path, "channel_id = ? AND character_id = ? AND began <= ? AND (ended = '' OR ended >= ?)",
                 (int(channel_id), character_id, until, since))


def at_messages(workspace_path: Path, message_ids: Sequence[str]) -> list[SkillUse]:
    """The uses that began or ended at any of these messages (blocking)."""
    ids = json.dumps([str(i) for i in message_ids if i])
    among = "(SELECT value FROM json_each(?))"
    return _read(workspace_path, f"read_at IN {among} OR ended_in IN {among}", (ids, ids))


def last_of_each(uses: Iterable[SkillUse]) -> dict[str, SkillUse]:
    """Each skill's latest use, by skill: when it was last used. Pure."""
    out: dict[str, SkillUse] = {}
    for use in uses:
        if use.skill not in out or out[use.skill].began <= use.began:
            out[use.skill] = use
    return out


def last_ended(uses: Iterable[SkillUse]) -> dict[str, SkillUse]:
    """Each skill's latest use that has ended, by skill: how it ended and where it stopped. Pure."""
    out: dict[str, SkillUse] = {}
    for use in uses:
        if use.ended and (use.skill not in out or out[use.skill].ended <= use.ended):
            out[use.skill] = use
    return out


# -- writing ------------------------------------------------------------------------------------------------------------


def _open_in(conn: sqlite3.Connection, *, user_id: int, character_id: str, skill: str, channel_id: int, read_at: str,
             by_hiro: bool, began: str) -> bool:
    """Open a use inside the caller's transaction; False when it is there already (its message opened it, or the
    skill is in use in this chat)."""
    return bool(conn.execute(
        "INSERT OR IGNORE INTO skill_uses (user_id, character_id, skill, channel_id, read_at, by_hiro, began) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (int(user_id), character_id, skill, int(channel_id), read_at, int(by_hiro), began)).rowcount)


def write_reply(workspace_path: Path, *, character_id: str, message_id: str, read: Sequence[str],
                left: Mapping[str, Leave], at: datetime | None = None) -> bool:
    """A reply's end: the uses it opened (``read``, by skill id in the order read) and those it ended (``left``), in
    one transaction (blocking). A skill read and left in one reply is kept as a use that began and ended there.
    False, and nothing written, when the person's message is gone (its chat was cleared while Hiro answered)."""
    now = utc_iso(at or utc_now())
    with writing(workspace_path) as conn:
        row = conn.execute("SELECT m.channel_id, m.created_at, c.user_id FROM messages m JOIN channels c ON c.id = "
                           "m.channel_id WHERE m.external_id = ? AND m.sender_type = 'user' ORDER BY m.id DESC LIMIT 1",
                           (message_id,)).fetchone()
        if row is None:
            return False
        channel_id, said_at, user_id = int(row[0]), str(row[1]), int(row[2])
        for skill in read:
            _open_in(conn, user_id=user_id, character_id=character_id, skill=skill, channel_id=channel_id,
                     read_at=message_id, by_hiro=False, began=said_at)
        for skill, leave in left.items():
            conn.execute(
                "UPDATE skill_uses SET ended = ?, how = ?, why = ?, stands = ?, ended_in = ? "
                "WHERE channel_id = ? AND character_id = ? AND skill = ? AND ended = ''",
                (now, LEFT, leave.why, _stands(leave.where), message_id, channel_id, character_id, skill))
        conn.commit()
    return True


def _end_in(conn: sqlite3.Connection, over: Iterable[Over]) -> int:
    return sum(conn.execute("UPDATE skill_uses SET ended = ?, how = ?, ended_in = ? WHERE id = ? AND ended = ''",
                            (o.at, o.how, o.message_id, o.use.id)).rowcount for o in over)


def end(workspace_path: Path, over: Sequence[Over]) -> int:
    """End the uses that are over (blocking); answers how many ended."""
    if not over:
        return 0
    with writing(workspace_path) as conn:
        ended = _end_in(conn, over)
        conn.commit()
    return ended


def end_chat_in(conn: sqlite3.Connection, channel_id: int) -> int:
    """A chat is cleared or deleted, inside the caller's transaction: its open uses go quiet, and stay kept. No
    message of theirs is left to name."""
    return int(conn.execute("UPDATE skill_uses SET ended = ?, how = ? WHERE channel_id = ? AND ended = ''",
                            (utc_iso(utc_now()), QUIET, int(channel_id))).rowcount)


def write_start(workspace_path: Path, *, user_id: int, character_id: str, channel_id: int, message_id: str, at: str,
                gone: Sequence[Over] = (), skill: str = "", asks: str = "", asked_for: str = "") -> bool:
    """A conversation Hiro started was sent (blocking), in one transaction: the uses of the conversation it replaces
    end (``gone``), the ``skill`` it follows is in use from its message on, and the question it ``asks`` waits for an
    answer under the skill ``asked_for``. Each only once, so writing it again changes nothing. A skill already in use
    in a conversation that goes on opens no second one. Answers whether a use was opened."""
    from . import skill_records

    with writing(workspace_path) as conn:
        _end_in(conn, gone)
        opened_one = False
        if skill:
            # A use that covers its time: the skill was in use when it was sent, open still or ended since
            covered = conn.execute(
                "SELECT 1 FROM skill_uses WHERE channel_id = ? AND character_id = ? AND skill = ? AND began <= ? AND "
                "(ended = '' OR ended > ?)", (int(channel_id), character_id, skill, at, at)).fetchone()
            opened_one = covered is None and _open_in(conn, user_id=user_id, character_id=character_id, skill=skill,
                                                      channel_id=channel_id, read_at=message_id, by_hiro=True, began=at)
        if asks and asked_for:
            skill_records.keep_waiting_in(conn, user_id, character_id, asked_for, asks, at)
        conn.commit()
    return opened_one


def stands_in(conn: sqlite3.Connection, user_id: int, character_id: str, use_id: int, where: str) -> str | None:
    """Memory extraction's line on where a use stands, inside its transaction: the use's skill; None when there is no
    such use of this person's, Hiro left it (Hiro's own note stays), or its skill was switched off (nothing new is
    kept of it)."""
    row = conn.execute("UPDATE skill_uses SET stands = ? WHERE id = ? AND user_id = ? AND character_id = ? AND "
                       "how NOT IN (?, ?) RETURNING skill",
                       (_stands(where), int(use_id), int(user_id), character_id, LEFT, OFF)).fetchone()
    return str(row[0]) if row is not None else None


# -- the first rows -----------------------------------------------------------------------------------------------------


def uses_from_marks(conn: sqlite3.Connection) -> int:
    """The table's first rows (a start-time step of data.db, run once, as the table is made): each skill a person's
    message is marked with (``skills_loaded``), and each sent conversation Hiro started with one, as a use that went
    quiet. When it did isn't known, so it ends as it began, at no message. Answers how many. A message whose marks
    can't be read is passed over."""
    found = conn.execute(
        "SELECT m.external_id, m.sender_type, m.created_at, m.metadata, m.channel_id, c.user_id, c.character_id "
        "FROM messages m JOIN channels c ON c.id = m.channel_id JOIN users u ON u.id = c.user_id "
        "WHERE json_valid(m.metadata) AND ((m.sender_type = 'user' AND "
        "json_type(m.metadata, '$.skills_loaded') = 'array') OR "
        f"(json_extract(m.metadata, '$.{SAID_KEY}.kind') = ? AND "  # noqa: S608 — a constant key
        f"coalesce(json_extract(m.metadata, '$.{SAID_KEY}.stamp.skill'), '') != '')) ORDER BY m.id",
        (STARTED.name,)).fetchall()
    made = 0
    for message_id, sender, at, raw, channel_id, user_id, character_id in found:
        meta = json.loads(raw)
        by_hiro = sender != "user"
        if by_hiro and not in_history(meta):
            continue  # it never left
        skills = [meta[SAID_KEY]["stamp"]["skill"]] if by_hiro else meta["skills_loaded"]
        for skill in skills:
            if isinstance(skill, str) and skill:
                made += conn.execute(
                    "INSERT OR IGNORE INTO skill_uses (user_id, character_id, skill, channel_id, read_at, by_hiro, "
                    "began, ended, how) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (user_id, character_id, skill, channel_id, message_id, int(by_hiro), at, at, QUIET)
                ).rowcount
    return made


__all__ = [
    "INTERRUPTED", "LEFT", "LOST_INTEREST", "NOTHING_LEFT", "OFF", "QUIET", "TEXT_SAYS_DONE", "WHY_WORDS", "Leave", "Over",
    "SkillUse", "at_messages", "chats_using", "end", "end_chat_in", "last_ended", "last_of_each", "of_person", "open_in",
    "stands_in", "touching", "uses_from_marks", "write_reply", "write_start",
]
