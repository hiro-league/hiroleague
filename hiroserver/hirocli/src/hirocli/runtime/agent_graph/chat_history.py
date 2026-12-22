"""History from the chat (Ground B, phase 8): each turn reads its history from the conversation's kept messages.

Every message Hiro sends goes through the one way to speak (``runtime/speak.py``) and is kept in the chat, so the
chat holds everything Hiro told a person: his replies, a reminder, a check-in, an app's message in his name. A turn's
history is built from it:

1. The conversation's latest rows are read, off the loop; the person's messages that arrived after this turn's (they
   wait their own turn) are left out.
2. Memory's rule orders them into exchanges and leaves out what the house said and the messages Hiro never ran
   (``services/memory/windowed_ingest.ordered_turns``).
3. The latest exchanges whose messages fit the window setting (``chat.max_messages``) are kept. An exchange runs from
   a person's message to the next one; a message Hiro sent on his own (a reminder, an app's message) is an exchange of
   its own, and the newest exchange is always kept. With the skills on, the exchanges that loaded a skill of the
   conversation going on are kept too, however old, until the conversation ends (Mind B, phase 12).
4. Each row becomes the person's words or Hiro's. A message of Hiro's that wasn't a reply carries its kind's label and
   its time ("a reminder, Today 8:00 AM"); a wake's transcript adds where Hiro was going with a message he started
   (Mind B's stamp), a reply's history doesn't; a picture carries its description; a past turn's tools are one line
   each before its reply, and a tool its turn's end cut off reads :data:`history_repair.CUT_TOOL_RESULT`.
5. A skill the conversation going on loaded shows its whole text once, inside Hiro's message where it was loaded:
   the reply of the turn that read it, in place of that read's line, or the message of a conversation Hiro started
   with it. A skill read in a conversation that has ended shows nothing there: it is no longer loaded.

A wake (Mind B, phase 12) reads the same window and the same words as a transcript inside its one message, each line
with its day and time and who wrote it (:func:`transcript`), never as live turns.

Hiro's copy (the LangGraph checkpointer) holds only the turn in progress: it starts with this history and the new
message, holds the tool rounds while the turn runs, and is removed when the turn ends (``agent_manager``).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import dated_datetime, human_datetime, parse_iso8601_utc, utc_now
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from ...domain.said import label_of, said_of
from ...services.skills import loaded
from ...services.skills.registry import Skill
from . import history_repair

log = Logger.get("AGENT.HISTORY")

# The rows read for one turn's history: far more than any window holds, so the window, not the read, decides
_ROWS_READ = 400
# A past tool's result, as its line in the history shows it
_RESULT_CHARS = 160
# What a picture's description is kept under, on the person's message
PICTURES_KEY = "pictures"
# A tool call the end of its turn cut off, in the person's message's tool record
CUT = "cut"
# A loaded skill's text, where it was loaded, inside Hiro's message
_SKILL_TEXT_START = '[I read my skill "{name}" here. It stays with me for the rest of this conversation. Its text:]'
_SKILL_TEXT_END = "[The skill's text ends here.]"


def read_rows(workspace_path: Path, channel_id: int, current_id: str) -> list[dict[str, Any]]:
    """The conversation's latest rows before this turn, oldest first (blocking). A row whose marks can't be read is
    left out with a WARNING."""
    from ...domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        current = conn.execute("SELECT id FROM messages WHERE channel_id = ? AND external_id = ? AND sender_type = "
                               "'user' ORDER BY id DESC LIMIT 1", (channel_id, current_id)).fetchone()
        rows = conn.execute("SELECT id, external_id, sender_type, body, created_at, metadata FROM messages "
                            "WHERE channel_id = ? ORDER BY id DESC LIMIT ?", (channel_id, _ROWS_READ)).fetchall()
    before = int(current["id"]) if current is not None else None
    out: list[dict[str, Any]] = []
    for row in reversed(rows):
        if row["external_id"] == current_id:
            continue
        if before is not None and row["sender_type"] == "user" and int(row["id"]) > before:
            continue  # it waits its own turn
        values = dict(row)
        try:
            values["metadata"] = json.loads(values.get("metadata") or "{}")
        except ValueError:
            log.warning("⚠️ History: a message's marks can't be read — it is left out", row_id=row["id"])
            continue
        out.append(values)
    return out


def _is_user(row: dict[str, Any]) -> bool:
    return str(row.get("sender_type") or "") == "user"


def _exchanges(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The ordered rows, cut into exchanges: a person's message and what follows it; a message Hiro sent on his own
    starts one of its own."""
    out: list[list[dict[str, Any]]] = []
    for row in rows:
        if not out or _is_user(row) or label_of(row.get("metadata")):
            out.append([row])
        else:
            out[-1].append(row)
    return out


def _id(row: dict[str, Any]) -> str:
    return str(row.get("external_id") or "")


