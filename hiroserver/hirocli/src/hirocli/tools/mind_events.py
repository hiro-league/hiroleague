"""The Events page's reads (Hiro Row 1 - Mind A): one tool each for the events of a day, what the gate holds now, the
wake-ups of a day and the reminder agent's look rounds of a day. The reads are ``domain/mind_events.py``'s.

For debugging Hiro's parts: the admin's Events page reads them. Not Hiro's tools (``available_to_hiro`` stays
"never").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .base import Tool, ToolParam

_DAY = ToolParam(str, "The house's day, YYYY-MM-DD (default: today)", required=False)
_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)


def _resolve(workspace: str | None, workspace_path: Path | None) -> Path:
    if workspace_path is not None:
        return workspace_path
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


@dataclass
class MindEventsResult:
    day: str = ""  # the house's day read, YYYY-MM-DD
    # Newest first: each event the hub received, with what the gate did each time and each part's work on it
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindHeldResult:
    # The first held first: each held event, the rule that holds it and when it is judged again
    held: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindWakeUpsResult:
    day: str = ""
    # The earliest first: what ran that day, then (today) what still waits
    wake_ups: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MindLooksResult:
    day: str = ""
    # Newest first: each round of next looks, with what came of each reminder
    rounds: list[dict[str, Any]] = field(default_factory=list)


class MindEventsTool(Tool):
    name = "mind_events"
    description = (
        "The events Hiro's event hub received on one day (a person's message, a due reminder, a reminder check-in), "
        "newest first: what each carries, who chose its moment, what the permission gate did each time it judged it "
        "(every rule in order and its answer), where it went, how it ended, and each part's work on it"
    )
    params = {"day": _DAY, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> MindEventsResult:
        from ..domain import mind_events

        picked = mind_events.parse_day(day)
        return MindEventsResult(day=picked.isoformat(),
                                events=mind_events.events_of_day(_resolve(workspace, workspace_path), picked))


class MindHeldTool(Tool):
    name = "mind_held"
    description = "What the permission gate holds now: each held event, the rule that holds it and when it is judged again"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None, *, workspace_path: Path | None = None) -> MindHeldResult:
        from ..domain import mind_events

        return MindHeldResult(held=mind_events.held_now(_resolve(workspace, workspace_path)))


class MindWakeUpsTool(Tool):
    name = "mind_wake_ups"
    description = (
        "The scheduler's wake-ups on one day: what ran (when, for what, set by which part, what it set off) and, "
        "today, what still waits"
    )
    params = {"day": _DAY, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> MindWakeUpsResult:
        from ..domain import mind_events

        picked = mind_events.parse_day(day)
        return MindWakeUpsResult(day=picked.isoformat(),
                                 wake_ups=mind_events.wake_ups_of_day(_resolve(workspace, workspace_path), picked))


class MindLooksTool(Tool):
    name = "mind_looks"
    description = (
        "The reminder agent's look rounds on one day, newest first: each round's AI call and story, and what came of "
        "each reminder it read again"
    )
    params = {"day": _DAY, "workspace": _WORKSPACE}

    def execute(self, day: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> MindLooksResult:
        from ..domain import mind_events

        picked = mind_events.parse_day(day)
        return MindLooksResult(day=picked.isoformat(),
                               rounds=mind_events.looks_of_day(_resolve(workspace, workspace_path), picked))
