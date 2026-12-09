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
   its own, and the newest exchange is always kept.
4. Each row becomes the person's words or Hiro's. A message of Hiro's that wasn't a reply carries its kind's label and
   its time ("a reminder, Today 8:00 AM"), and Mind B's stamp its reason; a picture carries its description; a past turn's tools are one line each
   before its reply, and a tool its turn's end cut off reads :data:`history_repair.CUT_TOOL_RESULT`.

Hiro's copy (the LangGraph checkpointer) holds only the turn in progress: it starts with this history and the new
message, holds the tool rounds while the turn runs, and is removed when the turn ends (``agent_manager``).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_now
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from ...domain.said import label_of, said_of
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


def window(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """The latest whole exchanges whose messages fit in ``limit``; the newest exchange is always kept."""
    exchanges = _exchanges(rows)
    kept: list[list[dict[str, Any]]] = []
    seen = 0
    for exchange in reversed(exchanges):
        if kept and seen + len(exchange) > limit:
            break
        kept.append(exchange)
        seen += len(exchange)
    return [row for exchange in reversed(kept) for row in exchange]


def _when(created_at: str) -> str:
    try:
        return human_datetime(parse_iso8601_utc(created_at), utc_now())
    except ValueError:
        return ""


def _tool_lines(record: dict[str, Any], live: frozenset[str]) -> list[str]:
    """A past turn's tools, one short line each, from the tool record its person's message keeps. A live tool's
    result (Tool.agent_live: who is home) reads as out of date: the state may have changed since."""
    from .nodes.call_model_support import stale_note

    agent = record.get("agent") if isinstance(record.get("agent"), dict) else {}
    tools = agent.get("tools") if isinstance(agent.get("tools"), list) else []
    lines = []
    for tool in tools:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        if tool.get("status") == CUT:
            outcome = history_repair.CUT_TOOL_RESULT
        elif tool["name"] in live:
            outcome = stale_note(str(tool["name"]))
        elif tool.get("error"):
            outcome = f"failed: {str(tool['error'])[:_RESULT_CHARS]}"
        else:
            result = " ".join(str(tool.get("result") or "done").split())
            outcome = result if len(result) <= _RESULT_CHARS else f"{result[:_RESULT_CHARS]}…"
        lines.append(f"[I used {tool['name']}: {outcome}]")
    return lines


def to_messages(rows: list[dict[str, Any]], live: frozenset[str] = frozenset()) -> list[AnyMessage]:
    """Each row as the person's words or Hiro's."""
    out: list[AnyMessage] = []
    tools_of: dict[str, list[str]] = {}
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        body = str(row.get("body") or "")
        if _is_user(row):
            pictures = [str(p) for p in meta.get(PICTURES_KEY) or [] if p]
            text = "\n".join([body, *(f"[A picture: {p}]" for p in pictures)]).strip()
            tools_of[str(row.get("external_id") or "")] = _tool_lines(meta, live)
            out.append(HumanMessage(content=text or "(an empty message)"))
            continue
        label = label_of(meta)
        if label:
            when = _when(str(row.get("created_at") or ""))
            # Mind B's stamp reaches the turn that answers, and the next wake: where Hiro was going with a message
            # it started (its intent), beside its label. Why it chose that moment is the owner's to read, on the
            # wake's record: a fix, the turn was shown that instead.
            stamp = said_of(meta).get("stamp") or {}
            intent = str(stamp.get("intent") or "") if isinstance(stamp, dict) else ""
            body = f"[{label}{', ' + when if when else ''}{' — to: ' + intent if intent else ''}] {body}"
        lines = tools_of.pop(str(meta.get("in_reply_to") or ""), [])
        out.append(AIMessage(content="\n".join([*lines, body])))
    return out


def history(workspace_path: Path, channel_id: int, current_id: str, limit: int,
            live: frozenset[str] = frozenset()) -> list[AnyMessage]:
    """The turn's history, from the chat (blocking). ``live``: the tools whose past results read as out of date."""
    from ...services.memory.windowed_ingest import ordered_turns

    rows = window(ordered_turns(read_rows(workspace_path, channel_id, current_id)), limit)
    return to_messages(rows, live)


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
