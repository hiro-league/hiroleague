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
   its own, and the newest exchange is always kept. While the person keeps writing, a reply's history keeps its first
   message and grows to twice the setting before it is cut back (:func:`growing_window`), so the model
   can reuse the conversation it was sent a moment ago. Memory's search reads the same history.
   While a skill is in use, every exchange from the one where the first of them was read is kept too, however old (the
   harness plan, phase 1), and the read reaches back to it.
4. Each row becomes the person's words or Hiro's. A message of Hiro's that wasn't a reply carries its kind's label and
   its time ("a reminder, Today 8:00 AM"); a wake's transcript adds where Hiro was going with a message he started
   (Mind B's stamp), a reply's history doesn't; a picture carries its description; a past turn's tools are one line
   each before its reply, and a tool its turn's end cut off reads :data:`history_repair.CUT_TOOL_RESULT`.
   The message one replies to, and an emoji on one, are a note above or under its words
   (``domain/message_marks.py``); a message Hiro answered with an emoji alone is a whole exchange.
5. A skill in use (``services/skills/loaded.py``) shows its whole text once, inside Hiro's message where it was read:
   the reply of the turn that read it, in place of that read's line, or the message of a conversation Hiro started
   with it. Any other read of a skill shows nothing: Hiro left it since, its conversation went quiet, or it is switched
   off. A skill Hiro left keeps the one line of that call, so the conversation says it was left.

When the window leaves out the first messages of the conversation going on, the turn is told how many and when it began
(``context_assembly.left_out_line``), and they are what ``look_up`` can read (:func:`left_out`, :func:`earlier_words`).
Never those of a conversation that ended.

A wake (Mind B, phase 12) reads the setting's window and the same words as a transcript inside its one message, each
line with its day and time and who wrote it (:func:`transcript`), never as live turns.

Hiro's copy (the LangGraph checkpointer) holds only the turn in progress: it starts with this history and the new
message, holds the tool rounds while the turn runs, and is removed when the turn ends (``agent_manager``).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import dated_datetime, human_datetime, parse_iso8601_utc, utc_now
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from ...domain.message_marks import BY_HIRO, BY_PERSON, emojis_in, reply_to_in
from ...domain.said import label_of, said_of
from ...domain.skill_uses import SkillUse
from ...services.skills import loaded
from ...services.skills.look_up import Said
from ...services.skills.registry import Skill, find
from . import history_repair
from .cache_marks import CHAT_KEPT_FOR

log = Logger.get("AGENT.HISTORY")

# The rows read for one turn's history: far more than any window holds, so the window, not the read, decides. A skill
# in use since longer reaches further back, to where it was read
_ROWS_READ = 400
# How far a reply's history grows while the person keeps writing, in times the window setting (25 grows to 50)
_GROWS_TO = 2
# A past tool's result, as its line in the history shows it
_RESULT_CHARS = 160
# What a picture's description is kept under, on the person's message
PICTURES_KEY = "pictures"
# A tool call the end of its turn cut off, in the person's message's tool record
CUT = "cut"
# The text of a skill in use, where it was read, inside Hiro's message
_SKILL_TEXT_START = '[I read my skill "{name}" here. It stays with me until I leave it. Its text:]'
_SKILL_TEXT_END = "[The skill's text ends here.]"


def read_rows(workspace_path: Path, channel_id: int, current_id: str, most: int | None = None) -> list[dict[str, Any]]:
    """The conversation's latest rows (``most``, or those a history needs) before this turn, oldest first, back at least
    to where the first skill in use was read (blocking). A row whose marks can't be read is left out with a WARNING."""
    from ...domain.data_store import data_db_path, ensure_data_db

    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        current = conn.execute("SELECT id FROM messages WHERE channel_id = ? AND external_id = ? AND sender_type = "
                               "'user' ORDER BY id DESC LIMIT 1", (channel_id, current_id)).fetchone()
        rows = conn.execute("SELECT id, external_id, sender_type, body, created_at, metadata FROM messages "
                            "WHERE channel_id = ? ORDER BY id DESC LIMIT ?", (channel_id, most or _ROWS_READ)).fetchall()
        first = conn.execute("SELECT min(m.id) FROM skill_uses u JOIN messages m ON m.external_id = u.read_at "
                             "WHERE u.channel_id = ? AND u.ended = ''", (channel_id,)).fetchone()[0]
        if first is not None and rows and first < rows[-1]["id"]:
            rows += conn.execute("SELECT id, external_id, sender_type, body, created_at, metadata FROM messages "
                                 "WHERE channel_id = ? AND id >= ? AND id < ? ORDER BY id DESC",
                                 (channel_id, first, rows[-1]["id"])).fetchall()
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
    any exchange holding a message whose id is in ``keep`` (those since the first skill in use was read), beyond the
    limit."""
    exchanges = _exchanges(rows)
    return _rows_from(exchanges, _latest(exchanges, limit), keep)


def _latest(exchanges: list[list[dict[str, Any]]], limit: int) -> int:
    """Where the latest whole exchanges whose messages fit in ``limit`` start; the newest always fits."""
    first = max(len(exchanges) - 1, 0)
    seen = sum(len(exchange) for exchange in exchanges[first:])
    while first > 0 and seen + len(exchanges[first - 1]) <= limit:
        first -= 1
        seen += len(exchanges[first])
    return first


def _rows_from(exchanges: list[list[dict[str, Any]]], first: int, keep: Collection[str]) -> list[dict[str, Any]]:
    """The rows of the exchanges from ``first`` on, and of any before it holding a message whose id is in ``keep``."""
    return [row for at, exchange in enumerate(exchanges)
            if at >= first or (keep and any(_id(row) in keep for row in exchange)) for row in exchange]


def _written(row: dict[str, Any]) -> datetime | None:
    try:
        return parse_iso8601_utc(str(row.get("created_at") or ""))
    except ValueError:
        return None


def growing_window(rows: list[dict[str, Any]], limit: int, asked: datetime,
                   keep: Collection[str] = ()) -> list[dict[str, Any]]:
    """A reply's history for the person's message written at ``asked``: :func:`window` after a pause of more than
    :data:`CHAT_KEPT_FOR` since their message before it; with no such pause, from the same first message as that turn's,
    until it would hold more than twice ``limit``, when it is cut back to :func:`window`. Pure.

    Nothing is stored: where each of the person's earlier turns started is worked out again from the messages' times, so
    every turn of a conversation agrees on it. The pause is counted from message to message, since Claude's time starts
    at a call, and what Hiro sends on his own makes none."""
    exchanges = _exchanges(rows)
    first, last = 0, None
    turns = [(at, _written(exchange[0])) for at, exchange in enumerate(exchanges) if _is_user(exchange[0])]
    for at, written in [*turns, (len(exchanges), asked)]:
        paused = last is None or written is None or written - last > CHAT_KEPT_FOR
        if paused or sum(len(exchange) for exchange in exchanges[first:at]) > _GROWS_TO * limit:
            first = _latest(exchanges[:at], limit)
        last = written
    return _rows_from(exchanges, first, keep)


def _when(created_at: str) -> str:
    try:
        return human_datetime(parse_iso8601_utc(created_at), utc_now())
    except ValueError:
        return ""


def skill_text(skill: Skill) -> str:
    """The whole text of a skill in use as the history shows it, once, inside Hiro's message where it was read."""
    return "\n".join([_SKILL_TEXT_START.format(name=skill.name), skill.text, _SKILL_TEXT_END])


def _tool_lines(record: dict[str, Any], live: frozenset[str], read_here: Sequence[Skill] = (),
                skills: Sequence[Skill] = ()) -> list[str]:
    """A past turn's tools, one short line each, from the tool record its person's message keeps. A live tool's
    result (Tool.agent_live: who is home) reads as out of date: the state may have changed since. A tool that says what
    later turns see of its call (a search its words, a page its title and address) shows that, never its answer.

    A read of a skill has no short line: the first of one in use since this turn (``read_here``) gives the skill's
    whole text, once, and any other shows nothing. A leave keeps its line while its skill is one Hiro has (``skills``):
    a skill switched off is named nowhere."""
    from .nodes.call_model_support import stale_note

    agent = record.get("agent") if isinstance(record.get("agent"), dict) else {}
    tools = agent.get("tools") if isinstance(agent.get("tools"), list) else []
    lines = []
    texts_left = list(read_here)
    for tool in tools:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        if tool["name"] == loaded.TOOL_NAME:
            # A fix (Mind B, phase 12): a skill's text was cut to one 160-character line, so code added it again to
            # every turn. It sits whole here, where it was read, once.
            read = loaded.find_named(texts_left, tool)
            if read is not None:
                lines.append(skill_text(read))
                texts_left.remove(read)
            continue
        if tool["name"] == loaded.LEAVE_TOOL_NAME and find(skills, loaded.named_in(tool, loaded.LEAVE_TOOL_NAME)) is None:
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
    # A use whose read the tool record no longer holds: the text still sits here, once
    return lines + [skill_text(skill) for skill in texts_left]


def person_words(row: dict[str, Any]) -> str:
    """What a person's message says, its pictures by their descriptions. Pure."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    pictures = [str(p) for p in meta.get(PICTURES_KEY) or [] if p]
    text = "\n".join([str(row.get("body") or ""), *(f"[A picture: {p}]" for p in pictures)]).strip()
    return text or "(an empty message)"


def reply_note(metadata: Mapping[str, Any] | None, *, by_hiro: bool) -> list[str]:
    """The line above a message that replies to an earlier one, ``by_hiro`` or by the person; none for one that doesn't,
    or whose message had no words to show. Pure."""
    to = reply_to_in(metadata)
    if to is None or not to["words"]:
        return []
    his = to["by"] == BY_HIRO
    whose = ("your own" if his else "their") if by_hiro else ("your" if his else "their own")
    return [f'[In reply to {whose} message: "{to["words"]}"]']


def _read_as(rows: list[dict[str, Any]], live: frozenset[str], *, skills: "SkillsShown", reply: bool,
             name: str = "") -> list[tuple[dict[str, Any], str]]:
    """Each row with the words a turn reads for it: the person's words with their pictures; Hiro's with the texts of
    the skills in use read there, the tools of the turn it answers, and its kind's label; both with the message they
    reply to and the other's emoji. For a ``reply``'s history the label carries its time; for a wake's transcript, which
    gives every message its time on its own line, it carries where Hiro was going with a message he started. ``name``:
    what Hiro calls the person."""
    out: list[tuple[dict[str, Any], str]] = []
    tools_of: dict[str, list[str]] = {}
    answered = {str((row.get("metadata") or {}).get("in_reply_to") or "") for row in rows if not _is_user(row)}
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        body = str(row.get("body") or "")
        if _is_user(row):
            used = _tool_lines(meta, live, skills.read_at.get(_id(row), ()), skills.skills)
            emoji = emojis_in(meta).get(BY_HIRO)
            out.append((row, "\n".join([*reply_note(meta, by_hiro=False), person_words(row),
                                        *([f"[You reacted with {emoji}]"] if emoji else [])])))
            if used and emoji and _id(row) not in answered:
                # Answered with the emoji alone: what that turn did has no reply to sit in, so it is a line of Hiro's
                out.append(({**row, "sender_type": "agent", "metadata": {}}, "\n".join(used)))
            else:
                tools_of[_id(row)] = used
            continue
        # A conversation Hiro started with a skill: its text sits inside that message while the skill is in use
        texts = [skill_text(skill) for skill in skills.read_at.get(_id(row), ())]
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
        emoji = emojis_in(meta).get(BY_PERSON)
        out.append((row, "\n".join([*texts, *lines, *reply_note(meta, by_hiro=True), body,
                                    *([f"[{name or 'The person'} reacted with {emoji}]"] if emoji else [])])))
    return out


def to_messages(rows: list[dict[str, Any]], live: frozenset[str] = frozenset(),
                skills: "SkillsShown | None" = None, name: str = "") -> list[AnyMessage]:
    """Each row as the person's words or Hiro's; ``skills``: the skills in use, whose texts show where each was
    read; ``name``: what Hiro calls the person."""
    return [HumanMessage(content=text) if _is_user(row) else AIMessage(content=text)
            for row, text in _read_as(rows, live, skills=skills or SkillsShown(), reply=True, name=name)]


def _dated(row: dict[str, Any]) -> str:
    try:
        return dated_datetime(parse_iso8601_utc(str(row.get("created_at") or "")))
    except ValueError:
        return ""


def transcript(rows: list[dict[str, Any]], name: str, live: frozenset[str] = frozenset(),
               skills: "SkillsShown | None" = None) -> list[str]:
    """The rows as a wake's prompt reads them (Mind B, phase 12): one line per message, oldest first, with its day
    and time and who wrote it ("you", or ``name``), and the words a reply's history gives it; a message's further
    lines (the text of a skill in use) sit indented under it. Pure."""
    lines: list[str] = []
    for row, text in _read_as(rows, live, skills=skills or SkillsShown(), reply=False, name=name):
        at = _dated(row)
        first, *rest = text.split("\n")
        head = f"- {at + ' · ' if at else ''}{name if _is_user(row) else 'you'}: {first}"
        lines.append("\n".join([head, *(f"  {line}" if line else "" for line in rest)]))
    return lines


@dataclass(frozen=True)
class SkillsShown:
    """The skills a turn's history shows: those Hiro has (``skills``), those in use by the id of the message where each
    was read (``read_at``), and the ids of the messages kept in the window for them (``keep``: every one since the
    first was read)."""

    skills: list[Skill] = field(default_factory=list)
    read_at: dict[str, list[Skill]] = field(default_factory=dict)
    keep: frozenset[str] = frozenset()


def skills_shown(rows: list[dict[str, Any]], uses: Sequence[SkillUse], skills: list[Skill]) -> SkillsShown:
    """What the history in ``rows`` (oldest first) shows of the skills Hiro has, with the ``uses`` going on. A use of a
    skill Hiro no longer has shows nothing. Pure."""
    by_id = {s.id: s for s in skills}
    read_at: dict[str, list[Skill]] = {}
    for use in uses:
        if use.skill in by_id:
            read_at.setdefault(use.read_at, []).append(by_id[use.skill])
    first = next((at for at, row in enumerate(rows) if _id(row) in read_at), len(rows))
    return SkillsShown(skills=skills, read_at=read_at, keep=frozenset(_id(row) for row in rows[first:]))


def with_skills(workspace_path: Path, channel_id: int, character_id: str, rows: list[dict[str, Any]],
                quiet: timedelta, now: datetime) -> SkillsShown:
    """The skills in use in the conversation going on at ``now``, as its history shows them (blocking). A turn starts
    here: the uses of a conversation that went quiet are ended first, before anything is shown."""
    from ...services.skills import registry, uses

    uses.settle(workspace_path, channel_id, rows, now, quiet)
    return skills_shown(rows, uses.in_use(workspace_path, channel_id, character_id, rows, now, quiet),
                        registry.for_hiro(workspace_path))


def _asked_at(workspace_path: Path, channel_id: int, current_id: str) -> datetime:
    """When the turn's message was written (blocking); now, for one the chat doesn't hold."""
    from ...domain.data_store import data_db_path

    with opened(str(data_db_path(workspace_path))) as conn:
        found = conn.execute("SELECT created_at FROM messages WHERE channel_id = ? AND external_id = ? AND "
                             "sender_type = 'user' ORDER BY id DESC LIMIT 1", (channel_id, current_id)).fetchone()
    return (_written({"created_at": found[0]}) if found else None) or utc_now()


def history(workspace_path: Path, channel_id: int, current_id: str, limit: int,
            live: frozenset[str] = frozenset(), *, character_id: str = "", quiet: timedelta | None = None,
            skills_on: bool = True, turn: loaded.TurnLoads | None = None, name: str = "") -> list[AnyMessage]:
    """The turn's history, from the chat, oldest first (blocking). ``live``: the tools whose past results read as out of date;
    ``quiet``: memory's quiet gap, which tells one conversation from the next. With it and the skills on, the skills in
    use in the conversation going on show their texts where they were read, and every exchange since stays. ``turn``:
    the running turn, handed the messages of this conversation the history leaves out. ``name``: what Hiro calls the
    person."""
    from ...services.memory.windowed_ingest import ordered_turns

    now = utc_now()
    read = read_rows(workspace_path, channel_id, current_id)
    rows = ordered_turns(read)
    shown = (with_skills(workspace_path, channel_id, character_id, rows, quiet, now) if quiet is not None and skills_on
             else SkillsShown())
    kept = growing_window(rows, limit, _asked_at(workspace_path, channel_id, current_id), shown.keep)
    if turn is not None and quiet is not None:
        turn.earlier = left_out(workspace_path, channel_id, current_id, read, kept, now, quiet)
    return to_messages(kept, live, shown, name)


def left_out(workspace_path: Path, channel_id: int, current_id: str, read: list[dict[str, Any]],
             kept: list[dict[str, Any]], now: datetime, quiet: timedelta) -> list[dict[str, Any]]:
    """The messages of the conversation going on that come before ``kept``, the ones a turn shows, oldest first
    (blocking). ``read``: the rows ``kept`` was chosen from. A conversation that may have begun before them is read
    back until its start is found, or the chat's."""
    from ...services.memory.windowed_ingest import ordered_turns

    rows = ordered_turns(read)
    start = loaded.conversation_start(rows, now, quiet)
    while not start:
        # Past what was read, which a skill taken up long ago may already have carried further than _ROWS_READ
        found = read_rows(workspace_path, channel_id, current_id, 4 * max(len(read), _ROWS_READ))
        if len(found) == len(read):  # the whole chat is read: the conversation is its first
            break
        read, rows = found, ordered_turns(found)
        start = loaded.conversation_start(rows, now, quiet)
    first = next((at for at, row in enumerate(rows) if kept and row["id"] == kept[0]["id"]), len(rows))
    return rows[start:first]


def earlier_words(rows: Sequence[dict[str, Any]], name: str) -> list[Said]:
    """The messages of :func:`left_out` as a look up gives them: each with its day and time, who wrote it (``name``, or
    "you") and its own words. Pure."""
    return [Said(at=_dated(row), who=name if _is_user(row) else "you",
                 words=person_words(row) if _is_user(row) else str(row.get("body") or "")) for row in rows]


def began(rows: Sequence[dict[str, Any]]) -> str:
    """When the first of ``rows`` was written, in words; "" with none. Pure."""
    return _dated(rows[0]) if rows else ""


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
