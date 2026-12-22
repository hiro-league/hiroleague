"""Skill records (Hiro Row 1 - Mind B): what each skill did with a person, and how each thing ended, in data.db's
``skill_record_entries``.

An entry is one thing one skill did with one person: one question asked. It is open, waiting for an answer, until it
is ended, ``answered`` or ``refused``. There is at most one open entry for the same skill and the same thing, so
starting a thing twice keeps one. A question asked for no skill is About you's. A skill's status line is built by code
from these entries and its uses (``services/skills/status.py``); Hiro never reads the table.

A question is kept when the conversation Hiro started with it is sent (``services/initiation/wakes.py``), and by memory
extraction for one asked in a reply (``domain/person_memory.py``), which also ends them.

Kept per person and character, as memory is, and as long as the person's memories: :func:`clear` removes them, and
the skills' uses with them (``domain/skill_uses.py``).

Functions are synchronous over short connections: call them off the loop.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now

from .data_store import data_db_path, ensure_data_db


# The About you skill (``hirocli/skills/about_you``): the home of a question that was asked for no skill
ABOUT_YOU = "about_you"
# How a question stands: it waits while its entry is open
WAITING, ANSWERED, REFUSED = "waiting", "answered", "refused"


class SkillRecordError(ValueError):
    """An entry that can't be kept or ended as asked, in words."""


@dataclass(frozen=True)
class Entry:
    """One thing a skill did with a person. ``ended`` "" is open."""

    id: int
    user_id: int
    character_id: str
    skill: str
    what: str
    started_at: str
    ended: str
    ended_at: str

    @property
    def open(self) -> bool:
        return not self.ended


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _from_row(row: sqlite3.Row) -> Entry:
    return Entry(id=int(row["id"]), user_id=int(row["user_id"]), character_id=row["character_id"],
                 skill=row["skill"], what=row["what"], started_at=row["started_at"], ended=row["ended"],
                 ended_at=row["ended_at"])


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def start(workspace_path: Path, user_id: int, character_id: str, skill: str, what: str,
          at: datetime | None = None) -> Entry:
    """Keep a thing ``skill`` started with this person, open. The same thing still open is kept once: the open entry
    is answered as it is."""
    what = _one_line(what)
    if not skill or not what:
        raise SkillRecordError("A skill's entry needs its skill and what it did.")
    with _connect(workspace_path) as conn:
        # The unique index on the open entries refuses a second one: the first stands
        conn.execute("INSERT OR IGNORE INTO skill_record_entries (user_id, character_id, skill, what, started_at) "
                     "VALUES (?, ?, ?, ?, ?)", (user_id, character_id, skill, what, utc_iso(at or utc_now())))
        row = conn.execute("SELECT * FROM skill_record_entries WHERE user_id = ? AND character_id = ? AND skill = ? "
                           "AND what = ? COLLATE NOCASE AND ended = ''", (user_id, character_id, skill, what)).fetchone()
        conn.commit()
    return _from_row(row)


def end(workspace_path: Path, entry_id: int, how: str, at: datetime | None = None) -> Entry:
    """End an open entry, with how it ended in the skill's own word (``answered``, ``refused``). An entry that isn't
    there, or has ended already, is refused in words."""
    how = _one_line(how)
    if not how:
        raise SkillRecordError("Ending an entry needs how it ended.")
    with _connect(workspace_path) as conn:
        changed = conn.execute("UPDATE skill_record_entries SET ended = ?, ended_at = ? WHERE id = ? AND ended = ''",
                               (how, utc_iso(at or utc_now()), entry_id)).rowcount
        row = conn.execute("SELECT * FROM skill_record_entries WHERE id = ?", (entry_id,)).fetchone()
        conn.commit()
    if row is None:
        raise SkillRecordError(f"No skill entry {entry_id}.")
    if not changed:
        raise SkillRecordError(f"Skill entry {entry_id} has ended already ({row['ended']}).")
    return _from_row(row)


