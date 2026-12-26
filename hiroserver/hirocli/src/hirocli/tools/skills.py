"""Taking a skill up and leaving it (Hiro Row 1 - Mind B; the harness plan, phase 1): the two tools the skills give
Hiro. Only Hiro uses them, by its own judgment: code never picks a skill, nor leaves one.

- ``skill_read``, in a reply and a wake: every turn lists Hiro's skills; this reads one skill's text in full, when
  Hiro picks it. In a reply the skill is then in use until Hiro leaves it or the conversation goes quiet, and its text
  stays in the history at the message where it was read. What Hiro knows about the person for it comes with its text,
  since that reply's context was built before it. In a wake it is read for the message Hiro may write, and every fact is
  shown already.
- ``skill_leave``, in a reply: a skill in use is over for now, with why and where it stopped, which its status keeps
  for coming back to it.

What Hiro knows for a skill it isn't using is read with ``look_up`` (``tools/look_up.py``).

They answer in plain text (the model reads their answer as it is), write nothing and make no AI call: they change the
running turn's set (``services/skills/loaded.py``), which the reply's end writes down (``runtime/agent_manager.py``).
Nothing already sent to the model changes inside a reply: a leave shows from the next message on.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from hiro_commons.log import Logger

from ..domain.skill_uses import Leave
from ..services.skills.loaded import LEAVE_TOOL_NAME, SKILL_PARAM, TOOL_NAME, TurnLoads
from ..services.skills.registry import Skill
from .base import Tool, ToolParam
from .rights import ToolRight
from .rights import current as acting_now

log = Logger.get("SKILLS")

# Why Hiro leaves a skill (``domain/skill_uses.WHY_WORDS`` holds the words for each)
Why = Literal["lost_interest", "interrupted", "nothing_left", "its_text_says_done"]

_SKILL_WORDS = "The skill's name, as your list of skills gives it"
_READ = "Read one of your skills in full: its text says how to act on it. Name it in `skill`, as your list of skills gives it. "
# How long a skill read stays: a wake has no leaving, so its words are its own
_STAYS = "until you leave it"
_STAYS_IN_A_WAKE = "for the rest of this conversation"


class SkillReadTool(Tool):
    name = TOOL_NAME
    # Whoever may talk to Hiro: a skill is how Hiro talks, and holds nothing of a person's
    right = ToolRight("assistant", "talk")
    available_to_hiro = "always"
    built_in = True
    surfaces = frozenset({"http"})
    shown_as = "Read a skill"
    shown_help = "Hiro reads one of its skills in full when it picks it."
    description = f"{_READ}A skill you read stays with you until you leave it with `{LEAVE_TOOL_NAME}`."
    params = {
        SKILL_PARAM: ToolParam(str, _SKILL_WORDS, required=True),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, skill: str = "", workspace: str | None = None, *,
                workspace_path: Path | None = None) -> str:
        """The skill's answer as the model reads it: plain text, never a result object (a fix: the model read the
        result's printed dataclass on one line)."""
        from ..services.skills import loaded, registry

        wanted = (skill or "").strip()
        path = workspace_path if workspace_path is not None else _resolve(workspace)
        skills = _skills(path)
        found = registry.find(skills, wanted)
        if found is None:
            log.info(f"Skills: Hiro asked for {wanted!r}, which is no skill", known=len(skills))
            missing = f'There is no skill named "{wanted}".'
            return f"{missing} Your skills: {', '.join(s.name for s in skills)}." if skills else missing
        turn = loaded.current()
        if turn is not None and turn.has(found.id):
            log.info(f"Skills: Hiro read {found.name} again — it is already in use in this conversation",
                     skill=found.id)
            return (f"{found.name} is already loaded in this conversation: its text is earlier in the conversation, "
                    "where it was read.")
        if turn is not None:
            turn.add(found.id)
        known = _known_for(path, found, turn)
        log.info(f"Skills: Hiro read {found.name}", skill=found.id)
        stays = _STAYS_IN_A_WAKE if turn is not None and turn.wake else _STAYS
        return "\n\n".join(part for part in (f"Skill: {found.name}. It stays with you {stays}.", found.text, known)
                           if part)


class WakeSkillReadTool(SkillReadTool):
    """``skill_read`` as a wake is offered it: Hiro only reads there, so nothing speaks of leaving. Not a command of
    its own: the wake's graph holds it in the tool's place."""

    description = f"{_READ}A skill you read stays with you for the rest of the conversation."


class SkillLeaveTool(Tool):
    name = LEAVE_TOOL_NAME
    right = ToolRight("assistant", "talk")
    available_to_hiro = "always"
    built_in = True
    surfaces = frozenset({"http"})
    shown_as = "Leave a skill"
    shown_help = "Hiro leaves a skill it no longer follows, and notes where it stopped."
    description = (
        "Leave a skill in use, in the turn you stop following it: the person has lost interest in it, it was interrupted "
        "before it was finished, it has nothing left to do, or its text says it is done. Call it before you write your "
        "reply. The skill's text then leaves the conversation, and what you write in `where` is kept in its status, for "
        "coming back to it."
    )
    params = {
        SKILL_PARAM: ToolParam(str, _SKILL_WORDS, required=True),
        "why": ToolParam(Why, "lost_interest, interrupted, nothing_left or its_text_says_done",  # type: ignore[arg-type]
                         required=True),
        "where": ToolParam(str, "Where it stopped, for coming back to it: what you were doing or asking, and what is "
                                "still left. A few plain sentences.", required=True),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, skill: str = "", why: str = "", where: str = "", workspace: str | None = None, *,
                workspace_path: Path | None = None) -> str:
        from ..services.skills import loaded, registry

        wanted = (skill or "").strip()
        found = registry.find(_skills(workspace_path if workspace_path is not None else _resolve(workspace)), wanted)
        if found is None:
            log.info(f"Skills: Hiro would leave {wanted!r}, which is no skill")
            return f'There is no skill named "{wanted}".'
        turn = loaded.current()
        if turn is None or not turn.has(found.id):
            log.info(f"Skills: Hiro would leave {found.name}, which isn't in use", skill=found.id)
            return f"{found.name} isn't in use in this conversation."
        turn.leave(found.id, Leave(why, where))
        log.info(f"Skills: Hiro left {found.name}", skill=found.id, why=why)
        return (f"{found.name} is left. Its text leaves the conversation from your next message, and where it stopped "
                "is kept in its status.")


def _known_for(workspace_path: Path, skill: Skill, turn: TurnLoads | None) -> str:
    """What Hiro knows about the turn's person for a skill a reply just took up, as the replies after it show it (""
    outside a reply, and with nothing known)."""
    from ..domain import person_memory
    from ..runtime.agent_graph.wake_prompt import about_section
    from ..services.skills import facts

    acting = acting_now()
    if turn is None or turn.wake or acting is None or not acting.user_id or not turn.character_id:
        return ""
    known = facts.headings(person_memory.about(workspace_path, acting.user_id, turn.character_id), [skill],
                           most=facts.IN_A_REPLY)
    return about_section(acting.name, known, datetime.now().astimezone().date(), looks_up=turn.looks_up) or ""


def _skills(workspace_path: Path) -> list:
    """The skills Hiro has now: none while they are off."""
    from ..runtime.preferences_runtime import preferences_runtime_for
    from ..services.skills import registry

    return registry.for_hiro(workspace_path) if registry.on(preferences_runtime_for(workspace_path).current) else []


def _resolve(workspace: str | None) -> Path:
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)
