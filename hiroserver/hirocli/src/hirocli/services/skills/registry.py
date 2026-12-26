"""The skill registry (Hiro Row 1 - Mind B): finding the skills, their index lines and their texts. It never
decides which skill applies: Hiro does, from the index.

A skill is a folder holding one text file, ``skill.md``: its name, when it applies, what is worth remembering for it,
then its text.

    name: About you
    when: keep using this skill from time to time to learn as much as you
          can about the person, or when they are telling you about themselves
    keep: lasting facts about them and their life

    A friend learns someone over months. ...

The lines before the first empty line are its fields (a line that starts with a space carries the field above on);
everything after is the text Hiro reads when it picks the skill. ``keep`` may be left out: without it the skill remembers
nothing of its own. A skill is its file and nothing else: no code, table or tool is any skill's own.

The built-in skills are part of the core's package (``hirocli/skills/<id>/``); the skills a house adds are in its
workspace (``<workspace>/skills/<id>/``). A folder's name is the skill's id. A skill file that can't be read is left
out with one WARNING; the others stand.

Each part of a skill, and when Hiro sees it:

- its line in the skills list (name, when it applies, and its status, built by code from its record for this
  person, ``status.py``): in every turn;
- its text: once, at the message where Hiro read it, while it is in use (``loaded.py``);
- its keep line: never. Memory extraction reads it, to file what the person says under the skill it fits
  (``services/memory/extraction.py``).

**A skill can be switched off** (``chat.skills_off``, Settings → Skills and tools), for everyone: it is then out of Hiro's sight
everywhere until it is on again, and a use going on stops at once (``uses.py``). What is for Hiro reads
:func:`for_hiro`; the owner's pages read :func:`load`.

Reading the files blocks: call :func:`load` and :func:`for_hiro` off the loop.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_commons.constants.storage import SKILLS_DIR
from hiro_commons.log import Logger

from ...domain.skill_records import ABOUT_YOU

log = Logger.get("SKILLS")

SKILL_FILE = "skill.md"
# The built-in skills, shipped with the core beside its characters
BUILT_IN_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_FIELDS = ("name", "when", "keep")


class SkillFileError(ValueError):
    """A skill file that can't be read as a skill, in words."""


@dataclass(frozen=True)
class Skill:
    """One skill: its id (its folder's name), the name Hiro reads, when it applies, its text, and what is worth
    remembering about the person for it ("" for nothing)."""

    id: str
    name: str
    when: str
    text: str
    built_in: bool = False
    keep: str = ""


def parse(skill_id: str, raw: str, *, built_in: bool = False) -> Skill:
    """A skill from its file's text; :class:`SkillFileError` says what is missing."""
    head, _, text = raw.replace("\r\n", "\n").lstrip("﻿\n").partition("\n\n")
    fields: dict[str, str] = {}
    last = ""
    for line in head.split("\n"):
        if line[:1].isspace() and last:
            fields[last] = f"{fields[last]} {line.strip()}".strip()
            continue
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if not sep or key not in _FIELDS:
            raise SkillFileError(f"its line {line.strip()!r} is none of {', '.join(_FIELDS)}")
        fields[key] = value.strip()
        last = key
    for needed in ("name", "when"):
        if not fields.get(needed):
            raise SkillFileError(f"it has no {needed}")
    if not text.strip():
        raise SkillFileError("it has no text after its fields")
    return Skill(id=skill_id, name=fields["name"], when=fields["when"], text=text.strip(),
                 built_in=built_in, keep=fields.get("keep", ""))


def _read_folder(root: Path, *, built_in: bool) -> list[Skill]:
    if not root.is_dir():
        return []
    found: list[Skill] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        file = folder / SKILL_FILE
        if not file.is_file():
            continue
        where = "built-in" if built_in else "the house's"
        try:
            if not _ID.match(folder.name):
                raise SkillFileError("its folder's name must be lower-case letters, digits, - or _")
            found.append(parse(folder.name, file.read_text(encoding="utf-8"), built_in=built_in))
        except (SkillFileError, OSError, UnicodeDecodeError) as exc:
            # One bad skill never takes the others away: it is left out, and said once per read
            log.warning(f"⚠️ Skills: the skill {folder.name} ({where}) can't be read — it is left out: {exc}",
                        skill=folder.name, error_type=type(exc).__name__)
    return found


def house_dir(workspace_path: Path) -> Path:
    """Where a house keeps the skills it adds."""
    return Path(workspace_path) / SKILLS_DIR


def load(workspace_path: Path) -> list[Skill]:
    """Every skill, in id order (blocking): the built-in ones, then the house's. A house's skill under a built-in
    one's id is left out with a WARNING: the built-in one stands."""
    skills = {s.id: s for s in _read_folder(BUILT_IN_DIR, built_in=True)}
    for s in _read_folder(house_dir(workspace_path), built_in=False):
        if s.id in skills:
            log.warning(f"⚠️ Skills: the house's skill {s.id} has a built-in skill's name — it is left out", skill=s.id)
            continue
        skills[s.id] = s
    return [skills[k] for k in sorted(skills)]


def switched_off(workspace_path: Path) -> set[str]:
    """The ids of the skills the owner switched off (blocking)."""
    from ...runtime.preferences_runtime import preferences_runtime_for

    return set(preferences_runtime_for(workspace_path).current.chat.skills_off)


def for_hiro(workspace_path: Path) -> list[Skill]:
    """The skills Hiro has, in id order (blocking): every one but those the owner switched off."""
    off = switched_off(workspace_path)
    return [s for s in load(workspace_path) if s.id not in off]


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find(skills: Sequence[Skill], wanted: str) -> Skill | None:
    """The skill Hiro names, by its name or its id, however it is spaced or cased; None when there is none."""
    key = _key(wanted)
    if not key:
        return None
    return next((s for s in skills if key in (_key(s.id), _key(s.name))), None)


def standing(workspace_path: Path, held: Iterable[str]) -> list[dict[str, str]]:
    """The skills a person's facts are shown under, for the owner's pages, each with its ``id``, ``name`` and ``state``
    (blocking): every skill there is, About you first, "on" or "off" as the owner's switch has it; then the ones of
    ``held`` (the skills the facts are under) whose file was taken away, "gone", named after their id."""
    skills, off = load(workspace_path), switched_off(workspace_path)
    ids = {s.id for s in skills}
    return [{"id": s.id, "name": s.name, "state": "off" if s.id in off else "on"}
            for s in sorted(skills, key=lambda s: s.id != ABOUT_YOU)] + [
        {"id": gone, "name": re.sub(r"[-_]+", " ", gone).strip().capitalize(), "state": "gone"}
        for gone in sorted(set(held) - ids)]


def index_line(skill: Skill, status: str = "") -> str:
    """The skill in one line, for a turn's record (a wake's, on the owner's page): its name, when it applies, and its
    status when it has one. The turn itself shows the skills list as a table."""
    when = skill.when.rstrip(". ")
    return f"{skill.name}: {when}. {status}".strip() if status else f"{skill.name}: {when}."


def on(prefs: Any) -> bool:
    """Whether the skills are on: they follow memory's own setting (``memory.enabled``), as the memories they work
    with do."""
    return bool(getattr(getattr(prefs, "memory", None), "enabled", False))
