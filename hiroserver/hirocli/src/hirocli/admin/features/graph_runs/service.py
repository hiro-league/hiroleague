"""Read operations for the graph execution ledger: its daily files, ``<logs>/graph-<YYYY-MM-DD>.csv`` (the memory
library's ``LedgerSink``), read newest day first.

When the owner doesn't keep conversation text in the logs, a run row holds the size of its message's words and its
reply's; the page's run rows get them from the chat as the page is read (``domain/chat_words.py``)."""

from __future__ import annotations

import csv
import io
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from hiro_commons.log import CSV_SUFFIX, Logger
from hiro_commons.logging_foundation import daily

from hirocli.admin.shared.result import Result
from hirocli.domain.chat_words import is_size, turn_words
from hirocli.domain.config import load_config, resolve_log_dir
from hirocli.domain.workspace import resolve_workspace
from hiro_memory.ledger import GRAPH_LEDGER_COLUMNS, LEDGER_NAME, ledger_files
from hiro_memory.ledger.helpers import preview
from hiro_memory.tracing import langsmith_run_id

INITIAL_GRAPH_LEDGER_LINES = 100

log = Logger.get("ADMIN.GRAPH_RUNS")


@dataclass
class GraphLedgerSnapshot:
    rows: list[dict[str, Any]]
    file_offsets: dict[str, int]
    has_more: bool = False


@dataclass(frozen=True)
class GraphRunInspectSnapshot:
    """Node timeline plus the ``row_kind=run`` aggregate line for one ``run_id``."""

    timeline: list[dict[str, Any]]
    aggregate_row: dict[str, Any] | None


