r"""usage: the PC's part of CodeHiro's Claude usage page (codehiro: features/usage), computed by code, no model call.

It reads Claude Code's session logs (``~/.claude/projects/**/*.jsonl``) and works out each plan week's numbers (a plan
week runs from Thursday 9:00 AM UTC to the next): the calls, tokens and cost at API prices by model, by caller, by kind
of token, by effort, by repo and by day, how large the conversations were, the largest sessions, the habits that move
the usage and what fills a session; and the work the week produced, from hiro-work's events and the repos' commits.
Each week goes to CodeHiro as one ``usage`` event, by the Work area's road: added to C:\hiro\logs\events.jsonl and
sent by ship.py (CodeHiro keeps the numbers, not the event).

The counting rules (the usage page's requirements):

- **One call is one ``requestId`` + ``message.id`` pair,** counted once across every file: a fork copies its
  history, and a message's usage is repeated on each of its lines.
- **``<synthetic>`` is no call.** Each entry of ``usage.iterations`` counts on its own (an advisor's is
  ``advisor_message``), with its own model.
- **Cost at API prices,** per million tokens (PRICES): input, output, a cache read; a cache write costs 1.25 times the
  input price for 5 minutes, twice for an hour. A model with no price is unpriced, never free: its tokens count, its
  cost is None.
- **Sessions** are the main session files with a call in the week; **helpers** the subagent files whose first call is
  in it. **Habits and fills** are of the sessions that started in the week, by the calls each owns (a fork's copied
  calls are the session's it was forked from).

Which weeks go: every week since the oldest day Claude Code keeps whole, the one running now included. CodeHiro keeps
an ended week the first time it comes (final) and never replaces it unless --again: Claude Code removes old session
files (cleanupPeriodDays), so a week recomputed later would count less. The PC keeps no record of what was sent, so a
send that failed is simply made again the next day. Only the files changed since the oldest week sent are read.

    python usage.py               collect and send (the PC's helper runs it once a day, and on Refresh now)
    python usage.py --again       send the weeks with CodeHiro told to replace its ended ones (after a rule changed)
    python usage.py --dry-run     print what would be sent, send nothing
    python usage.py --show        print the page's numbers as CodeHiro holds them (the analysis skill reads them)
    python usage.py --analysis F  record the written analysis in file F (UTF-8 text, paragraphs between blank lines)
    python usage.py --meter       a status line: records the plan's weekly meter as Claude Code hands it (stdin JSON)

Standard library only. Its state is in C:\hiro\run\usage\.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ship  # noqa: E402

ROOT = Path(os.environ.get("HIRO_ROOT", r"C:\hiro"))
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
PROJECTS = CLAUDE_HOME / "projects"
STATE = ROOT / "run" / "usage"
EVENTS = ROOT / "logs" / "events.jsonl"
STEP = "usage"  # a week's numbers
ANALYSIS = "usage-analysis"  # a written analysis
METER = "usage-meter"  # a reading of the plan's weekly meter
DUE_S = 20 * 3600  # the PC's helper collects when the last run is older than this
KEEP_DAYS = 30  # Claude Code's default cleanupPeriodDays

# $ per million tokens: input, output, cache read (a cache write: 1.25x input for 5 minutes, 2x for an hour)
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8, 40, 0.20),
    "claude-fable-5-1": (10, 50, 1.0),
    "claude-fable-5": (10, 50, 1.0),
    "claude-opus-5-5": (4, 20, 0.20),
    "claude-opus-5": (5, 25, 0.5),
    "claude-opus-4-8": (5, 25, 0.5),
    "claude-sonnet-5-5": (2, 10, 0.10),
    "claude-sonnet-5": (2, 10, 0.2),
    "claude-haiku-5-5": (0.1, 0.5, 0.01),
    "claude-haiku-4-5-20251001": (1, 5, 0.1),
}
NAMES = {
    "claude-fable-5-2": "Fable 5.2",
    "claude-fable-5-1": "Fable 5.1",
    "claude-fable-5": "Fable 5",
    "claude-opus-5-5": "Opus 5.5",
    "claude-opus-5": "Opus 5",
    "claude-opus-4-8": "Opus 4.8",
    "claude-sonnet-5-5": "Sonnet 5.5",
    "claude-sonnet-5": "Sonnet 5",
    "claude-haiku-5-5": "Haiku 5.5",
    "claude-haiku-4-5-20251001": "Haiku 4.5",
}
SYNTHETIC = "<synthetic>"
ADVISOR = "advisor_message"

# What fills a session: a piece's tokens are estimated from its characters (CHARS_PER_TOKEN) or as a picture (IMAGE)
CHARS_PER_TOKEN = 3.3
IMAGE_TOKENS = 1600
# The app's attachments that are sent to the model (the others are for the app's own use)
ATTACH_SENT = {
    "hook_additional_context",
    "edited_text_file",
    "silent_turn_reminder",
    "queued_command",
    "file",
    "nested_memory",
    "skill_listing",
    "mcp_instructions_delta",
    "agent_listing_delta",
    "deferred_tools_delta",
    "hook_system_message",
    "date",
    "advisor_tool",
    "session_context",
    "auto_mode",
    "compact_file_reference",
    "environment",
    "hook_stopped_continuation",
    "instructions",
}
MERGE = re.compile(r"hiro-work(\.cmd)?\s+merge")
DOCS_TOOL = "1a59c906"  # the Claude Docs connector: the plan docs


# --- the plan week -----------------------------------------------------------------------------------------------


def parse_ts(ts: str) -> datetime | None:
    """An ISO time as UTC (a time with no zone is UTC); None when it isn't one."""
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def week_start(t: datetime) -> datetime:
    """The start of the plan week *t* is in: the Thursday 9:00 AM UTC at or before it."""
    t = t.astimezone(UTC)
    start = (t - timedelta(days=(t.weekday() - 3) % 7)).replace(hour=9, minute=0, second=0, microsecond=0)
    return start - timedelta(days=7) if start > t else start


