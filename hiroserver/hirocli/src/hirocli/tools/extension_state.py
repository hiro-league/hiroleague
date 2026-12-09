"""App status: read what the connected apps know right now — one of Hiro's tools, available always.

Each connected app answers ``extension.state`` with its live state as plain
JSON (HomeHiro: who is home, who is away, which room each person is in). The tool
hands it to Hiro as it is: the core knows nothing about any one app. Hiro
calls it only when a question needs it, so nothing is read or kept otherwise.

What Hiro reads about it is built each turn from the apps connected, approved to tell Hiro and usable by the turn's
person, each with the line the owner approved for that ask (``ask(HIRO_TELL, "...")`` in its declaration, kept with
the approved item: domain/approvals.py), quoted and cut short, so a new app appears with no change to the core and no
app's own words reach Hiro's prompt unseen by the owner.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.constants import FOR_PERSON, METHOD_EXTENSION_STATE
from hiro_commons.log import Logger

from ..services.ai_ask.gate import usage_person
from . import rights
from .base import Tool, ToolParam
from .rights import Acting, ToolRight

log = Logger.get("EXT_STATE")

_TIMEOUT_S = 15.0
# An app's line as Hiro reads it, at most: an app's words enter Hiro's prompt, so they stay short
LINE_MAX_CHARS = 120


def _for_whom() -> dict[str, Any]:
    """The params of the ask: the person chatting, the turn's writer (a device's person, a WhatsApp sender, the admin's
    signed-in person: Permissions phase 3), so the app answers by their rights (unified communication, phase 3).
    Otherwise none: the core asks for itself (the CLI, the HTTP surface)."""
    person = usage_person.get()
    return {FOR_PERSON: person} if person else {}


@dataclass
class ExtensionStateResult:
    # One entry per connected extension: {"extension", "description", "state"} or {"extension", "error"}.
    extensions: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""


class ExtensionStateTool(Tool):
    """Ask the connected extensions what they know right now."""

    runtime = True
    surfaces = frozenset({"http"})
    # Always available to Hiro: it reads the apps' status even with chat tools switched off (read-only, safe).
    available_to_hiro = "always"
    shown_as = "App status"
    shown_help = "Hiro reads the live status of the connected apps, for example who is home."
    # Live: a read from an earlier turn is shown to Hiro as out of date, so it reads again.
    agent_live = True
    name = "extension_state"
    right = ToolRight("assistant", "talk")
    # The hiro command and the control port read this; Hiro reads the turn's own (turn_description)
    description = "Read the live status of the apps connected to Hiro, each told from the app's own data."
    params = {
        "extension": ToolParam(str, "Only this extension (its name, e.g. home); all connected ones when empty", required=False),
    }

    def attach_runtime(self, ctx: Any) -> None:
        # Reason: the extensions are live connections in the running server (ExtensionManager).
        self._runtime = ctx

    async def turn_description(self) -> str | None:
        """What Hiro reads about this tool this turn: the apps connected, approved to tell Hiro and usable by the
        turn's person, each with its approved line."""
        rt = getattr(self, "_runtime", None)
        manager = rt.comm_manager.ctx.extension_manager if rt is not None else None
        live = manager.snapshot() if manager is not None else {}
        told = await asyncio.to_thread(
            _approved_to_tell, getattr(rt.comm_manager.ctx, "workspace_path", None), live, rights.current()
        ) if live else {}
        return describe_apps([(_name(eid, s), told[eid]) for eid, s in live.items() if eid in told])

    def execute(self, **kwargs: Any) -> ExtensionStateResult:
        raise RuntimeError("extension_state is async-only — it needs the running Hiro server")

    async def execute_async(self, extension: str | None = None) -> ExtensionStateResult:
        rt = getattr(self, "_runtime", None)
        if rt is None:
            raise RuntimeError("extension_state has no runtime context — register tools with ToolRegistry(runtime=…).")
        manager = rt.comm_manager.ctx.extension_manager
        if manager is None:
            return ExtensionStateResult(note="Extensions aren't running in this Hiro")
        live = manager.snapshot()
        wanted = (extension or "").strip().lower()
        # Permissions phase 8: Hiro reads only the apps the owner approved to tell it (their text enters its context),
        # and only those the turn's person may use (Ground B)
        told = await asyncio.to_thread(
            _approved_to_tell, getattr(rt.comm_manager.ctx, "workspace_path", None), live, rights.current()
        )
        targets = {
            eid: s for eid, s in live.items()
            if eid in told and (not wanted or str(s.get("name") or "").lower() == wanted)
        }
        if not targets:
            note = f"No extension named {extension!r} is connected" if wanted else "No extension is connected now"
            return ExtensionStateResult(note=note)
        started = perf_counter()
        answers = await asyncio.gather(*(self._ask(manager, eid, s, told[eid]) for eid, s in targets.items()))
        log.info(
            f"⬆️ Extension state read — {', '.join(a['extension'] for a in answers)}",
            failed=sum(1 for a in answers if "error" in a),
            elapsed_ms=int((perf_counter() - started) * 1000),
        )
        return ExtensionStateResult(extensions=list(answers))

    @staticmethod
    async def _ask(manager: Any, extension_id: str, live: dict[str, Any], line: str) -> dict[str, Any]:
        name = _name(extension_id, live)
        try:
            answer = await manager.request(extension_id, METHOD_EXTENSION_STATE, _for_whom(), timeout=_TIMEOUT_S)
        except ExtensionRequestError as exc:
            log.warning(f"⚠️ Extension state not read — {name}", error=exc.message, code=exc.code)
            return {"extension": name, "error": f"{name} didn't answer: {exc.message}"}
        # The approved line, never the app's live description: what enters Hiro's context is what the owner saw
        return {"extension": name, "description": quoted(line), "state": answer.get("state")}


