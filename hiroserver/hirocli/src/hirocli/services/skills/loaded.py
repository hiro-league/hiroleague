"""The skills a conversation has loaded (Hiro Row 1 - Mind B, phase 12), kept by code.

A skill Hiro reads with ``skill_read`` is loaded: it stays with Hiro for the rest of the conversation, and its text
sits once, at the message where it was read (``runtime/agent_graph/chat_history.py`` shows it there). There is no
put-down step: the set ends with the conversation.

**The set** is the marks on the conversation's messages, with no table of its own:

- a reply's turn that read a skill marks its person's message, beside the turn's tool record, under
  :data:`MARK_KEY` (the skills' ids, in the order read), at the turn's end (the agent manager, from
  :class:`TurnLoads`);
- a conversation Hiro started with a skill is marked by the wake's stamp naming it (``said.stamp.skill``): the stamp
  is the entry itself, not a second record.

**A conversation** is the messages between two quiet gaps (memory's own, ``memory.extraction.session_gap_minutes``,
the silence after which memory takes a conversation as a finished session), or from a conversation Hiro started on:
the silence after his message doesn't end it, since the person's answer, whenever it comes, is still that
conversation (:func:`conversation_start`).

**A running turn** keeps its conversation's set in :class:`TurnLoads`, one per turn (the turn's scope sets it,
``runtime/agent_graph/turn_scope.py``): the turn's context hands in what the conversation loaded before the turn, and
``skill_read`` adds each skill it reads, so a second read, in this turn or a later one, answers that it is already
loaded.

**Last used:** a skill's last use with a person, from the same marks across all their conversations with the
character (:func:`last_uses`), for the skills list.

Pure but for :func:`mark`, which writes a turn's mark, and :func:`last_uses`, which reads the marks.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc

from ...domain.person_memory import short_day
from ...domain.said import SAID_KEY, STARTED, said_of
from .registry import Skill, find

# The one tool the skills give Hiro, and its input: the skill to read
TOOL_NAME = "skill_read"
SKILL_PARAM = "skill"
# Where a person's message keeps the skills its turn loaded: their ids, in the order read
MARK_KEY = "skills_loaded"

_RAN = "completed"
# A skill's last use, as the skills list says it
_IN_A_REPLY = "in a reply"
_IN_A_START = "in a conversation you started"
_NOT_YET = "not yet"


# -- a message's marks --------------------------------------------------------------------------------------------------


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    meta = row.get("metadata")
    return meta if isinstance(meta, dict) else {}


def start_stamp(row: dict[str, Any]) -> dict[str, Any] | None:
    """The stamp of a conversation Hiro started, when this row is one; else None."""
    said = said_of(_meta(row))
    if said.get("kind") != STARTED.name:
        return None
    stamp = said.get("stamp")
    return stamp if isinstance(stamp, dict) else {}


def marks_of(row: dict[str, Any]) -> list[str]:
    """The skills a message marks as loaded there, by id: a person's message, those its turn read; a conversation
    Hiro started, the skill its stamp names. [] for any other message."""
    stamp = start_stamp(row)
    if stamp is not None:
        skill = str(stamp.get("skill") or "").strip()
        return [skill] if skill else []
    if str(row.get("sender_type") or "") != "user":
        return []
    ids = _meta(row).get(MARK_KEY)
    return [str(i) for i in ids if isinstance(i, str) and i] if isinstance(ids, list) else []


def named_in(tool: Any) -> str:
    """The skill a kept ``skill_read`` call that ran asked for, as the model named it; "" for another tool's call, a
    call that didn't run (refused, failed, cut off), or one whose kept args were cut short."""
    if not isinstance(tool, dict) or tool.get("name") != TOOL_NAME or tool.get("status", _RAN) != _RAN:
        return ""
    try:
        args = json.loads(tool.get("args") or "{}")
    except ValueError:  # the kept args were cut short: a skill's name never is, so this was no read
        return ""
    return str(args.get(SKILL_PARAM) or "").strip() if isinstance(args, dict) else ""


# -- the conversation's set ---------------------------------------------------------------------------------------------


def _at(row: dict[str, Any]) -> datetime | None:
    try:
        return parse_iso8601_utc(str(row.get("created_at") or ""))
    except ValueError:
        return None


def conversation_start(rows: Sequence[dict[str, Any]], now: datetime, quiet: timedelta) -> int:
    """Where the conversation going on at ``now`` starts in ``rows`` (oldest first): the index of its first row,
    ``len(rows)`` when the conversation has gone quiet since the last one."""
    later = now
    for at in range(len(rows) - 1, -1, -1):
        row = rows[at]
        if start_stamp(row) is not None:
            return at  # Hiro started the conversation here: the silence after his message doesn't end it
        when = _at(row)
        if when is not None:
            if later - when > quiet:
                return at + 1
            later = when
    return 0


def loaded_in(rows: Sequence[dict[str, Any]], skills: Sequence[Skill]) -> list[Skill]:
    """The skills ``rows`` mark as loaded, each once, in the order loaded; a mark naming no skill there is now (a
    house's skill taken away) is left out."""
    out: list[Skill] = []
    for row in rows:
        for skill_id in marks_of(row):
            skill = next((s for s in skills if s.id == skill_id), None)
            if skill is not None and skill not in out:
                out.append(skill)
    return out


