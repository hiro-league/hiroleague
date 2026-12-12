"""Read a skill (Hiro Row 1 - Mind B): the one tool the skills give Hiro, available always, in a reply and a wake.

Every turn lists Hiro's skills; this reads one skill's text in full, when Hiro picks it. The skill is then loaded for
the rest of the conversation: code keeps the conversation's set (``services/skills/loaded.py``), and the text stays
in the history at the message where it was read. A second read, in the same turn or a later one, answers that it is
already loaded.

It answers in plain text (the model reads its answer as it is): a first read, already loaded, or no such skill. It
writes nothing and makes no AI call: the turn's end marks the person's message with what it loaded.
"""

from __future__ import annotations

from pathlib import Path

from hiro_commons.log import Logger

from ..services.skills.loaded import SKILL_PARAM, TOOL_NAME
from .base import Tool, ToolParam
from .rights import ToolRight

log = Logger.get("SKILLS")


class SkillReadTool(Tool):
    name = TOOL_NAME
    # Whoever may talk to Hiro: a skill is how Hiro talks, and holds nothing of a person's
    right = ToolRight("assistant", "talk")
    available_to_hiro = "always"
    surfaces = frozenset({"http"})
    shown_as = "Skills"
    shown_help = "Hiro reads one of its skills in full when it picks it."
    description = (
        "Read one of your skills in full: its text says how to act on it. Name it in `skill`, as your list of skills "
        "gives it. A skill you read stays with you for the rest of the conversation."
    )
    params = {
        SKILL_PARAM: ToolParam(str, "The skill's name, as your list of skills gives it", required=True),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, skill: str = "", workspace: str | None = None, *,
                workspace_path: Path | None = None) -> str:
        """The skill's answer as the model reads it: plain text, never a result object (a fix: the model read the
        result's printed dataclass on one line)."""
        from ..runtime.preferences_runtime import preferences_runtime_for
        from ..services.skills import loaded, registry

        wanted = (skill or "").strip()
        path = workspace_path if workspace_path is not None else _resolve(workspace)
        skills = registry.load(path) if registry.on(preferences_runtime_for(path).current) else []
        found = registry.find(skills, wanted)
        if found is None:
            log.info(f"Skills: Hiro asked for {wanted!r}, which is no skill", known=len(skills))
            missing = f'There is no skill named "{wanted}".'
            return f"{missing} Your skills: {', '.join(s.name for s in skills)}." if skills else missing
        turn = loaded.current()
        if turn is not None and turn.has(found.id):
            log.info(f"Skills: Hiro read {found.name} again — it is already loaded in this conversation",
                     skill=found.id)
            return (f"{found.name} is already loaded in this conversation: its text is earlier in the conversation, "
                    "where it was read.")
        if turn is not None:
            turn.add(found.id)
        log.info(f"Skills: Hiro read {found.name} — it is loaded for the rest of the conversation", skill=found.id)
        return f"Skill: {found.name}. It stays with you for the rest of this conversation.\n\n{found.text}"


def _resolve(workspace: str | None) -> Path:
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)