def week_id(t: datetime) -> str:
    """A plan week's id: the day it starts, 2026-11-26."""
    return week_start(t).date().isoformat()


def week_bounds(wid: str) -> tuple[datetime, datetime]:
    a = datetime.fromisoformat(wid).replace(hour=9, tzinfo=UTC)
    return a, a + timedelta(days=7)


# --- one call ----------------------------------------------------------------------------------------------------


def cost_of(model: str, inp: int, w5: int, w1: int, cr: int, out: int) -> float | None:
    """What the tokens would cost on the API, in $; None for a model with no price."""
    p = PRICES.get(model)
    if p is None:
        return None
    pi, po, pr = p
    return (inp * pi + w5 * pi * 1.25 + w1 * pi * 2 + cr * pr + out * po) / 1e6


@dataclass(slots=True)
class Part:
    """One counted part of a call: the call itself, or one entry of its ``usage.iterations``."""

    model: str
    kind: str  # message, advisor_message...
    inp: int
    w5: int  # cache written for 5 minutes
    w1: int  # cache written for an hour
    cr: int  # read from the cache
    out: int

    @property
    def tokens(self) -> int:
        return self.inp + self.w5 + self.w1 + self.cr + self.out

    @property
    def ctx(self) -> int:
        """The conversation this part sent: fresh input, cache writes and re-reads."""
        return self.inp + self.w5 + self.w1 + self.cr

    @property
    def cost(self) -> float | None:
        return cost_of(self.model, self.inp, self.w5, self.w1, self.cr, self.out)


def _n(x: Any) -> int:
    return x if isinstance(x, int) else 0


def parts_of(message: dict) -> list[Part]:
    """The parts a message's usage counts: each of its iterations, or the message itself. [] for none, and for a
    ``<synthetic>`` one (the app's, no model call)."""
    usage = message.get("usage")
    if not isinstance(usage, dict) or message.get("model") == SYNTHETIC:
        return []
    its = usage.get("iterations")
    entries = [it for it in its if isinstance(it, dict)] if isinstance(its, list) and its else [dict(usage, type="message")]
    out: list[Part] = []
    for it in entries:
        model = it.get("model") or message.get("model") or ""
        if model == SYNTHETIC:
            continue
        cc = it.get("cache_creation") if isinstance(it.get("cache_creation"), dict) else {}
        w1 = _n(cc.get("ephemeral_1h_input_tokens"))
        written = _n(it.get("cache_creation_input_tokens"))
        out.append(
            Part(
                model,
                str(it.get("type") or "message"),
                _n(it.get("input_tokens")),
                max(0, written - w1),
                w1,
                _n(it.get("cache_read_input_tokens")),
                _n(it.get("output_tokens")),
            )
        )
    return out


# --- what fills a session ------------------------------------------------------------------------------------------


def bash_kind(cmd: str) -> str:
    low = (cmd or "").strip().lower()
    for name, rx in (
        ("hiro-work", r"hiro-work|hiro_work"),
        ("check.sh", r"check\.sh"),
        ("pytest", r"pytest"),
        ("npm", r"\bnpm\b|\bnpx\b|vite|svelte-check|vitest"),
        ("git", r"^\s*(cd [^&;]+(&&|;)\s*)?git\b"),
        ("read", r"^\s*(cd [^&;]+(&&|;)\s*)?(cat|sed|head|tail|grep|rg|find|ls|wc)\b"),
    ):
        if re.search(rx, low):
            return name
    return "other"