def end_in(conn: sqlite3.Connection, user_id: int, character_id: str, entry_id: int, how: str, now: str) -> str | None:
    """End this person's open entry, whichever skill asked it, inside the caller's transaction (memory extraction's,
    which closes a question with the facts it wrote). Answers what the entry was; None when the person has no such
    open entry."""
    row = conn.execute("SELECT what FROM skill_record_entries WHERE id = ? AND user_id = ? AND character_id = ? "
                       "AND ended = ''", (entry_id, user_id, character_id)).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE skill_record_entries SET ended = ?, ended_at = ? WHERE id = ?", (how, now, entry_id))
    return str(row[0])


def keep_waiting_in(conn: sqlite3.Connection, user_id: int, character_id: str, skill: str, what: str,
                    asked_at: str) -> bool:
    """Keep a question asked at ``asked_at`` that waits for an answer, inside the caller's transaction. The same
    question kept already, waiting then or since, stays the one: writing it twice, or after the person answered it,
    adds none. Answers whether it was added."""
    what = _one_line(what)
    if not skill or not what:
        return False
    if conn.execute("SELECT 1 FROM skill_record_entries WHERE user_id = ? AND character_id = ? AND skill = ? AND "
                    "what = ? COLLATE NOCASE AND (ended = '' OR ended_at >= ?)",
                    (user_id, character_id, skill, what, asked_at)).fetchone():
        return False
    conn.execute("INSERT INTO skill_record_entries (user_id, character_id, skill, what, started_at) "
                 "VALUES (?, ?, ?, ?, ?)", (user_id, character_id, skill, what, asked_at))
    return True


def keep_ended_in(conn: sqlite3.Connection, user_id: int, character_id: str, skill: str, what: str, how: str,
                  now: str) -> bool:
    """Keep a thing ``skill`` did with this person that started and ended in one conversation (a question asked and
    answered or refused there), inside the caller's transaction. The same thing still open is ended; the same thing
    kept with the same ending is kept once. Answers whether anything changed."""
    what = _one_line(what)
    if not what:
        return False
    whose = "user_id = ? AND character_id = ? AND skill = ? AND what = ? COLLATE NOCASE"
    values = (user_id, character_id, skill, what)
    still = conn.execute(f"SELECT id FROM skill_record_entries WHERE {whose} AND ended = ''", values).fetchone()  # noqa: S608
    if still is not None:
        conn.execute("UPDATE skill_record_entries SET ended = ?, ended_at = ? WHERE id = ?", (how, now, still[0]))
        return True
    if conn.execute(f"SELECT 1 FROM skill_record_entries WHERE {whose} AND ended = ?", (*values, how)).fetchone():  # noqa: S608
        return False
    conn.execute("INSERT INTO skill_record_entries (user_id, character_id, skill, what, started_at, ended, ended_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, character_id, skill, what, now, how, now))
    return True


def entries(workspace_path: Path, user_id: int, character_id: str, skill: str = "", *,
            open_only: bool = False) -> list[Entry]:
    """This person's entries with this character, the oldest first: one skill's, or every skill's."""
    where, values = "user_id = ? AND character_id = ?", [user_id, character_id]
    if skill:
        where, values = f"{where} AND skill = ?", [*values, skill]
    if open_only:
        where = f"{where} AND ended = ''"
    with _connect(workspace_path) as conn:
        rows = conn.execute(f"SELECT * FROM skill_record_entries WHERE {where} ORDER BY id", values).fetchall()  # noqa: S608
    return [_from_row(r) for r in rows]


def clear(workspace_path: Path, user_id: int, character_id: str = "") -> int:
    """Remove this person's entries and the skills' uses with them, with one character or with all: they are kept as
    long as the person's memories. Answers how many entries went."""
    where, values = "user_id = ?", [user_id]
    if character_id:
        where, values = f"{where} AND character_id = ?", [*values, character_id]
    with _connect(workspace_path) as conn:
        gone = conn.execute(f"DELETE FROM skill_record_entries WHERE {where}", values).rowcount  # noqa: S608
        conn.execute(f"DELETE FROM skill_uses WHERE {where}", values)  # noqa: S608
        conn.commit()
    return int(gone)
