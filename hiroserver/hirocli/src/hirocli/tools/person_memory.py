"""What Hiro knows about a person (Hiro Row 1 - Mind B): list, correct, remove. The one way to the two new memories
(what is known, skill by skill, and short-term memory) for the admin's Memories page and the terminal; the store is
``domain/person_memory.py``.

Not Hiro's tools (``available_to_hiro`` stays "never"): memory has no tool, it is read at the start of a turn and
written after it by memory extraction. A correction here is in the next turn with no more work, since every turn reads
the store.

``person_memory_skills`` reads the skills as they stand for one person: each skill's index line, its status for them,
its text and its record with them (``services/skills``, ``domain/skill_records.py``). It only reads.

A person is named by their id in the family list, or their name. Their memories are kept per character: with no
character named, the house's default one (Hiro).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger

from .base import Tool, ToolParam

log = Logger.get("TOOLS.PERSON_MEMORY")

_PERSON = ToolParam(str, "The person: their id in the family list, or their name")
_CHARACTER = ToolParam(str, "The character whose memories these are (default: the house's default one)", required=False)
_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)
_WHAT = "fact, group or item"


@dataclass
class PersonMemoryPeopleResult:
    # The family list, in its order: each person's id and name
    people: list[dict[str, str]] = field(default_factory=list)


@dataclass
class PersonMemoryResult:
    """What Hiro knows about one person on ``today``: their groups in order, each with its skill and its facts, the
    ``skills`` those are shown under (``registry.standing``: id, name, and on, off or gone), and what is on their
    mind, the last spoken of first. The items that are over (closed, expired or left past the size limit) are apart in
    ``over``, the last ended first: kept to be seen, never read in a turn."""

    person_id: str = ""
    name: str = ""
    character_id: str = ""
    today: str = ""  # the house's day the items' states were read on, YYYY-MM-DD
    skills: list[dict[str, Any]] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    over: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PersonSkillsResult:
    """Hiro's skills as they stand for one person: each with when it applies, its status for them (the line every
    turn of theirs shows), its text, and its record with them, the newest first. None while memory is off: the skills
    follow memory's own setting."""

    person_id: str = ""
    name: str = ""
    character_id: str = ""
    skills: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class _Whose:
    """The person a call is about, and where their memories are."""

    workspace_path: Path
    person_id: str
    name: str
    user_id: int | None  # None: they never talked to Hiro, so nothing is known
    character_id: str
    today: str


def _resolve(workspace: str | None, workspace_path: Path | None) -> Path:
    if workspace_path is not None:
        return workspace_path
    from ..domain.workspace import resolve_workspace

    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


def _whose(person: str, character: str | None, workspace: str | None, workspace_path: Path | None) -> _Whose:
    from ..domain import people
    from ..domain.character import default_character_id
    from ..domain.data_store import chat_user_of
    from ..domain.mind_events import house_today
    from ..domain.person_memory import NotThere
    from ..domain.talkers import owner_person

    path = _resolve(workspace, workspace_path)
    everyone = people.list_people(path)
    wanted = (person or "").strip()
    found = next((p for p in everyone if p.person_id == wanted), None) or next(
        (p for p in everyone if p.name.lower() == wanted.lower()), None)
    if found is None:
        raise NotThere("This person is not in the family list.")
    first_owner = owner_person(everyone)
    return _Whose(
        workspace_path=path, person_id=found.person_id, name=found.name,
        user_id=chat_user_of(path, found.person_id, owner=first_owner is not None and first_owner.person_id == found.person_id),
        character_id=(character or "").strip() or default_character_id(path), today=house_today().isoformat())


def _known(who: _Whose) -> PersonMemoryResult:
    from ..domain import person_memory
    from ..services.skills import registry

    result = PersonMemoryResult(person_id=who.person_id, name=who.name, character_id=who.character_id, today=who.today)
    if who.user_id is not None:
        result.groups = [g.model_dump() for g in person_memory.about(who.workspace_path, who.user_id, who.character_id)]
        result.items = [i.model_dump()
                        for i in person_memory.items(who.workspace_path, who.user_id, who.character_id, who.today)]
        result.over = [i.model_dump()
                       for i in person_memory.over(who.workspace_path, who.user_id, who.character_id, who.today)]
    result.skills = [dict(s) for s in registry.standing(who.workspace_path, {g["skill"] for g in result.groups})]
    return result


def _user(who: _Whose) -> int:
    from ..domain.person_memory import NotThere

    if who.user_id is None:
        raise NotThere("Hiro knows nothing about this person yet.")
    return who.user_id


