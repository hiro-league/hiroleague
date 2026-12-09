"""The skill a conversation has in use (Hiro Row 1 - Mind B), read from the chat.

A skill Hiro takes up stays in use through the conversation: its text is loaded in every turn until Hiro puts it
down, takes up another, or the conversation goes quiet. Nothing new is kept for it: the conversation keeps which
skill is in use in what it already holds, the tool record each turn leaves on its person's message (Ground B, phase
8: every turn reads its history from the chat). So ``skill_read`` writes nothing, and a conversation is one person's
with one character, which is what the skill in use is kept for.

The rule, in code (:func:`in_use_from`), reading the conversation from its newest message back:

- a silence longer than the quiet gap ends the conversation as far as a skill goes: nothing before it counts;
- the newest ``skill_read`` that ran is the answer: the skill it named, or none when it named no skill (Hiro put the
  skill down);
- a call that didn't run (refused, failed, cut off) or named no known skill changes nothing;
- a conversation Hiro started (a message with the stamp of a start) puts the skill its stamp names in use, or none
  when it followed no skill, and the silence that follows it doesn't end the conversation: the person's answer,
  whenever it comes, is still the conversation Hiro started.

The quiet gap is memory's own (``memory.extraction.session_gap_minutes``): the silence after which memory takes a
conversation as a finished session.

Pure: the rows and the skills are handed in.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from hiro_commons.timestamps import parse_iso8601_utc

from ...domain.said import STARTED, said_of
from .registry import Skill, find

# The one tool Mind B gives Hiro, and its input: the skill to read, or none to put the skill in use down
TOOL_NAME = "skill_read"
SKILL_PARAM = "skill"

_RAN = "completed"
_NOT_A_CALL = object()


def _named(tool: Any) -> Any:
    """What a kept tool call asked ``skill_read`` for: the skill's name, "" for none, or :data:`_NOT_A_CALL` for
    another tool's call or one that didn't run."""
    if not isinstance(tool, dict) or tool.get("name") != TOOL_NAME or tool.get("status", _RAN) != _RAN:
        return _NOT_A_CALL
    try:
        args = json.loads(tool.get("args") or "{}")
    except ValueError:  # the kept args were cut short: a skill's name never is, so this was no call to read
        return _NOT_A_CALL
    return str(args.get(SKILL_PARAM) or "").strip() if isinstance(args, dict) else _NOT_A_CALL


def _calls(row: dict[str, Any]) -> list[Any]:
    """The tool calls a person's message keeps from its turn, in the order they ran."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    agent = meta.get("agent") if isinstance(meta.get("agent"), dict) else {}
    tools = agent.get("tools")
    return tools if isinstance(tools, list) else []


def start_stamp(row: dict[str, Any]) -> dict[str, Any] | None:
    """The stamp of a conversation Hiro started, when this row is one; else None."""
    said = said_of(row.get("metadata") if isinstance(row.get("metadata"), dict) else None)
    if said.get("kind") != STARTED.name:
        return None
    stamp = said.get("stamp")
    return stamp if isinstance(stamp, dict) else {}


def _at(row: dict[str, Any]) -> datetime | None:
    try:
        return parse_iso8601_utc(str(row.get("created_at") or ""))
    except ValueError:
        return None


def in_use_from(rows: Sequence[dict[str, Any]], skills: Sequence[Skill], now: datetime,
                quiet: timedelta) -> Skill | None:
    """The skill in use in a conversation, from its rows before this turn (oldest first), or None."""
    later = now
    for row in reversed(rows):
        at = _at(row)
        stamp = start_stamp(row)
        if stamp is not None:
            # Hiro started the conversation here: the skill he followed, and nothing before it counts
            return find(skills, str(stamp.get("skill") or "")) if stamp.get("skill") else None
        if at is not None:
            if later - at > quiet:
                return None  # the conversation went quiet here: a skill taken up before it was put down by the silence
            later = at
        for tool in reversed(_calls(row)):
            named = _named(tool)
            if named is _NOT_A_CALL:
                continue
            if not named:
                return None  # Hiro put the skill down
            skill = find(skills, named)
            if skill is not None:
                return skill
    return None
