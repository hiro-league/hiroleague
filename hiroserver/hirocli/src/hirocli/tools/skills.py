"""Read a skill (Hiro Row 1 - Mind B): the one tool the skills give Hiro, available always.

Every turn shows Hiro one line per skill; this reads one skill's text in full, when Hiro picks it. The skill then
stays in use through the conversation: the next turns load its text by themselves (``services/skills/in_use.py``
reads this call from the chat). Naming no skill puts the skill in use down.

It only reads: it writes nothing and makes no AI call.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from hiro_commons.log import Logger

from ..services.skills.in_use import SKILL_PARAM, TOOL_NAME
from .base import Tool, ToolParam
from .rights import ToolRight

log = Logger.get("SKILLS")


@dataclass
class SkillReadResult:
    """A skill's text to act on, or ``note`` alone: the skill was put down, or there is no such skill."""

    skill: str = ""
    text: str = ""
    note: str = ""


class SkillReadTool(Tool):
    name = TOOL_NAME
    # Whoever may talk to Hiro: a skill is how Hiro talks, and holds nothing of a person's
    right = ToolRight("assistant", "talk")
    available_to_hiro = "always"
    surfaces = frozenset({"http"})
    shown_as = "Skills"
    shown_help = "Hiro reads one of its skills in full when it picks it, and puts it down when it is done."
    description = (
        "Read one of your skills in full before you act on it: name it in `skill`, as your list of skills gives it. "
        "It then stays in use through the conversation and gives it its aim. Name no skill to put down the one in "
        "use, when the person resists or you have enough."
    )
    params = {
        SKILL_PARAM: ToolParam(str, "The skill's name, as your list of skills gives it; empty to put down the skill "
                                    "in use", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, skill: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> SkillReadResult:
        from ..runtime.preferences_runtime import preferences_runtime_for
        from ..services.skills import registry

        wanted = (skill or "").strip()
        if not wanted:
            log.info("Skills: Hiro put the skill in use down")
            return SkillReadResult(note="No skill is in use now: follow the person.")
        path = workspace_path if workspace_path is not None else _resolve(workspace)
        skills = registry.load(path) if registry.on(preferences_runtime_for(path).current) else []
        found = registry.find(skills, wanted)
        if found is None:
            names = ", ".join(s.name for s in skills)
            log.info(f"Skills: Hiro asked for {wanted!r}, which is no skill", known=len(skills))
            return SkillReadResult(note=f"There is no skill named {wanted!r}. " + (
                f"Your skills: {names}." if names else "You have no skill now."))
        log.info(f"Skills: Hiro read {found.name} — it is in use from here", skill=found.id)
        return SkillReadResult(skill=found.name, text=found.text,
                               note="This skill is now in use: it stays with you through the conversation.")


class WakeSkillReadTool(SkillReadTool):
    """``skill_read`` as a wake is offered it (the initiation turn): it only reads a skill, by name.

    A fix: a wake has no skill in use to put down (the skill it follows is the one it reads in that turn), and the
    put-down's answer, "follow the person", says nothing to a turn nobody wrote to. Wakes on Claude called it with no
    skill again and again, a whole AI call each time. Here the name is required, and a call without one is told to
    write its answer. Never registered with Hiro's tools: the agent manager hands it to the initiation turn alone."""

    description = (
        "Read one of your skills in full, only when you will write your message with it: name it in `skill`, as "
        "your list of skills gives it. With no skill to follow, don't call this: write your answer."
    )
    params = {
        SKILL_PARAM: ToolParam(str, "The skill's name, as your list of skills gives it", required=True),
        "workspace": SkillReadTool.params["workspace"],
    }

    def execute(self, skill: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> SkillReadResult:
        if not (skill or "").strip():
            log.info("Skills: a wake asked for no skill — told to write its answer")
            return SkillReadResult(note="Nothing was read: this reads a skill by its name only. You follow no skill "
                                        "now. Don't call skill_read again: write your answer.")
        return super().execute(skill, workspace, workspace_path=workspace_path)


def _resolve(workspace: str | None) -> Path:
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)