def window(rows: list[dict[str, Any]], limit: int, keep: Collection[str] = ()) -> list[dict[str, Any]]:
    """The latest whole exchanges whose messages fit in ``limit``; the newest exchange is always kept, and so is
    any exchange holding a message whose id is in ``keep`` (one that loaded a skill of the conversation going on),
    beyond the limit."""
    exchanges = _exchanges(rows)
    kept: set[int] = set()
    seen = 0
    for at in range(len(exchanges) - 1, -1, -1):
        if kept and seen + len(exchanges[at]) > limit:
            break
        kept.add(at)
        seen += len(exchanges[at])
    if keep:
        kept.update(at for at, exchange in enumerate(exchanges) if any(_id(row) in keep for row in exchange))
    return [row for at in sorted(kept) for row in exchanges[at]]


def _when(created_at: str) -> str:
    try:
        return human_datetime(parse_iso8601_utc(created_at), utc_now())
    except ValueError:
        return ""


def skill_text(skill: Skill) -> str:
    """A loaded skill's whole text as the history shows it, once, inside Hiro's message where it was loaded."""
    return "\n".join([_SKILL_TEXT_START.format(name=skill.name), skill.text, _SKILL_TEXT_END])


def _tool_lines(record: dict[str, Any], live: frozenset[str], loaded_here: Sequence[Skill] = (),
                skills: Sequence[Skill] = (), shown: bool = False) -> list[str]:
    """A past turn's tools, one short line each, from the tool record its person's message keeps. A live tool's
    result (Tool.agent_live: who is home) reads as out of date: the state may have changed since. A tool that says what
    later turns see of its call (a search its words, a page its title and address) shows that, never its answer.

    A read of a skill the turn loaded (``loaded_here``, its message's mark) has no short line: with ``shown`` (the
    conversation going on loaded it here) the skill's whole text takes its place, once; else it shows nothing, the
    conversation that loaded it having ended."""
    from .nodes.call_model_support import stale_note

    agent = record.get("agent") if isinstance(record.get("agent"), dict) else {}
    tools = agent.get("tools") if isinstance(agent.get("tools"), list) else []
    lines = []
    texts_left = list(loaded_here)
    for tool in tools:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        read = loaded.find_named(skills, tool) if loaded_here else None
        if read is not None and read in loaded_here:
            # A fix (Mind B, phase 12): a skill's text was cut to one 160-character line, so code added it again to
            # every turn. It sits whole here, where it was read, once.
            if shown and read in texts_left:
                lines.append(skill_text(read))
                texts_left.remove(read)
            continue
        if tool.get("status") == CUT:
            outcome = history_repair.CUT_TOOL_RESULT
        elif tool["name"] in live:
            outcome = stale_note(str(tool["name"]))
        elif tool.get("error"):
            outcome = f"failed: {str(tool['error'])[:_RESULT_CHARS]}"
        elif tool.get("later"):
            outcome = str(tool["later"])  # the tool's own short line for later turns (ToolAnswer)
        else:
            result = " ".join(str(tool.get("result") or "done").split())
            outcome = result if len(result) <= _RESULT_CHARS else f"{result[:_RESULT_CHARS]}…"
        lines.append(f"[I used {tool['name']}: {outcome}]")
    if shown:
        # A mark whose read the tool record no longer holds: the text still sits here, once
        lines += [skill_text(skill) for skill in texts_left]
    return lines


def _skills_marked(row: dict[str, Any], skills: Sequence[Skill]) -> list[Skill]:
    return loaded.loaded_in([row], skills) if skills else []


def _read_as(rows: list[dict[str, Any]], live: frozenset[str], *, skills: Sequence[Skill],
             current: Collection[str], reply: bool) -> list[tuple[dict[str, Any], str]]:
    """Each row with the words a turn reads for it: the person's words with their pictures; Hiro's with the texts of
    the skills loaded there, the tools of the turn it answers, and its kind's label. For a ``reply``'s history the
    label carries its time; for a wake's transcript, which gives every message its time on its own line, it carries
    where Hiro was going with a message he started."""
    out: list[tuple[dict[str, Any], str]] = []
    tools_of: dict[str, list[str]] = {}
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        body = str(row.get("body") or "")
        marked = _skills_marked(row, skills)
        if _is_user(row):
            pictures = [str(p) for p in meta.get(PICTURES_KEY) or [] if p]
            text = "\n".join([body, *(f"[A picture: {p}]" for p in pictures)]).strip()
            tools_of[_id(row)] = _tool_lines(meta, live, marked, skills, _id(row) in current)
            out.append((row, text or "(an empty message)"))
            continue
        # A conversation Hiro started with a skill: its text sits inside his message, while that conversation goes on
        texts = [skill_text(skill) for skill in marked] if _id(row) in current else []
        label = label_of(meta)
        if label:
            when = _when(str(row.get("created_at") or "")) if reply else ""
            # Mind B's stamp reaches the next wake: where Hiro was going with a message it started (its intent),
            # beside its label. Why it chose that moment is the owner's to read, on the wake's record. A fix (Mind B,
            # phase 15): a reply read the intent too, and asked the same question again when the person answered
            # something else; its label is "[I started this, <day and time>]".
            stamp = {} if reply else said_of(meta).get("stamp") or {}
            intent = str(stamp.get("intent") or "") if isinstance(stamp, dict) else ""
            body = f"[{label}{', ' + when if when else ''}{' — to: ' + intent if intent else ''}] {body}"
        lines = tools_of.pop(str(meta.get("in_reply_to") or ""), [])
        out.append((row, "\n".join([*texts, *lines, body])))
    return out


