"""``preferences_update``: a change to a workspace's preferences, made by its running core.

The running core is the one writer of its preferences. The ``hiro`` command, in another process, hands its change
here through the control port (``runtime/preferences_runtime.py``, ``_CoreHoldsThem``), so the core's own copy holds
it and its next save keeps it. The command has checked the change against the same rules before sending it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import Tool, ToolParam


@dataclass
class PreferencesUpdateResult:
    paths: list[str] = field(default_factory=list)


class PreferencesUpdateTool(Tool):
    # Only the port: the command's way to the running core. The admin and Hiro change preferences in the core itself.
    surfaces = frozenset({"http"})
    runtime = True
    name = "preferences_update"
    description = "Change preferences by dot-path in the running core, their one writer"
    params = {
        "edits": ToolParam(dict, "Each preference's dot-path and its new value"),
    }

    def attach_runtime(self, ctx: Any) -> None:
        # Reason: the change is made on the running core's own copy (ServerContext.preferences).
        self._runtime = ctx

    def execute(self, edits: dict[str, Any]) -> PreferencesUpdateResult:
        rt = getattr(self, "_runtime", None)
        if rt is None:
            raise RuntimeError("preferences_update needs the running Hiro server (it changes the core's own copy)")
        rt.comm_manager.ctx.preferences.update_many(edits)
        return PreferencesUpdateResult(paths=sorted(edits))