def read_kind(path: str | None) -> str:
    p = (path or "").replace("\\", "/").lower()
    if "/standards/guides/" in p:
        return "guides"
    if "/standards/" in p:
        return "design"
    return "files"


# Each tool's results, by the share of a session they fill (the page's "What fills a session")
FILL_NAMES = [
    "reading files",
    "plan docs",
    "always-loaded instructions",
    "tool and skill lists",
    "browser testing",
    "edits",
    "coding guides",
    "design docs",
    "hiro-work",
    "shell and git commands",
    "agent and advisor results",
    "the model's own text",
    "typed prompts",
    "other",
]
INSTRUCTIONS = {"instructions", "session_context", "nested_memory", "environment", "date", "file", "edited_text_file"}
LISTS = {"skill_listing", "deferred_tools_delta", "mcp_instructions_delta", "agent_listing_delta", "advisor_tool"}


def tool_fill(name: str, inp: dict) -> str:
    """What a tool's call and result fill a session with."""
    if name in ("Bash", "PowerShell"):
        k = bash_kind(str(inp.get("command") or ""))
        return {"hiro-work": "hiro-work", "read": "reading files"}.get(k, "shell and git commands")
    if name == "Read":
        return {"guides": "coding guides", "design": "design docs"}.get(read_kind(inp.get("file_path")), "reading files")
    if name in ("Grep", "Glob"):
        return "reading files"
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return "edits"
    if name in ("Agent", "Task", "advisor"):
        return "agent and advisor results"
    if "claude-in-chrome" in name or "Claude_Browser" in name or "computer-use" in name:
        return "browser testing"
    if DOCS_TOOL in name:
        return "plan docs"
    if name in ("Skill", "ToolSearch"):
        return "tool and skill lists"
    return "other"


def attach_fill(kind: str) -> str:
    if kind in INSTRUCTIONS or kind.startswith("hook"):
        return "always-loaded instructions"
    if kind in LISTS:
        return "tool and skill lists"
    return "other"


def size_of(content: Any) -> tuple[int, int]:
    """A tool result's characters and pictures."""
    if isinstance(content, str):
        return len(content), 0
    ch = im = 0
    for b in content or []:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t == "text":
            ch += len(b.get("text", ""))
        elif t == "image":
            im += 1
        elif t == "tool_result":
            c, i = size_of(b.get("content"))
            ch += c
            im += i
        else:
            ch += len(json.dumps(b))
    return ch, im


# --- one session file ----------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Call:
    key: tuple[str, str]  # requestId, message.id
    at: datetime
    parts: list[Part]
    effort: str | None
    agent: str  # main, or the helper's kind
    seg: int  # which stretch between compactions
    sent: int = 0  # the conversation the call re-read or stored (its usage's cache read and write)
    tools: int = 0  # tool calls it made (the app's own plan and wrap-up left out)
    writer: str | None = None  # the line's sessionId: a fork's copied lines keep the session that wrote them


@dataclass(slots=True)
class Piece:
    """Something that entered the conversation: what (FILL_NAMES), its tokens, after how many calls, in which stretch."""

    fill: str
    tokens: float
    at: int
    seg: int


@dataclass
class Session:
    path: Path
    project: str  # the projects folder's name: C--hiro-env2-codehiro
    sub: bool  # a helper's (subagent's) file
    sid: str
    title: str | None = None
    calls: list[Call] = field(default_factory=list)
    pieces: list[Piece] = field(default_factory=list)
    switches: int = 0  # model switches
    merged_at: int | None = None  # how many calls it had made when it ran hiro-work merge
    doc_reads: int = 0
    doc_updates: int = 0

    @property
    def first(self) -> datetime | None:
        return self.calls[0].at if self.calls else None

    @property
    def repo(self) -> str:
        return repo_of(self.project)


def repo_of(project: str) -> str:
    """The repo a session ran in, from its projects folder: C--hiro-env2-codehiro is codehiro, whatever environment."""
    p = project.split("--claude-worktrees")[0]
    m = re.search(r"env\d+-(.+)$", p)
    return m.group(1) if m else p.replace("C--hiro-", "")


