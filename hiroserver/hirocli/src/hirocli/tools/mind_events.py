"""The Events page's reads (Hiro Row 1 - Mind A): one tool each for the events of a day, what the gate holds now and
the reminder agent's look rounds of a day. The reads are ``domain/mind_events.py``'s. (The scheduler's jobs are the
Background work page's, ``tools/jobs.py``.)

For debugging Hiro's parts: the admin's Events page reads them. Not Hiro's tools (``available_to_hiro`` stays
"never").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .base import Tool, ToolParam

_DAY = ToolParam(str, "The house's day, YYYY-MM-DD (default: today); a span's first day", required=False)
_TO = ToolParam(str, "A span's last day, YYYY-MM-DD (default: the day alone); at most 31 days in all", required=False)
_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)


def _resolve(workspace: str | None, workspace_path: Path | None) -> Path:
    if workspace_path is not None:
        return workspace_path
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


@dataclass
class MindEventsResult:
    day: str = ""  # the house's day read, YYYY-MM-DD (a span's first)
    to: str = ""  # the span's last day ("day" again for one day)
    # Newest first: each event the hub received, with what the gate did each time and each part's work on it
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindHeldResult:
    # The first held first: each held event, the rule that holds it and when it is judged again
    held: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindLooksResult:
    day: str = ""
    to: str = ""
    # Newest first: each round of next looks, with what came of each reminder
    rounds: list[dict[str, Any]] = field(default_factory=list)


class MindEventsTool(Tool):
    name = "mind_events"
    description = (
        "The events Hiro's event hub received on one day (a person's message, a due reminder, a reminder check-in), "
        "newest first: what each carries, who chose its moment, what the permission gate did each time it judged it "
        "(every rule in order and its answer), where it went, how it ended, and each part's work on it"
    )
    params = {"day": _DAY, "to": _TO, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *, to: str | None = None,
                workspace_path: Path | None = None) -> MindEventsResult:
        from ..domain import mind_events

        first, last = mind_events.parse_span(day, to)
        return MindEventsResult(day=first.isoformat(), to=last.isoformat(),
                                events=mind_events.events_of_day(_resolve(workspace, workspace_path), first, last))


class MindHeldTool(Tool):
    name = "mind_held"
    description = "What the permission gate holds now: each held event, the rule that holds it and when it is judged again"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None, *, workspace_path: Path | None = None) -> MindHeldResult:
        from ..domain import mind_events

        return MindHeldResult(held=mind_events.held_now(_resolve(workspace, workspace_path)))


class MindLooksTool(Tool):
    name = "mind_looks"
    description = (
        "The reminder agent's look rounds on one day, newest first: each round's AI call and story, and what came of "
        "each reminder it read again"
    )
    params = {"day": _DAY, "to": _TO, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *, to: str | None = None,
                workspace_path: Path | None = None) -> MindLooksResult:
        from ..domain import mind_events

        first, last = mind_events.parse_span(day, to)
        return MindLooksResult(day=first.isoformat(), to=last.isoformat(),
                               rounds=mind_events.looks_of_day(_resolve(workspace, workspace_path), first, last))


@dataclass
class MindWakesResult:
    day: str = ""
    to: str = ""
    # Newest first: each wake of the time trigger, with the gate's answer, what the turn was shown and decided, its
    # message and what became of it, the person's answer and the owner's note
    wakes: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindExtractionRunsResult:
    day: str = ""
    to: str = ""
    # Newest first: each run of memory extraction, with the exchanges it read, its edits and the owner's note
    runs: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindNoteResult:
    kind: str = ""
    record_id: int = 0
    verdict: str = ""
    words: str = ""


class MindWakesTool(Tool):
    name = "mind_wakes"
    description = (
        "The wakes of Hiro's time trigger on one day, newest first: for each person's wake, what the permission gate "
        "answered before any AI call, what the initiation turn was shown, whether Hiro spoke or stayed quiet and "
        "why, the message with what became of it, the person's answer, and the owner's note"
    )
    params = {"day": _DAY, "to": _TO, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *, to: str | None = None,
                workspace_path: Path | None = None) -> MindWakesResult:
        from ..domain import mind_events

        first, last = mind_events.parse_span(day, to)
        return MindWakesResult(day=first.isoformat(), to=last.isoformat(),
                               wakes=mind_events.wakes_of_day(_resolve(workspace, workspace_path), first, last))


class MindExtractionRunsTool(Tool):
    name = "mind_extraction_runs"
    description = (
        "Memory extraction's runs on one day, newest first: the exchanges each run read, what it was given, what "
        "became of each edit it returned, its AI call, and the owner's note"
    )
    params = {"day": _DAY, "to": _TO, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *, to: str | None = None,
                workspace_path: Path | None = None) -> MindExtractionRunsResult:
        from ..domain import mind_events

        first, last = mind_events.parse_span(day, to)
        return MindExtractionRunsResult(
            day=first.isoformat(), to=last.isoformat(),
            runs=mind_events.extraction_runs_of_day(_resolve(workspace, workspace_path), first, last))


class MindNoteTool(Tool):
    name = "mind_note"
    description = (
        "Leave the owner's note on a wake of the time trigger or a run of memory extraction: right or wrong, and a "
        "few words. The note is kept with its record"
    )
    params = {
        "kind": ToolParam(str, "What the note is on: wake or run"),
        "record_id": ToolParam(int, "The record's number, as the wakes and the runs give it"),
        "verdict": ToolParam(str, "right or wrong"),
        "words": ToolParam(str, "A few words (optional)", required=False),
        "workspace": _WORKSPACE,
    }

    def execute(self, kind: str, record_id: int, verdict: str, words: str | None = None,
                workspace: str | None = None, *, workspace_path: Path | None = None) -> MindNoteResult:
        from ..domain import mind_records

        said = " ".join(str(words or "").split())
        mind_records.set_note(_resolve(workspace, workspace_path), kind, int(record_id), verdict, said)
        return MindNoteResult(kind=kind, record_id=int(record_id), verdict=verdict, words=said)
