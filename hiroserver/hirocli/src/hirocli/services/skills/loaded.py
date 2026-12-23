"""The skills in use in a conversation (Hiro Row 1 - Mind B; the harness plan, phase 1): the rules, all pure, and a
running turn's own set.

A skill Hiro reads with ``skill_read`` in a reply, or names in a conversation Hiro starts, is in use: its text sits
once, at the message where it was read (``runtime/agent_graph/chat_history.py`` shows it there), until Hiro leaves it
with ``skill_leave`` or its conversation goes quiet. Only Hiro takes a skill up or leaves it; code ends a use only
when its conversation is over. The uses are kept in ``domain/skill_uses.py``; ``uses.py`` reads and ends them.

**A conversation** is a chat's messages from one quiet gap to the next (memory's own gap,
``memory.extraction.session_gap_minutes``), whoever writes first (:func:`conversation_starts`):

- the silence after a message Hiro started a conversation with doesn't end it, since the answer may come days later;
  that conversation is over when Hiro starts another and the first was never answered;
- a message Hiro starts a conversation with joins one the person has written in that is still going;
- a reminder or an app's message starts no conversation.

**A running turn** keeps its conversation's set in :class:`TurnLoads`, one per turn (the turn's scope sets it,
``runtime/agent_graph/turn_scope.py``): the turn's context hands in the skills in use before the turn, ``skill_read``
adds each skill it reads and ``skill_leave`` takes out each one it leaves. A reply's end writes them down
(``runtime/agent_manager.py``); a wake's are never written, since a skill only read there opens no use.

**Last used:** a skill's latest use with a person, across their conversations with the character, for the skills list
(:func:`last_used_words`).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from hiro_commons.timestamps import parse_iso8601_utc

from ...domain.person_memory import short_day
from ...domain.said import STARTED, said_of
from ...domain.skill_uses import Leave, SkillUse
from .registry import Skill, find

# The two tools that take a skill up and leave it, and their input that names the skill
TOOL_NAME = "skill_read"
LEAVE_TOOL_NAME = "skill_leave"
# The tool that reads what isn't in front of Hiro: a fact outside its skill, the earlier part of the conversation
LOOK_UP_NAME = "look_up"
SKILL_PARAM = "skill"

_RAN = "completed"
# A skill's last use, as the skills list says it
_IN_A_REPLY = "in a reply"
_IN_A_START = "in a conversation you started"
_NOT_YET = "not yet"


# -- a message's own marks ----------------------------------------------------------------------------------------------


def start_stamp(row: dict[str, Any]) -> dict[str, Any] | None:
    """The stamp of a conversation Hiro started, when this row is one; else None."""
    meta = row.get("metadata")
    said = said_of(meta if isinstance(meta, dict) else {})
    if said.get("kind") != STARTED.name:
        return None
    stamp = said.get("stamp")
    return stamp if isinstance(stamp, dict) else {}


def named_in(tool: Any, tool_name: str = TOOL_NAME) -> str:
    """The skill a kept ``skill_read`` (or ``skill_leave``) call that ran asked for, as the model named it; "" for
    another tool's call, a call that didn't run (refused, failed, cut off), or one whose kept args were cut short."""
    if not isinstance(tool, dict) or tool.get("name") != tool_name or tool.get("status", _RAN) != _RAN:
        return ""
    try:
        args = json.loads(tool.get("args") or "{}")
    except ValueError:  # the kept args were cut short
        return ""
    return str(args.get(SKILL_PARAM) or "").strip() if isinstance(args, dict) else ""


def find_named(skills: Sequence[Skill], tool: Any) -> Skill | None:
    """The skill a kept ``skill_read`` call that ran named; None for any other call."""
    named = named_in(tool)
    return find(skills, named) if named else None


# -- the conversation going on ------------------------------------------------------------------------------------------


def _at(row: dict[str, Any]) -> datetime | None:
    try:
        return parse_iso8601_utc(str(row.get("created_at") or ""))
    except ValueError:
        return None


def conversation_starts(rows: Sequence[dict[str, Any]], now: datetime, quiet: timedelta) -> list[int]:
    """Where each conversation in ``rows`` (oldest first) starts, by index: the last is the one going on at ``now``,
    ``len(rows)`` when the last conversation there has gone quiet since. [0] with no rows. Pure."""
    starts = [0]
    last: datetime | None = None
    written = False  # the person has written in this conversation, with no long silence since
    awaiting = False  # a message Hiro started it with has had no answer yet: silence doesn't end it
    for at, row in enumerate(rows):
        when = _at(row)
        silent = last is not None and when is not None and when - last > quiet
        if silent:
            written = False
        if start_stamp(row) is not None:
            if at and not written:
                starts.append(at)
            awaiting = True
        else:
            if silent and not awaiting:
                starts.append(at)
            if str(row.get("sender_type") or "") == "user":
                written, awaiting = True, False
        if when is not None:
            last = when if last is None else max(last, when)
    if last is not None and now - last > quiet and not awaiting:
        starts.append(len(rows))
    return starts


def conversation_start(rows: Sequence[dict[str, Any]], now: datetime, quiet: timedelta) -> int:
    """Where the conversation going on at ``now`` starts in ``rows`` (oldest first): the index of its first row,
    ``len(rows)`` when the conversation has gone quiet since the last one."""
    return conversation_starts(rows, now, quiet)[-1]


# -- a running turn -----------------------------------------------------------------------------------------------------


@dataclass
class TurnLoads:
    """The skills of a running turn's conversation: those in use ``before`` the turn (its context hands them in),
    those the turn reads (``read``, by id, in order) and those it leaves (``left``, with why and where each stopped).
    ``wake``: the turn is a wake, where a skill is read for the message it may write and never left.

    Beside them, what a look up reads by (``tools/look_up.py``): the character the turn talks as (``character_id``),
    the messages of this conversation its history left out (``earlier``, oldest first: the chat's rows, set as the
    history is read), and whether the turn offers the look up at all (``looks_up``: the owner can switch it off)."""

    wake: bool = False
    character_id: str = ""
    earlier: list[dict[str, Any]] = field(default_factory=list)
    looks_up: bool = False
    before: set[str] = field(default_factory=set)
    read: list[str] = field(default_factory=list)
    left: dict[str, Leave] = field(default_factory=dict)

    def has(self, skill_id: str) -> bool:
        """Whether the skill is in use now, in this turn."""
        return (skill_id in self.before or skill_id in self.read) and skill_id not in self.left

    def add(self, skill_id: str) -> None:
        """The turn read a skill. One read again in the turn that left it stays in use, as if never left."""
        self.left.pop(skill_id, None)
        if not self.has(skill_id):
            self.read.append(skill_id)

    def leave(self, skill_id: str, leave: Leave) -> None:
        if self.has(skill_id):
            self.left[skill_id] = leave


_TURN: ContextVar[TurnLoads | None] = ContextVar("hiro_turn_skills", default=None)


def begin(loads: TurnLoads) -> Token[TurnLoads | None]:
    """From here, the turn's context and the skills' tools share ``loads``; hand the token to :func:`end`."""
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


# -- last used ----------------------------------------------------------------------------------------------------------


def last_used_words(use: SkillUse | None, today: date) -> str:
    """A skill's last use as the skills list says it, in the house's time: "Dec 10, in a reply", "Dec 4, in a
    conversation you started", or "not yet". Pure."""
    if use is None:
        return _NOT_YET
    return f"{day_words(use.began, today)}, {_IN_A_START if use.by_hiro else _IN_A_REPLY}"


def day_words(at: str, today: date) -> str:
    """The day of a kept time as the house means it ("Dec 20"); "" when it can't be read. Pure."""
    try:
        return short_day(parse_iso8601_utc(at).astimezone().date().isoformat(), today)
    except ValueError:
        return ""


__all__ = [
    "LEAVE_TOOL_NAME", "LOOK_UP_NAME", "SKILL_PARAM", "TOOL_NAME", "TurnLoads", "begin", "conversation_start", "conversation_starts",
    "current", "day_words", "end", "find_named", "last_used_words", "named_in", "start_stamp", "turn_loads",
]