def to_messages(rows: list[dict[str, Any]], live: frozenset[str] = frozenset(), *, skills: Sequence[Skill] = (),
                current: Collection[str] = ()) -> list[AnyMessage]:
    """Each row as the person's words or Hiro's. ``skills``: the skills there are, whose texts show where the
    conversation going on loaded them; ``current``: the ids of that conversation's messages."""
    return [HumanMessage(content=text) if _is_user(row) else AIMessage(content=text)
            for row, text in _read_as(rows, live, skills=skills, current=current, reply=True)]


def _dated(row: dict[str, Any]) -> str:
    try:
        return dated_datetime(parse_iso8601_utc(str(row.get("created_at") or "")))
    except ValueError:
        return ""


def transcript(rows: list[dict[str, Any]], name: str, live: frozenset[str] = frozenset(), *,
               skills: Sequence[Skill] = (), current: Collection[str] = ()) -> list[str]:
    """The rows as a wake's prompt reads them (Mind B, phase 12): one line per message, oldest first, with its day
    and time and who wrote it ("you", or ``name``), and the words a reply's history gives it; a message's further
    lines (a loaded skill's text) sit indented under it. Pure."""
    lines: list[str] = []
    for row, text in _read_as(rows, live, skills=skills, current=current, reply=False):
        at = _dated(row)
        first, *rest = text.split("\n")
        head = f"- {at + ' · ' if at else ''}{name if _is_user(row) else 'you'}: {first}"
        lines.append("\n".join([head, *(f"  {line}" if line else "" for line in rest)]))
    return lines


@dataclass(frozen=True)
class GoingOn:
    """The skills there are, and of the conversation going on: its messages' ids (``current``), and those of its
    messages that loaded a skill (``keep``: their exchanges stay in the window)."""

    skills: list[Skill]
    current: frozenset[str]
    keep: frozenset[str]


def going_on(workspace_path: Path, rows: list[dict[str, Any]], quiet: timedelta, now: datetime) -> GoingOn:
    """The conversation going on at ``now`` in ``rows`` (oldest first), with the skills it loaded (blocking: the
    skills are files)."""
    from ...services.skills import registry

    skills = registry.load(workspace_path)
    now_on = rows[loaded.conversation_start(rows, now, quiet):]
    return GoingOn(skills=skills, current=frozenset(_id(row) for row in now_on),
                   keep=frozenset(_id(row) for row in now_on if _skills_marked(row, skills)))


def history(workspace_path: Path, channel_id: int, current_id: str, limit: int,
            live: frozenset[str] = frozenset(), *, quiet: timedelta | None = None) -> list[AnyMessage]:
    """The turn's history, from the chat (blocking). ``live``: the tools whose past results read as out of date;
    ``quiet``: memory's quiet gap, with the skills on (None: off), so the skills the conversation going on loaded
    show their texts where they were read, and their exchanges stay however old."""
    from ...services.memory.windowed_ingest import ordered_turns

    rows = ordered_turns(read_rows(workspace_path, channel_id, current_id))
    if quiet is None:
        return to_messages(window(rows, limit), live)
    on = going_on(workspace_path, rows, quiet, utc_now())
    return to_messages(window(rows, limit, on.keep), live, skills=on.skills, current=on.current)


def record_cut_tools(workspace_path: Path, message_id: str, calls: list[dict[str, Any]]) -> None:
    """Add the tool calls a turn's end cut off to its person's message's tool record (blocking): the next turn's
    history shows each as stopped before its result came back."""
    from ...domain.data_store import data_db_path, ensure_data_db

    if not calls:
        return
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute("SELECT id, metadata FROM messages WHERE external_id = ? AND sender_type = 'user' "
                           "ORDER BY id DESC LIMIT 1", (message_id,)).fetchone()
        if row is None:
            return
        meta = json.loads(row[1] or "{}")
        agent = meta.setdefault("agent", {}) if isinstance(meta.get("agent", {}), dict) else {}
        tools = agent.setdefault("tools", []) if isinstance(agent.get("tools", []), list) else []
        known = {str(t.get("id")) for t in tools if isinstance(t, dict)}
        tools.extend({"id": c["id"], "name": c["name"], "status": CUT} for c in calls if c["id"] not in known)
        conn.execute("UPDATE messages SET metadata = ? WHERE id = ?", (json.dumps(meta), row[0]))
        conn.commit()