class PersonMemoryPeopleTool(Tool):
    name = "person_memory_people"
    description = "The people Hiro may know something about: the family list, each person's id and name"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None, *, workspace_path: Path | None = None) -> PersonMemoryPeopleResult:
        from ..domain import people

        return PersonMemoryPeopleResult(people=[{"person_id": p.person_id, "name": p.name}
                                                for p in people.list_people(_resolve(workspace, workspace_path))])


class PersonMemoryListTool(Tool):
    name = "person_memory_list"
    description = (
        "What Hiro knows about one person: their lasting facts (in groups, each under one of Hiro's skills) and "
        "short-term memory (what is "
        "on their mind: each item's kind, weight, its own date, the day they last spoke of it, the day it stops "
        "mattering, and whether its outcome is known), and the items that are over (closed, expired or left past "
        "the size limit), kept a while to be seen"
    )
    params = {"person": _PERSON, "character": _CHARACTER, "workspace": _WORKSPACE}

    def execute(self, person: str, character: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> PersonMemoryResult:
        return _known(_whose(person, character, workspace, workspace_path))


class PersonMemorySkillsTool(Tool):
    name = "person_memory_skills"
    description = (
        "Hiro's skills as they stand for one person: each skill's name, when it applies, its status for them, its "
        "text, and the questions it asked them (when each was asked, and whether it is open, answered or refused)"
    )
    params = {"person": _PERSON, "character": _CHARACTER, "workspace": _WORKSPACE}

    def execute(self, person: str, character: str | None = None, workspace: str | None = None, *,
                workspace_path: Path | None = None) -> PersonSkillsResult:
        from ..domain import person_memory, skill_records, skill_uses
        from ..domain.mind_events import house_today
        from ..runtime.preferences_runtime import preferences_runtime_for
        from ..services.skills import registry, status

        who = _whose(person, character, workspace, workspace_path)
        result = PersonSkillsResult(person_id=who.person_id, name=who.name, character_id=who.character_id)
        if not registry.on(preferences_runtime_for(who.workspace_path).current):
            return result
        known = who.user_id is not None
        about = person_memory.about(who.workspace_path, who.user_id, who.character_id) if known else []
        record = skill_records.entries(who.workspace_path, who.user_id, who.character_id) if known else []
        ended = skill_uses.last_ended(skill_uses.of_person(who.workspace_path, who.user_id, who.character_id)
                                      if known else [])
        # Every skill there is, one switched off too: its questions and what is known for it are kept
        for skill in registry.load(who.workspace_path):
            own = [e for e in record if e.skill == skill.id]
            result.skills.append({
                "id": skill.id, "name": skill.name, "when": skill.when, "text": skill.text, "built_in": skill.built_in,
                "status": status.status_line(
                    status.Standing(record=own, about=[g for g in about if g.skill == skill.id],
                                    ended=ended.get(skill.id)), house_today()),
                "record": [{"id": e.id, "what": e.what, "started_at": e.started_at, "ended": e.ended,
                            "ended_at": e.ended_at} for e in reversed(own)],
            })
        return result


# -- correct ------------------------------------------------------------------------------------------------------------


def _to_skill(who: _Whose, named: str | None) -> str:
    """The id of the skill a correction names, "" for none (what is corrected keeps its own). Refused for one that
    isn't there: a skill whose file was taken away takes nothing new."""
    from ..domain.person_memory import PersonMemoryError
    from ..services.skills import registry

    if not (named or "").strip():
        return ""
    found = registry.find(registry.load(who.workspace_path), named or "")
    if found is None:
        raise PersonMemoryError("This skill is no longer there.")
    return found.id


def _correct_fact(who: _Whose, item_id: int, *, text: str | None, group: str | None, skill: str | None,
                  **_: Any) -> None:
    from ..domain import person_memory

    person_memory.correct_fact(who.workspace_path, _user(who), who.character_id, item_id, fact=text or "",
                               group=group or "", skill=_to_skill(who, skill))


def _correct_group(who: _Whose, item_id: int, *, name: str | None, into: int | None, skill: str | None,
                   **_: Any) -> None:
    from ..domain import person_memory

    if into is not None:
        person_memory.merge_group(who.workspace_path, _user(who), who.character_id, item_id, into)
    else:
        person_memory.rename_group(who.workspace_path, _user(who), who.character_id, item_id, name or "",
                                   skill=_to_skill(who, skill))


def _correct_item(who: _Whose, item_id: int, *, text: str | None, kind: str | None, weight: str | None,
                  date: str | None, until: str | None, **_: Any) -> None:
    from ..domain import person_memory

    person_memory.correct_item(who.workspace_path, _user(who), who.character_id, item_id, kind=kind or "",
                               what=text or "", weight=weight or "", own_date=date or "", matters_until=until or "",
                               today=who.today)


def _remove_fact(who: _Whose, item_id: int) -> None:
    from ..domain import person_memory

    person_memory.remove_fact(who.workspace_path, _user(who), who.character_id, item_id)


def _remove_item(who: _Whose, item_id: int) -> None:
    from ..domain import person_memory

    person_memory.remove_item(who.workspace_path, _user(who), who.character_id, item_id, who.today)


# What can be corrected and what can be removed, by what it is
_CORRECT: dict[str, Callable[..., None]] = {"fact": _correct_fact, "group": _correct_group, "item": _correct_item}
_REMOVE: dict[str, Callable[[_Whose, int], None]] = {"fact": _remove_fact, "item": _remove_item}


def _one_of(table: dict[str, Any], what: str) -> Any:
    from ..domain.person_memory import PersonMemoryError

    found = table.get((what or "").strip().lower())
    if found is None:
        raise PersonMemoryError(f"This is done to a {' or a '.join(table)}.")
    return found


class PersonMemoryCorrectTool(Tool):
    name = "person_memory_correct"
    description = (
        "Correct what Hiro knows about one person: a fact's words, skill and group; a group's name and skill, or its "
        "merge into another group; an item's words, kind, weight, date and the day it stops mattering. Answers what Hiro knows "
        "after it"
    )
    params = {
        "person": _PERSON,
        "what": ToolParam(str, _WHAT),
        "id": ToolParam(int, "The fact's, the group's or the item's id"),
        "text": ToolParam(str, "A fact's or an item's words, in one line", required=False),
        "group": ToolParam(str, "For a fact: the name of the group it belongs to", required=False),
        "skill": ToolParam(str, "For a fact or a group: the skill it moves to, by its name or id (default: its own)",
                           required=False),
        "name": ToolParam(str, "For a group: its new name", required=False),
        "into": ToolParam(int, "For a group: the id of the group it is merged into", required=False),
        "kind": ToolParam(str, "For an item: happened, coming or going_on", required=False),
        "weight": ToolParam(str, "For an item: minor, normal or major", required=False),
        "date": ToolParam(str, "For an item: its own day, YYYY-MM-DD, or empty for none", required=False),
        "until": ToolParam(str, "For an item: the day it stops mattering, YYYY-MM-DD", required=False),
        "character": _CHARACTER,
        "workspace": _WORKSPACE,
    }

    def execute(self, person: str, what: str, id: int, text: str | None = None, group: str | None = None,  # noqa: A002
                name: str | None = None, into: int | None = None, kind: str | None = None, weight: str | None = None,
                date: str | None = None, until: str | None = None, skill: str | None = None,
                character: str | None = None,
                workspace: str | None = None, *, workspace_path: Path | None = None) -> PersonMemoryResult:
        correct = _one_of(_CORRECT, what)
        who = _whose(person, character, workspace, workspace_path)
        correct(who, int(id), text=text, group=group, skill=skill, name=name, into=into, kind=kind, weight=weight,
                date=date, until=until)
        # Ids only: a person's words stay out of the logs
        log.info(f"Memory: a {what} of what Hiro knows about a person was corrected", what=what, record_id=int(id),
                 person_id=who.person_id, character_id=who.character_id)
        return _known(who)


class PersonMemoryRemoveTool(Tool):
    name = "person_memory_remove"
    description = (
        "Remove one fact Hiro knows about a person, or one item on their mind. It can't be undone. Answers what Hiro "
        "knows after it"
    )
    params = {
        "person": _PERSON,
        "what": ToolParam(str, "fact or item"),
        "id": ToolParam(int, "The fact's or the item's id"),
        "character": _CHARACTER,
        "workspace": _WORKSPACE,
    }

    def execute(self, person: str, what: str, id: int, character: str | None = None,  # noqa: A002
                workspace: str | None = None, *, workspace_path: Path | None = None) -> PersonMemoryResult:
        remove = _one_of(_REMOVE, what)
        who = _whose(person, character, workspace, workspace_path)
        remove(who, int(id))
        log.info(f"Memory: a {what} of what Hiro knows about a person was removed", what=what, record_id=int(id),
                 person_id=who.person_id, character_id=who.character_id)
        return _known(who)
