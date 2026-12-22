"""The Memories page's User data, Short-term and Skills tabs (Hiro Row 1 - Mind B): what a character knows about a
person, read and corrected (``character``: its id; with none, the house's default one), and the skills as they stand
for that person, read only. Each route calls its tool
(``tools/person_memory.py``) and answers what is known after it, so the page shows what was kept.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.domain.person_memory import NotThere, PersonMemoryError
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.person_memory import (
    PersonMemoryCorrectTool,
    PersonMemoryListTool,
    PersonMemoryPeopleTool,
    PersonMemoryRemoveTool,
    PersonMemorySkillsTool,
)

person_memory_router = APIRouter()


class MemoryPersonOut(BaseModel):
    person_id: str
    name: str


class MemoryPeopleOut(BaseModel):
    people: list[MemoryPersonOut]


class AboutFactOut(BaseModel):
    """One fact, with both voices: the person's first day (``said_on``), last day and count of days, and Hiro's."""

    id: int
    fact: str
    said_on: str
    last_spoken_of: str
    person_days: int
    hiro_first: str
    hiro_last: str
    hiro_days: int


class AboutGroupOut(BaseModel):
    id: int
    name: str
    skill: str  # the id of the skill it is under
    facts: list[AboutFactOut]


class FactsSkillOut(BaseModel):
    """A skill facts are shown under."""

    id: str
    name: str
    state: str  # on, off (the owner switched it off) or gone (its file was taken away; its facts stay)


class ShortItemOut(BaseModel):
    id: int
    kind: str  # happened, coming or going_on
    what: str
    weight: str  # minor, normal or major
    said_on: str
    last_spoken_of: str
    person_days: int
    hiro_first: str
    hiro_last: str
    hiro_days: int
    own_date: str  # "" when it has none
    matters_until: str
    state: str  # live or outcome_not_known; for an item that is over: closed, expired or left
    ended_on: str  # the day an item that is over ended; "" for one on the person's mind


class PersonMemoryOut(BaseModel):
    """What Hiro knows about one person, as the page shows it (named as the frontend's type). Days are the house's,
    YYYY-MM-DD."""

    person_id: str
    name: str
    character_id: str
    today: str
    skills: list[FactsSkillOut]
    groups: list[AboutGroupOut]
    items: list[ShortItemOut]
    over: list[ShortItemOut]  # the items that are over, kept to be seen: never read in a turn


class SkillEntryOut(BaseModel):
    """One thing a skill did with the person: for About you, one question asked."""

    id: int
    what: str
    started_at: str  # ISO, UTC
    ended: str  # "" while it is open, else how it ended in the skill's own word (answered, refused)
    ended_at: str


class PersonSkillOut(BaseModel):
    id: str
    name: str
    when: str  # when it applies: its index line
    status: str  # the line code builds for this person; "" for a skill with no record
    text: str
    built_in: bool
    record: list[SkillEntryOut]


class PersonSkillsOut(BaseModel):
    """Hiro's skills as they stand for one person (named as the frontend's type)."""

    person_id: str
    name: str
    character_id: str
    skills: list[PersonSkillOut]


class FactIn(BaseModel):
    person: str
    character: str = ""
    text: str
    group: str
    skill: str = ""  # the skill it moves to; "" keeps its own


class GroupIn(BaseModel):
    """A group's new name and skill, or the group it is merged into (``into``, which wins)."""

    person: str
    character: str = ""
    name: str = ""
    skill: str = ""  # the skill it moves to; "" keeps its own
    into: int | None = None


class ItemIn(BaseModel):
    person: str
    character: str = ""
    what: str
    kind: str
    weight: str
    own_date: str = ""
    matters_until: str


def _workspace(workspace_id: str | None) -> Path:
    entry, _ = resolve_workspace(workspace_id)
    return Path(entry.path)


def _people(workspace_id: str | None) -> MemoryPeopleOut:
    return MemoryPeopleOut.model_validate(asdict(PersonMemoryPeopleTool().execute(workspace_path=_workspace(workspace_id))))


