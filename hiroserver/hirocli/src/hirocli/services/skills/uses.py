"""Which skills are in use (the harness plan, phase 1), over the skills' record (``domain/skill_uses.py``) and the
conversation's own rows, by the rules of ``loaded.py``.

- :func:`in_use`: the uses of a chat whose conversation is still going on;
- :func:`settle`: the others go quiet, ended by code at the start of the next reply or wake, before anything is shown;
- :func:`keep_start`: a conversation Hiro started was sent: the skill it follows is in use from its message on, and
  what it asks waits for an answer;
- :func:`keep_missed_starts`: the same, at start-up, for a message sent just before a stop that cut its record off.

Blocking: call these off the loop.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc

from ...domain import skill_uses
from ...domain.said import SAID_KEY, STARTED, in_history
from ...domain.skill_records import ABOUT_YOU
from ...domain.skill_uses import Quiet, SkillUse
from . import registry
from .loaded import conversation_starts, start_stamp

log = Logger.get("SKILLS")


def split(uses: Sequence[SkillUse], rows: Sequence[dict[str, Any]], now: datetime,
          quiet: timedelta) -> tuple[list[SkillUse], list[Quiet]]:
    """A chat's open ``uses`` as they stand at ``now``, from its ``rows`` (oldest first, reaching back to the first
    use's message): those whose conversation goes on, and those whose conversation went quiet, each with its last
    message. Pure."""
    if not uses:
        return [], []
    starts = conversation_starts(rows, now, quiet)
    where = {str(r.get("external_id") or ""): at for at, r in enumerate(rows)}
    on: list[SkillUse] = []
    gone: list[Quiet] = []
    for use in uses:
        at = where.get(use.read_at)
        if at is not None and at >= starts[-1]:
            on.append(use)
            continue
        if at is None:  # its message is gone, or isn't one Hiro's history holds
            gone.append(Quiet(use, use.began, use.read_at))
            continue
        # The last message of the conversation it was read in: the row before the next one starts
        last = rows[next(s for s in starts if s > at) - 1]
        gone.append(Quiet(use, str(last.get("created_at") or "") or use.began, str(last.get("external_id") or "")))
    return on, gone


def in_use(workspace_path: Path, channel_id: int, character_id: str, rows: Sequence[dict[str, Any]], now: datetime,
           quiet: timedelta) -> list[SkillUse]:
    """The uses going on in a chat with a character at ``now``, in the order the skills were read."""
    on, _gone = split(skill_uses.open_in(workspace_path, channel_id), rows, now, quiet)
    return [use for use in on if use.character_id == character_id]


def settle(workspace_path: Path, channel_id: int, rows: Sequence[dict[str, Any]], now: datetime,
           quiet: timedelta) -> None:
    """End the uses of a chat whose conversation went quiet. Never raises: a use that couldn't be ended isn't shown
    all the same (:func:`in_use`), and the next turn ends it."""
    try:
        _on, gone = split(skill_uses.open_in(workspace_path, channel_id), rows, now, quiet)
        if skill_uses.end_quiet(workspace_path, gone):
            log.info(f"Skills: {len(gone)} skill(s) no longer in use — their conversation went quiet",
                     skills=[q.use.skill for q in gone], chat_channel_id=channel_id)
    except Exception:
        log.error("❌ Skills: the skills of a conversation that went quiet couldn't be ended — the next turn ends them",
                  chat_channel_id=channel_id, exc_info=True)


def _message(workspace_path: Path, message_id: str) -> dict[str, Any] | None:
    """The kept message of a conversation Hiro started, with its chat, its person and its character; None when there
    is none, or it never left."""
    from ...domain.data_store import data_db_path

    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT m.channel_id, m.created_at, m.metadata, c.user_id, c.character_id FROM messages m "
                           "JOIN channels c ON c.id = m.channel_id WHERE m.external_id = ? AND m.sender_type != 'user'",
                           (message_id,)).fetchone()
    if row is None:
        return None
    meta = json.loads(row[2] or "{}")
    if not in_history(meta):
        return None
    return {"channel_id": int(row[0]), "at": str(row[1]), "metadata": meta, "user_id": int(row[3]),
            "character_id": str(row[4])}


def keep_start(workspace_path: Path, message_id: str, quiet: timedelta) -> None:
    """Keep what a conversation Hiro started did for the skills, from its message's own stamp: the uses of the
    conversation it replaces go quiet, the skill it follows is in use from it on, and what it asks waits for an
    answer, under that skill or About you. Repeatable. A skill switched off keeps nothing new."""
    from ...runtime.agent_graph.chat_history import read_rows
    from ..memory.windowed_ingest import ordered_turns

    message = _message(workspace_path, message_id)
    stamp = start_stamp(message) if message else None
    if message is None or stamp is None:
        return
    on = {s.id for s in registry.for_hiro(workspace_path)}
    skill = str(stamp.get("skill") or "")
    asked_for = skill or ABOUT_YOU
    channel_id = message["channel_id"]
    rows = ordered_turns(read_rows(workspace_path, channel_id, ""))
    # As it stood at the message itself: what was said after it is no part of the question
    at = next((i for i, r in enumerate(rows) if str(r.get("external_id") or "") == message_id), len(rows) - 1)
    before = [use for use in skill_uses.open_in(workspace_path, channel_id) if use.began < message["at"]]
    _on, gone = split(before, rows[:at + 1], parse_iso8601_utc(message["at"]), quiet)
    opened_one = skill_uses.write_start(
        workspace_path, user_id=message["user_id"], character_id=message["character_id"], channel_id=channel_id,
        message_id=message_id, at=message["at"], gone=gone, skill=skill if skill in on else "",
        asks=str(stamp.get("asks") or ""), asked_for=asked_for if asked_for in on else "")
    if opened_one:
        log.info(f"Skills: {skill} is in use in a conversation Hiro started", skill=skill, chat_channel_id=channel_id)


def keep_missed_starts(workspace_path: Path, quiet: timedelta) -> None:
    """At start-up, before any turn: each chat's latest conversation Hiro started, kept again (:func:`keep_start`). A
    message sent just before a stop had no use and no question kept (a fix); one kept already changes nothing."""
    from ...domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        found = conn.execute(
            "SELECT external_id FROM messages WHERE id IN (SELECT max(id) FROM messages WHERE sender_type != 'user' AND "
            f"json_valid(metadata) AND json_extract(metadata, '$.{SAID_KEY}.kind') = ? GROUP BY channel_id)",  # noqa: S608
            (STARTED.name,)).fetchall()
    for (message_id,) in found:
        try:
            keep_start(workspace_path, str(message_id), quiet)
        except Exception:  # one chat's: the others are looked at, and the core starts
            log.error("❌ Skills: what a conversation Hiro started did for a skill couldn't be kept",
                      msg_id=str(message_id), exc_info=True)


__all__ = ["in_use", "keep_missed_starts", "keep_start", "settle", "split"]