def read_session(path: Path, root: Path = PROJECTS) -> Session:
    """One session file: its calls in order (each once, the iterations as parts), and for a main session what filled
    it and its habits. A line that isn't JSON (one still being written) is skipped."""
    rel = path.relative_to(root)
    sub = "subagents" in rel.parts
    s = Session(path, rel.parts[0], sub, path.stem)
    seen: set[tuple[str, str]] = set()
    tools: dict[str, str] = {}
    per_request: Counter[str] = Counter()
    seg = 0
    model_before: str | None = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            if sub and '"usage"' not in raw:
                continue  # a helper's file: only its calls count
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            t = d.get("type")
            if t == "custom-title":
                s.title = d.get("customTitle") or d.get("title") or s.title
                continue
            if t == "system" and d.get("subtype") == "compact_boundary":
                seg += 1
                continue
            if t == "attachment" and not sub:
                a = d.get("attachment") or {}
                kind = str(a.get("type") or "")
                if kind in ATTACH_SENT:
                    text = json.dumps(a.get("content") or a.get("text") or a.get("snippet") or a)
                    s.pieces.append(Piece(attach_fill(kind), len(text) / CHARS_PER_TOKEN, len(s.calls), seg))
                continue
            m = d.get("message") if isinstance(d.get("message"), dict) else {}
            if t == "assistant":
                rid = str(d.get("requestId") or "")
                key = (rid, str(m.get("id") or ""))
                parts = parts_of(m)
                at = parse_ts(str(d.get("timestamp") or ""))
                if parts and at and key not in seen:
                    seen.add(key)
                    agent = d.get("attributionAgent") or ("other" if sub or d.get("isSidechain") else "main")
                    u = m["usage"]
                    sent = _n(u.get("cache_read_input_tokens")) + _n(u.get("cache_creation_input_tokens"))
                    writer = str(d.get("sessionId") or "") or None
                    s.calls.append(Call(key, at, parts, d.get("effort"), str(agent), seg, sent, writer=writer))
                    model = m.get("model")
                    if model_before and model != model_before:
                        s.switches += 1
                    model_before = model
                if sub:
                    continue
                for b in m.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        name = str(b.get("name") or "")
                        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                        tools[str(b.get("id"))] = tool_fill(name, inp)
                        s.pieces.append(Piece(tools[str(b.get("id"))], len(json.dumps(inp)) / CHARS_PER_TOKEN, len(s.calls), seg))
                        if not name.startswith("mcp__ccd_turn"):
                            per_request[rid] += 1
                        if DOCS_TOOL in name:
                            verb = name.split("__")[-1]
                            s.doc_reads += verb == "read"
                            s.doc_updates += verb == "update"
                        cmd = str(inp.get("command") or "") if name in ("Bash", "PowerShell") else ""
                        if s.merged_at is None and MERGE.search(cmd):
                            s.merged_at = len(s.calls)
                    elif b.get("type") == "text":
                        s.pieces.append(Piece("the model's own text", len(b.get("text", "")) / CHARS_PER_TOKEN, len(s.calls), seg))
            elif t == "user" and not sub:
                content = m.get("content")
                if isinstance(content, str):
                    s.pieces.append(Piece("typed prompts", len(content) / CHARS_PER_TOKEN, len(s.calls), seg))
                    continue
                for b in content or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_result":
                        ch, im = size_of(b.get("content"))
                        fill = tools.get(str(b.get("tool_use_id")), "other")
                        s.pieces.append(Piece(fill, ch / CHARS_PER_TOKEN + im * IMAGE_TOKENS, len(s.calls), seg))
                    elif b.get("type") == "text":
                        s.pieces.append(Piece("typed prompts", len(b.get("text", "")) / CHARS_PER_TOKEN, len(s.calls), seg))
                    elif b.get("type") == "image":
                        s.pieces.append(Piece("typed prompts", IMAGE_TOKENS, len(s.calls), seg))
    for c in s.calls:
        c.tools = per_request.get(c.key[0], 0)
    return s


def session_files(root: Path, since: datetime | None) -> Iterator[Path]:
    """Every session file (helpers' too), changed at or after *since* when given."""
    floor = since.timestamp() if since else 0
    for p in root.rglob("*.jsonl"):
        with contextlib.suppress(OSError):
            if p.stat().st_mtime >= floor:
                yield p


# --- a week's numbers ----------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Row:
    """One counted part, with where it came from."""

    at: datetime
    part: Part
    effort: str | None
    agent: str
    sub: bool
    sid: str  # the session it belongs to (a helper's file carries its session's id in its folder)
    repo: str


def owners(sessions: Iterable[Session]) -> dict[str, str]:
    """Which session owns each request: the one that wrote it. A fork's copied lines keep their source's sessionId, so
    a call goes to the session its line names when that session's file is here. Otherwise (the source's file is gone)
    to the session that started first, then by id: a fork and its source start with the same call, and a tie left to
    the folder's order gave a different owner on Linux than on Windows."""
    mains = [s for s in sessions if not s.sub and s.calls]
    here = {s.sid for s in mains}
    own: dict[str, str] = {}
    for s in mains:
        for c in s.calls:
            if c.writer in here:
                own.setdefault(c.key[0], c.writer)
    for s in sorted(mains, key=lambda s: (s.first or datetime.max.replace(tzinfo=UTC), s.sid)):
        for c in s.calls:
            own.setdefault(c.key[0], s.sid)
    return own