def _answer(run: Any, *args: Any, **kwargs: Any) -> Any:
    """A tool's answer as the page's, or its refusal in the store's own words (404 when the thing is gone)."""
    try:
        return PersonMemoryOut.model_validate(asdict(run(*args, **kwargs)))
    except NotThere as exc:
        return api_failure(str(exc), 404)
    except PersonMemoryError as exc:
        return api_failure(str(exc), 400)


def _list(workspace_id: str | None, person: str, character: str) -> Any:
    return _answer(PersonMemoryListTool().execute, person, character, workspace_path=_workspace(workspace_id))


def _skills(workspace_id: str | None, person: str, character: str) -> Any:
    try:
        return PersonSkillsOut.model_validate(asdict(
            PersonMemorySkillsTool().execute(person, character, workspace_path=_workspace(workspace_id))))
    except NotThere as exc:
        return api_failure(str(exc), 404)


def _correct(workspace_id: str | None, person: str, character: str, what: str, record_id: int, **fields: Any) -> Any:
    return _answer(PersonMemoryCorrectTool().execute, person, what, record_id, character=character,
                   workspace_path=_workspace(workspace_id), **fields)


def _remove(workspace_id: str | None, person: str, character: str, what: str, record_id: int) -> Any:
    return _answer(PersonMemoryRemoveTool().execute, person, what, record_id, character,
                   workspace_path=_workspace(workspace_id))


@person_memory_router.get("/person-memory/people", response_model=MemoryPeopleOut)
async def person_memory_people(workspace_id: WorkspaceIdDep) -> MemoryPeopleOut:
    """The people the page's picker offers: the family list."""
    return await run_in_threadpool(_people, workspace_id)


@person_memory_router.get("/person-memory", response_model=PersonMemoryOut)
async def person_memory(person: str, workspace_id: WorkspaceIdDep, character: str = "") -> Any:
    """What a character knows about one person: their facts in their groups, under their skills, and what is on their
    mind."""
    return await run_in_threadpool(_list, workspace_id, person, character)


@person_memory_router.get("/person-memory/skills", response_model=PersonSkillsOut)
async def person_skills(person: str, workspace_id: WorkspaceIdDep, character: str = "") -> Any:
    """Hiro's skills as they stand for one person: each one's status, text and record with them."""
    return await run_in_threadpool(_skills, workspace_id, person, character)


@person_memory_router.put("/person-memory/facts/{fact_id}", response_model=PersonMemoryOut)
async def correct_fact(fact_id: int, body: FactIn, workspace_id: WorkspaceIdDep) -> Any:
    """Save a fact's words, skill and group."""
    return await run_in_threadpool(_correct, workspace_id, body.person, body.character, "fact", fact_id, text=body.text,
                                   group=body.group, skill=body.skill)


@person_memory_router.delete("/person-memory/facts/{fact_id}", response_model=PersonMemoryOut)
async def remove_fact(fact_id: int, person: str, workspace_id: WorkspaceIdDep, character: str = "") -> Any:
    """Remove a fact."""
    return await run_in_threadpool(_remove, workspace_id, person, character, "fact", fact_id)


@person_memory_router.put("/person-memory/groups/{group_id}", response_model=PersonMemoryOut)
async def correct_group(group_id: int, body: GroupIn, workspace_id: WorkspaceIdDep) -> Any:
    """Rename a group or move it to another skill, or merge it into another."""
    return await run_in_threadpool(_correct, workspace_id, body.person, body.character, "group", group_id, name=body.name,
                                   into=body.into, skill=body.skill)


@person_memory_router.put("/person-memory/items/{item_id}", response_model=PersonMemoryOut)
async def correct_item(item_id: int, body: ItemIn, workspace_id: WorkspaceIdDep) -> Any:
    """Save an item's words, kind, weight, date and the day it stops mattering."""
    return await run_in_threadpool(_correct, workspace_id, body.person, body.character, "item", item_id, text=body.what,
                                   kind=body.kind, weight=body.weight, date=body.own_date, until=body.matters_until)


@person_memory_router.delete("/person-memory/items/{item_id}", response_model=PersonMemoryOut)
async def remove_item(item_id: int, person: str, workspace_id: WorkspaceIdDep, character: str = "") -> Any:
    """Remove an item."""
    return await run_in_threadpool(_remove, workspace_id, person, character, "item", item_id)
