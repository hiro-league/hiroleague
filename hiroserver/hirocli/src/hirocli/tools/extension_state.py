"""App status: read what the connected apps know right now — one of Hiro's tools, available always.

Each connected app answers ``extension.state`` with its live state as plain
JSON (HomeHiro: who is home, who is away, which room each person is in). The tool
hands it to Hiro as it is: the core knows nothing about any one app. Hiro
calls it only when a question needs it, so nothing is read or kept otherwise.

What Hiro reads about it is built each turn from the apps connected and approved to tell Hiro, each with its own
line for that ask (``ask(HIRO_TELL, "...")`` in its declaration), so a new app appears with no change to the core.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.approvals import HIRO_TELL
from hiro_channel_sdk.constants import FOR_PERSON, METHOD_EXTENSION_STATE
from hiro_commons.log import Logger

from ..services.ai_usage.from_ledger import usage_person
from .base import Tool, ToolParam
from .rights import ToolRight

log = Logger.get("EXT_STATE")

_TIMEOUT_S = 15.0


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
        """What Hiro reads about this tool this turn: the apps connected and approved to tell Hiro, each with its own
        line for that ask."""
        rt = getattr(self, "_runtime", None)
        manager = rt.comm_manager.ctx.extension_manager if rt is not None else None
        live = manager.snapshot() if manager is not None else {}
        told = await asyncio.to_thread(_approved_to_tell, getattr(rt.comm_manager.ctx, "workspace_path", None), list(live)) if live else set()
        return describe_apps([(str(s.get("name") or eid), tell_line(s.get("info") or {})) for eid, s in live.items() if eid in told])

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
        # Permissions phase 8: Hiro reads only the apps the owner approved to tell it (their text enters its context)
        told = await asyncio.to_thread(_approved_to_tell, getattr(rt.comm_manager.ctx, "workspace_path", None), list(live))
        targets = {
            eid: s for eid, s in live.items()
            if eid in told and (not wanted or str(s.get("name") or "").lower() == wanted)
        }
        if not targets:
            note = f"No extension named {extension!r} is connected" if wanted else "No extension is connected now"
            return ExtensionStateResult(note=note)
        started = perf_counter()
        answers = await asyncio.gather(*(self._ask(manager, eid, s) for eid, s in targets.items()))
        log.info(
            f"⬆️ Extension state read — {', '.join(a['extension'] for a in answers)}",
            failed=sum(1 for a in answers if "error" in a),
            elapsed_ms=int((perf_counter() - started) * 1000),
        )
        return ExtensionStateResult(extensions=list(answers))

    @staticmethod
    async def _ask(manager: Any, extension_id: str, live: dict[str, Any]) -> dict[str, Any]:
        info = live.get("info") or {}
        name = str(live.get("name") or extension_id)
        try:
            answer = await manager.request(extension_id, METHOD_EXTENSION_STATE, _for_whom(), timeout=_TIMEOUT_S)
        except ExtensionRequestError as exc:
            log.warning(f"⚠️ Extension state not read — {name}", error=exc.message, code=exc.code)
            return {"extension": name, "error": f"{name} didn't answer: {exc.message}"}
        return {"extension": name, "description": str(info.get("description") or ""), "state": answer.get("state")}


def tell_line(info: dict[str, Any]) -> str:
    """An app's own line for what it tells Hiro: the ``why`` of its ``hiro.tell`` ask; an app that declares no asks
    (approved for everything) gives its description instead."""
    for ask in info.get("asks") or []:
        if isinstance(ask, dict) and ask.get("permission") == HIRO_TELL:
            return str(ask.get("why") or "").strip()
    return str(info.get("description") or "").strip()


def describe_apps(apps: list[tuple[str, str]]) -> str:
    """App status as Hiro reads it: each app connected and approved to tell Hiro, by name, with its own line, in name
    order (the same apps give the same words, so the provider keeps the prompt's start)."""
    if not apps:
        return "Read the live status of the apps connected to Hiro. No app tells Hiro anything now."
    lines = "\n".join(f"- {name}: {line}" if line else f"- {name}" for name, line in sorted(apps))
    return (
        "Read the live status of the apps connected to Hiro, each told from the app's own data:\n"
        f"{lines}\n"
        "Name the app a question needs in `extension`. The status is only true when read: read it again for every "
        "such question, never answer from an earlier read."
    )


def _approved_to_tell(workspace_path: Any, extension_ids: list[str]) -> set[str]:
    """The connected apps approved for hiro.tell (an app from before approvals, approved for everything, too)."""
    from hiro_channel_sdk.approvals import CORE_ASKS

    from ..domain import approvals

    permission = CORE_ASKS[METHOD_EXTENSION_STATE]
    told: set[str] = set()
    for eid in extension_ids:
        approval = approvals.read(workspace_path, eid)
        if approval is not None and approvals.covers(approval.approved, permission):
            told.add(eid)
    return told