def rows_of(sessions: list[Session]) -> list[Row]:
    """Every part of every call, each call once across all files."""
    seen: set[tuple[str, str]] = set()
    rows: list[Row] = []
    for s in sessions:
        sid = s.path.parent.parent.name if s.sub else s.sid  # <session>/subagents/agent-x.jsonl
        for c in s.calls:
            if c.key in seen:
                continue
            seen.add(c.key)
            rows.extend(Row(c.at, p, c.effort, "advisor" if p.kind == ADVISOR else c.agent, s.sub, sid, s.repo) for p in c.parts)
    return rows


def caller_name(agent: str) -> str:
    return {"main": "Main sessions", "advisor": "Advisor"}.get(agent, agent)


def model_name(p: Part) -> str:
    return NAMES.get(p.model, p.model) + (" (advisor)" if p.kind == ADVISOR else "")


def week_numbers(wid: str, sessions: list[Session], rows: list[Row], own: dict[str, str], now: datetime) -> dict:
    """The PC's numbers for one plan week (what the page shows of it, before CodeHiro adds Simone's and the meter)."""
    a, b = week_bounds(wid)
    R = [r for r in rows if a <= r.at < b]
    priced = [r for r in R if r.part.cost is not None]
    cost = sum(r.part.cost or 0 for r in priced)
    main_files = [s for s in sessions if not s.sub and any(a <= c.at < b for c in s.calls)]
    helper_files = [s for s in sessions if s.sub and s.first and a <= s.first < b]

    models: dict[str, Counter] = defaultdict(Counter)
    unpriced: dict[str, bool] = {}
    for r in R:
        m = models[model_name(r.part)]
        m["calls"] += 1
        m["fresh"] += r.part.inp
        m["cache_write"] += r.part.w5 + r.part.w1
        m["reread"] += r.part.cr
        m["written"] += r.part.out
        c = r.part.cost
        if c is None:
            unpriced[model_name(r.part)] = True
        else:
            m["cost"] += c  # type: ignore[assignment]
    callers: dict[str, list] = defaultdict(lambda: [0, 0.0])
    effort: Counter[str] = Counter()
    repos: Counter[str] = Counter()
    for r in priced:
        callers[caller_name(r.agent)][1] += r.part.cost
        effort[r.effort or "unknown"] += r.part.cost or 0
        repos[r.repo] += r.part.cost or 0
    for r in R:
        callers[caller_name(r.agent)][0] += 1

    def kind_cost(fn) -> float:
        return round(sum(fn(r.part, PRICES[r.part.model]) for r in priced) / 1e6, 2)

    token_kinds = {
        "reread": kind_cost(lambda p, pr: p.cr * pr[2]),
        "cache_write_1h": kind_cost(lambda p, pr: p.w1 * pr[0] * 2),
        "cache_write_5m": kind_cost(lambda p, pr: p.w5 * pr[0] * 1.25),
        "output": kind_cost(lambda p, pr: p.out * pr[1]),
        "fresh": kind_cost(lambda p, pr: p.inp * pr[0]),
    }

    main_msgs = [r for r in R if r.part.kind == "message" and not r.sub]
    ctx = [r.part.ctx for r in main_msgs]
    n = max(1, len(ctx))
    size = {
        "avg": round(statistics.mean(ctx)) if ctx else 0,
        "median": round(statistics.median(ctx)) if ctx else 0,
        "lt200k": sum(c < 200e3 for c in ctx) / n,
        "200_400k": sum(200e3 <= c < 400e3 for c in ctx) / n,
        "400_700k": sum(400e3 <= c < 700e3 for c in ctx) / n,
        "gt700k": sum(c >= 700e3 for c in ctx) / n,
        "out_per_call": round(sum(r.part.out for r in main_msgs) / n),
    }

    days: dict[str, dict] = defaultdict(lambda: {"s": set(), "calls": 0, "tokens": 0, "cost": 0.0, "fable": 0.0})
    hours = [0.0] * 168
    for r in R:
        x = days[r.at.date().isoformat()]
        if not r.sub:
            x["s"].add(r.sid)
        x["calls"] += 1
        x["tokens"] += r.part.tokens
        c = r.part.cost or 0
        x["cost"] += c
        if "fable" in r.part.model:
            x["fable"] += c
        hours[min(167, int((r.at - a).total_seconds() // 3600))] += c

    per_session: dict[str, dict] = defaultdict(lambda: {"calls": 0, "tokens": 0, "cost": 0.0, "ctx": 0, "repo": None})
    for r in R:
        x = per_session[r.sid]
        x["calls"] += 1
        x["tokens"] += r.part.tokens
        x["cost"] += r.part.cost or 0
        x["ctx"] = max(x["ctx"], r.part.ctx)
        if not r.sub or x["repo"] is None:
            x["repo"] = r.repo
    titles = {s.sid: s.title for s in sessions if not s.sub}
    largest = [
        {
            "title": titles.get(k) or k[:8],
            "repo": v["repo"],
            "calls": v["calls"],
            "tokens": v["tokens"],
            "cost": round(v["cost"], 2),
            "maxContext": v["ctx"],
            "share": round(v["cost"] / cost, 4) if cost else None,
        }
        for k, v in sorted(per_session.items(), key=lambda x: -x[1]["cost"])[:8]
    ]

    habits, fills = session_habits([s for s in sessions if not s.sub and s.first and a <= s.first < b], own)
    return {
        "week": wid,
        "start": a.isoformat().replace("+00:00", "Z"),
        "end": b.isoformat().replace("+00:00", "Z"),
        "final": now >= b,
        "upTo": min(now, b).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "glance": {
            "sessions": len(main_files),
            "helpers": len(helper_files),
            "calls": len(R),
            "fresh": sum(r.part.inp for r in R),
            "cache_write": sum(r.part.w5 + r.part.w1 for r in R),
            "reread": sum(r.part.cr for r in R),
            "written": sum(r.part.out for r in R),
            "thinking": None,
            "cost": round(cost, 2),
        },
        "models": [
            {
                "model": k,
                "calls": v["calls"],
                "fresh": v["fresh"],
                "cache_write": v["cache_write"],
                "reread": v["reread"],
                "written": v["written"],
                "cost": None if unpriced.get(k) else round(v["cost"], 2),
            }
            for k, v in sorted(models.items(), key=lambda x: -x[1]["cost"])
        ],
        "callers": [{"caller": k, "calls": v[0], "cost": round(v[1], 2)} for k, v in sorted(callers.items(), key=lambda x: -x[1][1])],
        "token_kinds": token_kinds,
        "effort": {k: round(v, 2) for k, v in effort.items()},
        "size": size,
        "repos": {k: round(v, 2) for k, v in repos.most_common()},
        "days": [
            {
                "date": k,
                "sessions": len(v["s"]),
                "calls": v["calls"],
                "tokens": v["tokens"],
                "cost": round(v["cost"], 2),
                "fable_cost": round(v["fable"], 2),
            }
            for k, v in sorted(days.items())
        ],
        "hours": [round(h, 3) for h in hours],
        "largest": largest,
        "habits": habits,
        "fills": fills,
    }


def session_habits(started: list[Session], own: dict[str, str]) -> tuple[dict, dict]:
    """The habits of the sessions that started in a week, and what filled them: each piece's tokens times the calls
    of its own (not a fork's copies) that carried it after it came, in its stretch between compactions."""
    calls_n = multi = ctx_all = ctx_after = forks = switches = reads = updates = 0
    carried: Counter[str] = Counter()
    for s in started:
        mine = [i for i, c in enumerate(s.calls) if own.get(c.key[0]) == s.sid]
        if not mine:
            continue
        if len(mine) < len(s.calls):
            forks += 1
        requests = {c.key[0]: c.tools for c in s.calls}
        calls_n += len(requests)
        multi += sum(1 for n in requests.values() if n >= 2)
        for i, c in enumerate(s.calls):
            ctx_all += c.sent
            if s.merged_at is not None and i >= s.merged_at:
                ctx_after += c.sent
        switches += s.switches
        reads += s.doc_reads
        updates += s.doc_updates
        by_seg: dict[int, list[int]] = defaultdict(list)
        for i in mine:
            by_seg[s.calls[i].seg].append(i)
        for p in s.pieces:
            carried[p.fill] += p.tokens * sum(1 for i in by_seg.get(p.seg, ()) if i >= p.at)
    ns = max(1, len([s for s in started if any(own.get(c.key[0]) == s.sid for c in s.calls)]))
    habits = {
        "multi_tool_calls_share": multi / max(1, calls_n),
        "model_switches_per_session": switches / ns,
        "after_merge_token_share": ctx_after / max(1, ctx_all),
        "forks": forks,
        "plan_doc_reads_per_session": reads / ns,
        "plan_doc_updates_per_session": updates / ns,
    }
    total = sum(carried.values()) or 1
    return habits, {k: round(v / total, 4) for k, v in carried.most_common()}


# --- the work a week produced ----------------------------------------------------------------------------------------


def work_done(events_path: Path, repos: list[Path], weeks: list[str]) -> dict[str, dict]:
    """Each week's tasks merged and deploys (hiro-work's events: each deploy once, however many repos it shipped) and
    commits (env0's repos, merges left out)."""
    out = {w: {"merged": set(), "deployed": set(), "commits": 0} for w in weeks}
    with contextlib.suppress(OSError), open(events_path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            if '"merge"' not in raw and '"deploy"' not in raw:
                continue
            with contextlib.suppress(ValueError):
                e = json.loads(raw)
                if not isinstance(e, dict) or e.get("phase") != "end" or not e.get("ok"):
                    continue
                at = parse_ts(str(e.get("at") or ""))
                w = week_id(at) if at else None
                if w not in out:
                    continue
                if e.get("step") == "merge" and e.get("task") and not e.get("parent"):
                    out[w]["merged"].add(e["task"])
                elif e.get("step") == "deploy" and e.get("task") and not e.get("parent"):
                    out[w]["deployed"].add(e["task"])
    if weeks:
        since = week_bounds(min(weeks))[0].isoformat()
        for repo in repos:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                got = subprocess.run(
                    ["git", "-C", str(repo), "log", "--no-merges", "--format=%cI", f"--since={since}", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                ).stdout
                for line in got.splitlines():
                    at = parse_ts(line.strip())
                    if at and week_id(at) in out:
                        out[week_id(at)]["commits"] += 1
    return {w: {"merged": len(v["merged"]), "deployed": len(v["deployed"]), "commits": v["commits"]} for w, v in out.items()}


def env0_repos() -> list[Path]:
    base = ROOT / "env0"
    return sorted(p for p in base.iterdir() if (p / ".git").exists()) if base.exists() else []


# --- collecting and sending -----------------------------------------------------------------------------------------


def keep_days() -> int:
    """How many days Claude Code keeps session files (its cleanupPeriodDays)."""
    with contextlib.suppress(OSError, ValueError, TypeError):
        return int(json.loads((CLAUDE_HOME / "settings.json").read_text(encoding="utf-8")).get("cleanupPeriodDays") or KEEP_DAYS)
    return KEEP_DAYS


def weeks_to_send(now: datetime) -> list[str]:
    """Every week since the oldest day Claude Code keeps whole, up to the one running now."""
    oldest = now - timedelta(days=keep_days())
    w = week_start(oldest)
    if w < oldest:
        w += timedelta(days=7)  # a week that started before the oldest day kept may have lost files
    out = []
    while w <= now:
        out.append(w.date().isoformat())
        w += timedelta(days=7)
    return out


def collect(now: datetime, root: Path = PROJECTS) -> list[dict]:
    weeks = weeks_to_send(now)
    if not weeks:
        return []
    since = week_bounds(weeks[0])[0]
    sessions = [read_session(p, root) for p in session_files(root, since)]
    rows = rows_of(sessions)
    own = owners(sessions)
    work = work_done(EVENTS, env0_repos(), weeks)
    out = []
    for w in weeks:
        nums = week_numbers(w, sessions, rows, own, now)
        nums["work"] = work[w]
        out.append(nums)
    return out


def _state(name: str) -> dict:
    with contextlib.suppress(OSError, ValueError):
        got = json.loads((STATE / name).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    return {}


def _keep(name: str, value: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = STATE / (name + ".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    os.replace(tmp, STATE / name)


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def send(weeks: list[dict], again: bool = False) -> None:
    """Each week as one event in the Work log, then the sender kicked (ship.py). *again* asks CodeHiro to replace the
    ended weeks it keeps (a counting rule changed)."""
    for w in weeks:
        ship.append(EVENTS, {"at": now_iso(), "step": STEP, "phase": "end", "pc": w, **({"again": True} if again else {})})
    ship.kick(EVENTS)


def due(now: float | None = None) -> bool:
    """Whether the daily collection is due (the PC's helper asks every few minutes)."""
    last = _state("sent.json").get("at")
    return not isinstance(last, (int, float)) or (now or time.time()) - last >= DUE_S


def run(again: bool = False, dry_run: bool = False) -> int:
    started = time.monotonic()
    now = datetime.now(UTC)
    weeks = collect(now)
    took = time.monotonic() - started
    if dry_run:
        print(json.dumps([{"week": w["week"], "final": w["final"], **w["glance"]} for w in weeks], indent=1))
        return 0
    send(weeks, again)
    _keep("sent.json", {"at": time.time()})
    print(f"Claude usage: {len(weeks)} week(s) sent in {took:.0f} s: {', '.join(w['week'] for w in weeks)}")
    return 0


# --- the analysis skill's two steps ---------------------------------------------------------------------------------


def show() -> int:
    """Print the page's numbers as CodeHiro holds them (GET /api/work/usage, with the Work key)."""
    url = ship.URL.rsplit("/events", 1)[0] + "/usage"
    req = urllib.request.Request(url, headers={"X-Work-Key": ship.key()})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            # the bytes as they came (UTF-8): the Windows console's own encoding can't hold every character
            sys.stdout.buffer.write(r.read())
            sys.stdout.flush()
    except (OSError, urllib.error.URLError) as exc:
        print(f"CodeHiro can't be asked: {exc}", file=sys.stderr)
        return 1
    return 0


def analysis(path: Path) -> int:
    """Record a written analysis: its paragraphs, as one event (CodeHiro shows the latest at the top of the page)."""
    text = path.read_text(encoding="utf-8").strip()
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        print("The analysis is empty: nothing recorded.", file=sys.stderr)
        return 1
    ship.append(EVENTS, {"at": now_iso(), "step": ANALYSIS, "phase": "end", "paragraphs": paragraphs})
    ship.kick(EVENTS)
    print(f"Recorded: {len(paragraphs)} paragraph(s).")
    return 0


# --- the plan's meter, from Claude Code's status line --------------------------------------------------------------


def meter_reading(status: dict, now: datetime) -> dict | None:
    """The weekly meter in a status line's input: the week, its percent used and when Claude Code said it; None when
    the input has none (not a plan, or before the first answer)."""
    limits = status.get("rate_limits") if isinstance(status.get("rate_limits"), dict) else {}
    week = limits.get("seven_day") if isinstance(limits.get("seven_day"), dict) else {}
    used = week.get("used_percentage")
    if not isinstance(used, (int, float)):
        return None
    return {"week": week_id(now), "percent": round(float(used), 1), "at": now.isoformat(timespec="seconds").replace("+00:00", "Z")}


def status_text(status: dict, reading: dict | None) -> str:
    model = (status.get("model") or {}).get("display_name") if isinstance(status.get("model"), dict) else None
    limits = status.get("rate_limits") if isinstance(status.get("rate_limits"), dict) else {}
    five = (limits.get("five_hour") or {}).get("used_percentage") if isinstance(limits.get("five_hour"), dict) else None
    bits = [str(model)] if model else []
    if reading:
        bits.append(f"week {reading['percent']:.0f}%")
    if isinstance(five, (int, float)):
        bits.append(f"5h {five:.0f}%")
    return " · ".join(bits)


def meter() -> int:
    """The status line: prints a short line, and records the weekly percent when its whole percent moved (at most once
    a minute)."""
    try:
        # UTF-8 both ways: Claude Code writes and reads it, whatever the Windows console's own encoding is
        status = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except ValueError:
        status = {}
    if not isinstance(status, dict):
        status = {}
    reading = meter_reading(status, datetime.now(UTC))
    sys.stdout.buffer.write((status_text(status, reading) + "\n").encode("utf-8"))
    sys.stdout.flush()
    if reading:
        last = _state("meter.json")
        # Recorded when its whole percent moves: at most about a hundred readings a week
        moved = last.get("week") != reading["week"] or round(float(last.get("percent") or -1)) != round(reading["percent"])
        if moved and time.time() - float(last.get("t") or 0) >= 60:
            with contextlib.suppress(OSError):
                ship.append(
                    EVENTS,
                    {
                        "at": reading["at"],
                        "step": METER,
                        "phase": "end",
                        "week": reading["week"],
                        "percent": reading["percent"],
                        "how": "status line",
                    },
                )
                _keep("meter.json", {**reading, "t": time.time()})
                ship.kick(EVENTS)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="usage", description=__doc__.split("\n\n")[0])
    p.add_argument("--again", action="store_true", help="CodeHiro replaces the ended weeks it keeps (after a counting rule changed)")
    p.add_argument("--dry-run", action="store_true", help="print what would be sent, send nothing")
    p.add_argument("--show", action="store_true", help="print the page's numbers as CodeHiro holds them")
    p.add_argument("--analysis", metavar="FILE", help="record the written analysis in FILE")
    p.add_argument("--meter", action="store_true", help="a status line: record the weekly meter from stdin")
    a = p.parse_args(argv)
    if a.meter:
        return meter()
    if a.show:
        return show()
    if a.analysis:
        return analysis(Path(a.analysis))
    return run(again=a.again, dry_run=a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