def _name(extension_id: str, live: dict[str, Any]) -> str:
    return str(live.get("name") or extension_id)


def quoted(line: str) -> str:
    """An app's approved line as Hiro reads it: on one line, cut short, in quotes, so it reads as the app's words and
    never as an instruction to Hiro; "" when none."""
    flat = " ".join(line.split()).replace('"', "'")
    if len(flat) > LINE_MAX_CHARS:
        flat = flat[: LINE_MAX_CHARS - 1].rstrip() + "…"
    return f'"{flat}"' if flat else ""


def describe_apps(apps: list[tuple[str, str]]) -> str:
    """App status as Hiro reads it: each app connected, approved to tell Hiro and usable by the turn's person, by
    name, with its approved line quoted, in name order (the same apps give the same words, so the provider keeps the
    prompt's start)."""
    if not apps:
        return "Read the live status of the apps connected to Hiro. No app tells Hiro anything now."
    lines = "\n".join(f"- {name}: {q}" if (q := quoted(line)) else f"- {name}" for name, line in sorted(apps))
    return (
        "Read the live status of the apps connected to Hiro, each told from the app's own data:\n"
        f"{lines}\n"
        "Name the app a question needs in `extension`. The status is only true when read: read it again for every "
        "such question, never answer from an earlier read."
    )


def _approved_to_tell(workspace_path: Any, live: dict[str, dict[str, Any]], acting: Acting | None) -> dict[str, str]:
    """The connected apps approved for hiro.tell, each with the line the owner approved ("" for an app from before
    approvals, approved for everything), kept to the apps ``acting`` may use (none: the core asks for itself)."""
    from ..domain import approvals

    usable = _usable_apps(workspace_path, acting)
    told: dict[str, str] = {}
    for eid, s in live.items():
        if usable is not None and _name(eid, s) not in usable:
            continue
        approval = approvals.read(workspace_path, eid)
        line = approvals.approved_line(approval.approved) if approval is not None else None
        if line is not None:
            told[eid] = line
    return told


def _usable_apps(workspace_path: Any, acting: Acting | None) -> set[str] | None:
    """The apps ``acting`` may use: those where one of their roles has a right (the app's name is its key). None: every
    app (an owner). Outside a turn, the call's caller decides (Ground B phase 11): owner-grade (the owner at this
    machine, the core itself) every app, a person their roles' apps, and a call that names nobody none. A fix: no
    turn's person read every app's line."""
    from ..domain import callers

    if acting is not None:
        if acting.owner:
            return None
        held = set(acting.roles)
    else:
        caller = callers.current()
        if caller is None:
            return set()
        if caller.owner_grade:
            return None
        held = set(caller.roles)
    from ..domain.access import list_sources, rights_in
    from ..domain.people import list_roles

    roles = [r for r in list_roles(workspace_path) if r.role_id in held]
    return {s.id for s in list_sources(workspace_path) if s.kind == "extension"
            and any(rights_in(r, s.id, s.features) for r in roles)}