def loaded_from(rows: Sequence[dict[str, Any]], skills: Sequence[Skill], now: datetime,
                quiet: timedelta) -> list[Skill]:
    """The skills the conversation going on at ``now`` has loaded, from its rows before this turn (oldest first)."""
    return loaded_in(rows[conversation_start(rows, now, quiet):], skills)


# -- a running turn -----------------------------------------------------------------------------------------------------


@dataclass
class TurnLoads:
    """The skills a running turn's conversation has loaded: ``before`` the turn (its context hands them in), then
    those the turn reads (``read``, by id, in order), which its end marks on its person's message."""

    before: set[str] = field(default_factory=set)
    read: list[str] = field(default_factory=list)

    def has(self, skill_id: str) -> bool:
        return skill_id in self.before or skill_id in self.read

    def add(self, skill_id: str) -> None:
        if not self.has(skill_id):
            self.read.append(skill_id)


_TURN: ContextVar[TurnLoads | None] = ContextVar("hiro_turn_skills", default=None)


def begin(loads: TurnLoads) -> Token[TurnLoads | None]:
    """From here, the turn's context and ``skill_read`` share ``loads``; hand the token to :func:`end`."""
    return _TURN.set(loads)


def end(token: Token[TurnLoads | None]) -> None:
    _TURN.reset(token)


@contextmanager
def turn_loads(loads: TurnLoads | None = None) -> Iterator[TurnLoads]:
    """A block that runs as one turn, with its own set (tests, and a turn run outside the turn's scope)."""
    loads = loads if loads is not None else TurnLoads()
    token = begin(loads)
    try:
        yield loads
    finally:
        end(token)


def current() -> TurnLoads | None:
    """The running turn's set; None outside a turn (the command line, the control port)."""
    return _TURN.get()


def mark(workspace_path: Path, message_id: str, skill_ids: Sequence[str]) -> None:
    """Mark the person's message ``message_id`` with the skills its turn loaded (blocking): a turn's mark, on the
    message's path. Nothing when it loaded none."""
    from ...domain.data_store import writing

    if not skill_ids:
        return
    with writing(workspace_path) as conn:
        conn.execute(
            f"UPDATE messages SET metadata = json_set(CASE WHEN json_valid(metadata) THEN metadata ELSE '{{}}' END, "
            f"'$.{MARK_KEY}', json(?)) WHERE id = (SELECT id FROM messages WHERE external_id = ? AND "  # noqa: S608
            "sender_type = 'user' ORDER BY id DESC LIMIT 1)", (json.dumps(list(skill_ids)), message_id))
        conn.commit()


# -- last used ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LastUse:
    """A skill's last use with a person: when, and whether in a conversation Hiro started (else in a reply)."""

    at: datetime
    started: bool = False


def last_uses_in(rows: Sequence[dict[str, Any]]) -> dict[str, LastUse]:
    """Each skill's last use in ``rows`` (oldest first), by id. Pure."""
    out: dict[str, LastUse] = {}
    for row in rows:
        when = _at(row)
        if when is None:
            continue
        started = start_stamp(row) is not None
        for skill_id in marks_of(row):
            if skill_id not in out or out[skill_id].at <= when:
                out[skill_id] = LastUse(when, started)
    return out


def last_uses(workspace_path: Path, user_id: int, character_id: str) -> dict[str, LastUse]:
    """Each skill's last use with a person, across all their conversations with the character (blocking): the
    marks of the turns that read one, and the stamps of the conversations Hiro started with one."""
    from ...domain.data_store import data_db_path, ensure_data_db

    if not user_id:
        return {}
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        found = conn.execute(
            "SELECT m.sender_type, m.created_at, m.metadata FROM messages m JOIN channels c ON c.id = m.channel_id "
            "WHERE c.user_id = ? AND c.character_id = ? AND json_valid(m.metadata) AND ("
            f"(m.sender_type = 'user' AND json_type(m.metadata, '$.{MARK_KEY}') = 'array') OR "  # noqa: S608
            f"(json_extract(m.metadata, '$.{SAID_KEY}.kind') = ? AND "
            f"coalesce(json_extract(m.metadata, '$.{SAID_KEY}.stamp.skill'), '') != '')) ORDER BY m.id",
            (user_id, character_id, STARTED.name)).fetchall()
    return last_uses_in([{"sender_type": r[0], "created_at": r[1], "metadata": json.loads(r[2])} for r in found])


def last_used_words(use: LastUse | None, today: date) -> str:
    """A skill's last use as the skills list says it, in the house's time: "Dec 10, in a reply", "Dec 4, in a
    conversation you started", or "not yet". Pure."""
    if use is None:
        return _NOT_YET
    day = short_day(use.at.astimezone().date().isoformat(), today)
    return f"{day}, {_IN_A_START if use.started else _IN_A_REPLY}"


def find_named(skills: Sequence[Skill], tool: Any) -> Skill | None:
    """The skill a kept ``skill_read`` call that ran loaded or named; None for any other call."""
    named = named_in(tool)
    return find(skills, named) if named else None


__all__ = [
    "MARK_KEY", "SKILL_PARAM", "TOOL_NAME", "LastUse", "TurnLoads", "begin", "conversation_start", "current", "end",
    "find_named", "last_used_words", "last_uses", "last_uses_in", "loaded_from", "loaded_in", "mark", "marks_of",
    "named_in", "start_stamp", "turn_loads",
]