class GraphLedgerService:
    """Facade over the run ledger's daily files, ``<logs>/graph-<YYYY-MM-DD>.csv``."""

    def tail_initial(
        self,
        workspace: str | None,
        *,
        lines: int = INITIAL_GRAPH_LEDGER_LINES,
        since_seconds_ago: int | None = None,
        skip_from_end: int = 0,
        filters: dict[str, str] | None = None,
    ) -> Result[GraphLedgerSnapshot]:
        try:
            workspace_path, folder = _ledger_place(workspace)
            min_ts = (
                time.time() - float(since_seconds_ago)
                if since_seconds_ago is not None
                else None
            )
            # One row past the page says whether there are more
            wanted = max(1, int(lines)) + max(0, int(skip_from_end)) + 1
            rows = _newest_runs(folder, wanted, {"row_kind": "run", **(filters or {})}, min_ts)
            page, has_more = _page_rows_from_end(rows, lines=lines, skip_from_end=skip_from_end)
            _fill_words_from_chat(workspace_path, page)
            return Result.success(
                GraphLedgerSnapshot(rows=page, file_offsets=_end_offsets(folder), has_more=has_more)
            )
        except Exception as exc:
            log.warning("⚠️ Graph ledger tail failed — HiroAdmin · graph_runs", workspace=workspace, error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def tail_after_offsets(
        self,
        workspace: str | None,
        file_offsets: dict[str, int],
        *,
        filters: dict[str, str] | None = None,
    ) -> Result[GraphLedgerSnapshot]:
        try:
            workspace_path, folder = _ledger_place(workspace)
            rows, new_offsets = _read_after_offsets(folder, file_offsets or {})
            rows = _apply_filters(rows, {"row_kind": "run", **(filters or {})})
            _fill_words_from_chat(workspace_path, rows)
            return Result.success(
                GraphLedgerSnapshot(
                    rows=rows,
                    file_offsets=new_offsets,
                    has_more=False,
                )
            )
        except RuntimeError:
            return Result.success(
                GraphLedgerSnapshot(rows=[], file_offsets=dict(file_offsets), has_more=False)
            )
        except Exception as exc:
            log.warning("⚠️ Graph ledger poll failed — HiroAdmin · graph_runs", workspace=workspace, error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def inspect_run(
        self,
        workspace: str | None,
        run_id: str,
    ) -> Result[GraphRunInspectSnapshot]:
        """Return node rows ordered by step, and the latest aggregate row for the run."""
        rid = (run_id or "").strip()
        if not rid:
            return Result.failure("run_id is required.")
        try:
            workspace_path, folder = _ledger_place(workspace)
            payload = _inspect_run_rows(folder, rid)
            if payload.aggregate_row is not None:
                _fill_words_from_chat(workspace_path, [payload.aggregate_row])
            return Result.success(payload)
        except Exception as exc:
            log.warning("⚠️ Graph run inspect failed — HiroAdmin · graph_runs", workspace=workspace, run_id=rid, error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def runs_for_story(self, workspace: str | None, story_id: str) -> Result[list[str]]:
        """The graph runs of a story (a chat message's: one run, `chat-<message id>`), by the story id their rows
        carry, oldest first."""
        sid = (story_id or "").strip().lower()
        if not sid:
            return Result.failure("story_id is required.")
        try:
            found: list[str] = []
            _workspace_path, folder = _ledger_place(workspace)
            for row in _rows_where(folder, lambda row: row.get("story_id") == sid):
                run_id = str(row.get("run_id") or "")
                if run_id and run_id not in found:
                    found.append(run_id)
            return Result.success(found)
        except Exception as exc:
            log.warning("⚠️ Graph runs by story failed — HiroAdmin · graph_runs", workspace=workspace, story_id=sid,
                        error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def retrieval_loop(
        self,
        workspace: str | None,
        run_id: str,
    ) -> Result[dict[str, Any] | None]:
        """Return the FULL retrieval-recall detail for a CHAT recall run — what Graph Runs' recall
        detail dialog renders: the loop trajectory (turns / sub-queries) PLUS the recalled
        facts/entities/episodes, the draft answer, and the render caps.

        Reads the two agent sidecars the recall node writes under observability=``trace``: the
        transcript (→ ``build_retrieval_loop_payload``) and the recalled-rows/draft companion (→
        ``read_agent_recall_result``). ``None`` when neither exists
        (tracing is opt-in). The per-sub-query pipeline detail stays reachable via the
        library's retrieval-trace route (keyed by ``sid``)."""
        rid = (run_id or "").strip()
        if not rid:
            return Result.failure("run_id is required.")
        try:
            from hirocli.domain.preferences import load_preferences
            from hiro_memory.conversation.agent.agent_trace import (
                build_retrieval_loop_payload,
                read_agent_recall_result,
                read_agent_retrieval_trace,
            )

            entry, _ = resolve_workspace(workspace)
            ws = Path(entry.path)
            events = read_agent_retrieval_trace(ws, rid)
            recall = read_agent_recall_result(ws, rid)
            if not events and not recall:
                return Result.success(None)
            prefs = load_preferences(ws)
            max_turns = int(prefs.memory.retrieval.limits.max_agent_turns)
            loop = (
                build_retrieval_loop_payload(events, max_agent_turns=max_turns) if events else None
            )
            render = prefs.memory.retrieval.render
            return Result.success(
                {
                    "loop": loop,
                    "recalled": recall.get("recalled") or [],
                    "answer": str(recall.get("answer") or ""),
                    "render": {
                        "max_elements_per_kind": int(
                            getattr(render, "max_elements_per_kind", 0) or 0
                        ),
                        "max_fact_chars": int(getattr(render, "max_fact_chars", 0) or 0),
                        "max_episode_chars": int(getattr(render, "max_episode_chars", 0) or 0),
                        "max_summary_chars": int(getattr(render, "max_summary_chars", 0) or 0),
                    },
                }
            )
        except Exception as exc:
            log.warning("⚠️ Graph run recall detail failed — HiroAdmin · graph_runs", workspace=workspace, run_id=rid, error=str(exc), exc_info=True)
            return Result.failure(str(exc))


def _inspect_run_rows(folder: Path, run_id: str) -> GraphRunInspectSnapshot:
    all_rows = _rows_where(folder, lambda row: row.get("run_id") == run_id)
    nodes = [
        row
        for row in all_rows
        if row.get("run_id") == run_id and row.get("row_kind") == "node"
    ]
    # Secondary key keeps nested sub-step rows (e.g. ``4.1``, ``4.2``) ordered right after their
    # parent step and before the next top-level step.
    nodes.sort(key=lambda r: (int(r.get("step_index") or 0), int(r.get("sub_step") or 0)))
    aggregate_candidates = [
        row
        for row in all_rows
        if row.get("run_id") == run_id and row.get("row_kind") == "run"
    ]
    aggregate_row: dict[str, Any] | None = None
    if aggregate_candidates:
        aggregate_row = max(aggregate_candidates, key=lambda r: float(r.get("ts") or 0))
    return GraphRunInspectSnapshot(timeline=nodes, aggregate_row=aggregate_row)


def _ledger_place(workspace: str | None) -> tuple[Path, Path]:
    """The workspace's folder, and the logs folder that holds its run ledger's daily files."""
    entry, _ = resolve_workspace(workspace)
    workspace_path = Path(entry.path)
    config = load_config(workspace_path)
    return workspace_path, resolve_log_dir(workspace_path, config)


def _today() -> date:
    return datetime.now().astimezone().date()  # the house's day, which names the daily files


def _day_of(path: Path) -> date | None:
    return daily.day_of(path, LEDGER_NAME, CSV_SUFFIX)


def _newest_runs(
    folder: Path, wanted: int, filters: dict[str, str], min_ts: float | None
) -> list[dict[str, Any]]:
    """The newest ``wanted`` rows the filters keep (fewer when the files run out), oldest first: read from the newest
    day back, so a page costs the days it shows, not the whole month kept."""
    min_day = datetime.fromtimestamp(min_ts).astimezone().date() if min_ts is not None else None
    rows: list[dict[str, Any]] = []
    for path in reversed(ledger_files(folder)):
        day = _day_of(path)
        if min_day is not None and day is not None and day < min_day:
            break
        got = _read_all_rows(path)
        if min_ts is not None:
            got = [row for row in got if float(row.get("ts") or 0) >= min_ts]
        rows = _apply_filters(got, filters) + rows
        if len(rows) >= wanted:
            break
    rows.sort(key=lambda row: float(row.get("ts") or 0))
    return rows


def _rows_where(folder: Path, keep: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
    """The rows ``keep`` takes, oldest first, read from the newest day back. A run's rows are in one day's file, or
    two when it crossed midnight: reading stops at the day before the newest one that had any."""
    rows: list[dict[str, Any]] = []
    first_found: int | None = None
    for index, path in enumerate(reversed(ledger_files(folder))):
        if first_found is not None and index > first_found + 1:
            break
        got = [row for row in _read_all_rows(path) if keep(row)]
        if got:
            rows = got + rows
            if first_found is None:
                first_found = index
    return rows


def _end_offsets(folder: Path) -> dict[str, int]:
    """Where the live poll starts: the end of the newest day's file, or the start of today's when there is none."""
    files = ledger_files(folder)
    if not files:
        return {str(folder / daily.file_name(LEDGER_NAME, _today(), suffix=CSV_SUFFIX)): 0}
    newest = files[-1]
    try:
        return {str(newest): newest.stat().st_size}
    except OSError as exc:
        log.warning("Graph Runs: the run ledger's newest file couldn't be read; the live poll starts at its start",
                    file=newest.name, error=str(exc))
        return {str(newest): 0}


def _read_after_offsets(folder: Path, file_offsets: dict[str, int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The rows written since the places last read: each known day's file from its place, and every newer day's file
    from its start (a new day began). Answers the rows and the new places (the last two days': a row of the day
    before can land just after midnight's poll)."""
    known: dict[str, tuple[date, int]] = {}
    for key, value in file_offsets.items():
        day = _day_of(Path(key))
        if day is not None:
            known[Path(key).name] = (day, int(value or 0))
    if not known:  # nothing this page read before: start at the end, as a page that just opened
        return [], _end_offsets(folder)
    newest_known = max(day for day, _ in known.values())
    rows: list[dict[str, Any]] = []
    offsets: dict[str, int] = {}
    for path in ledger_files(folder):
        day = _day_of(path)
        if path.name in known:
            start = known[path.name][1]
        elif day is not None and day > newest_known:
            start = 0
        else:
            continue
        got, offsets[str(path)] = _read_rows_from_offset(path, start)
        rows.extend(got)
    if not offsets:  # the files it knew are gone (archived), and no newer one yet
        return [], _end_offsets(folder)
    return rows, dict(list(offsets.items())[-2:])


def _read_all_rows(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            return _read_csv_rows(fh, fieldnames=_file_columns(fh))
    except FileNotFoundError:  # archived since it was listed: its rows are in the month's archive
        return []


def _file_columns(fh: Any) -> list[str]:
    """The file's own header (each day's file starts with it), else the known columns. The file is left at its
    start; the header line itself is skipped by ``_shape_row``."""
    first = fh.readline()
    fh.seek(0)
    cells = next(csv.reader([first.rstrip("\r\n")]), []) if first else []
    return cells if cells[:1] == ["ts"] else list(GRAPH_LEDGER_COLUMNS)


def _read_rows_from_offset(path: Path, offset: int) -> tuple[list[dict[str, Any]], int]:
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            columns = _file_columns(fh)
            size = os.fstat(fh.fileno()).st_size
            fh.seek(min(max(0, offset), size))
            chunk = fh.read()
            new_offset = fh.tell()
    except FileNotFoundError:
        return [], offset
    except OSError as exc:
        log.warning("Graph Runs: the ledger couldn't be read; the next poll tries again", path=str(path),
                    error=str(exc))
        return [], offset
    rows = _read_csv_rows(io.StringIO(chunk), fieldnames=columns) if chunk else []
    return rows, new_offset


def _read_csv_rows(source: Any, *, fieldnames: list[str] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in csv.DictReader(source, fieldnames=fieldnames):
        shaped = _shape_row(raw)
        if shaped is not None:
            rows.append(shaped)
    return rows


def _shape_row(raw: dict[str, Any]) -> dict[str, Any] | None:
    if not raw or raw.get("ts") in {"ts", None, ""}:
        return None
    # A row written before a column was added has none (DictReader gives None): blank, as an empty cell
    row = {column: "" if raw.get(column) is None else raw[column] for column in GRAPH_LEDGER_COLUMNS}
    row["row_kind"] = row.get("row_kind") or "node"
    for key in ("ts", "stt_audio_seconds", "tts_audio_seconds", "cost_usd"):
        row[key] = _float_or_blank(row.get(key))
    for key in (
        "step_index",
        "sub_step",
        "node_attempt",
        "branch_index",
        "elapsed_ms",
        "chat_channel_id",
        "input_tokens",
        "output_tokens",
        "cached_input_tokens",
        "reasoning_tokens",
        "tts_chars",
        "tts_text_tokens",
        "tts_audio_tokens",
        "stt_audio_tokens",
    ):
        row[key] = _int_or_blank(row.get(key))
    # ``sub_step`` keeps ids unique when one parent step has several nested rows for the same node
    # (e.g. the same tool called twice → ``tools/search`` at ``8.1`` and ``8.2``).
    row["id"] = (
        f"{row.get('run_id')}:{row.get('row_kind')}:"
        f"{row.get('step_index')}.{row.get('sub_step')}:{row.get('node')}"
    )
    return row


def _fill_words_from_chat(workspace_path: Path, rows: list[dict[str, Any]]) -> None:
    """Ground B, phase 4: a run row whose previews are sizes (the owner keeps no conversation text in the logs) shows
    its message's words and its reply's, read from the chat now, in one batch for the page. A message deleted since
    keeps the size."""
    wanted = [
        row
        for row in rows
        if row.get("row_kind") == "run"
        and row.get("inbound_id")
        and (is_size(row.get("input_preview")) or is_size(row.get("output_preview")))
    ]
    if not wanted:
        return
    turns = turn_words(workspace_path, [str(row["inbound_id"]) for row in wanted])
    for row in wanted:
        turn = turns.get(str(row["inbound_id"]))
        if turn is None:
            continue
        if is_size(row.get("input_preview")) and turn.said:
            row["input_preview"] = preview(turn.said)
        if is_size(row.get("output_preview")) and turn.reply:
            row["output_preview"] = preview(turn.reply)


def _page_rows_from_end(
    rows: list[dict[str, Any]],
    *,
    lines: int,
    skip_from_end: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Return ``lines`` run rows counting from the newest end, skipping ``skip_from_end`` first."""
    limit = max(1, int(lines))
    skip = max(0, int(skip_from_end))
    total = len(rows)
    end = max(0, total - skip)
    start = max(0, end - limit)
    return rows[start:end], start > 0


def _apply_filters(rows: list[dict[str, Any]], filters: dict[str, str]) -> list[dict[str, Any]]:
    active = {k: str(v).strip() for k, v in filters.items() if str(v or "").strip()}
    if not active:
        return rows
    out = rows
    for key in ("row_kind", "chat_channel_id", "character_id", "model", "decision_kind"):
        value = active.get(key)
        if not value:
            continue
        out = [row for row in out if str(row.get(key) or "") == value]
    return out


def _int_or_blank(value: Any) -> int | str:
    if value in ("", None):
        return ""
    try:
        return int(value)
    except (TypeError, ValueError):
        return ""


def _float_or_blank(value: Any) -> float | str:
    if value in ("", None):
        return ""
    try:
        return float(value)
    except (TypeError, ValueError):
        return ""


def langsmith_url_for_run(run_id: str) -> str | None:
    """Resolve the LangSmith **browser** URL for a ledger run via the official API (sync).

    The LangSmith run id is **UUID5(NAMESPACE_URL, ledger ``run_id``)** — the same value
    ``agent_manager`` passes as ``RunnableConfig["run_id"]`` so tracing and this lookup align.

    Requires ``LANGCHAIN_API_KEY`` or ``LANGSMITH_API_KEY`` (same as LangSmith ``Client()``).
    Returns ``None`` if the package is missing, credentials absent, or the run is not found yet.

    **Latency:** one ``read_run`` HTTP call (typically tens–hundreds of ms). Call from a worker
    thread (e.g. ``run_in_threadpool``) so the asyncio event loop is not blocked.
    """
    ledger_run_id = (run_id or "").strip()
    if not ledger_run_id:
        return None

    api_key = (
        os.environ.get("LANGCHAIN_API_KEY")
        or os.environ.get("LANGSMITH_API_KEY")
        or ""
    ).strip()
    if not api_key:
        return None

    try:
        from langsmith import Client
    except ImportError:
        log.debug("langsmith package not installed; omit LangSmith link")
        return None

    trace_id = str(langsmith_run_id(ledger_run_id))

    try:
        client = Client()
        run = client.read_run(trace_id, load_child_runs=False)
    except Exception as exc:
        # Run may not be ingested yet, or id mismatch — omit link rather than show a bad URL.
        log.debug(
            "LangSmith read_run failed — trace link omitted",
            error=str(exc),
            ledger_run_id=ledger_run_id,
            trace_id=trace_id,
        )
        return None

    try:
        direct = getattr(run, "url", None)
        if direct:
            out = str(direct).strip()
            if out:
                return out
        return client.get_run_url(run=run)
    except Exception as exc:
        log.debug(
            "LangSmith run URL could not be derived",
            error=str(exc),
            ledger_run_id=ledger_run_id,
            trace_id=trace_id,
        )
        return None
