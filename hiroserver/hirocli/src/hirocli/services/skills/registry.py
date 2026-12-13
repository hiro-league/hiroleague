"""The skill registry (Hiro Row 1 - Mind B): finding the skills, their index lines, their status lines and their
texts. It never decides which skill applies: Hiro does, from the index.

A skill is a folder holding one text file, ``skill.md``: its name, when it applies, then its text.

    name: About you
    when: keep using this skill from time to time to learn as much as you
          can about the person, or when they are telling you about themselves
    status: about_you

    A friend learns someone over months. ...

The lines before the first empty line are its fields (a line that starts with a space carries the field above on);
everything after is the text Hiro reads when it picks the skill. ``status`` is only for a skill with a record: it
names the code that builds its status line (:func:`register_status`; About you's is ``about_you.py``).

The built-in skills are part of the core's package (``hirocli/skills/<id>/``); the skills a house adds are in its
workspace (``<workspace>/skills/<id>/``). A folder's name is the skill's id. A skill file that can't be read is left
out with one WARNING; the others stand.

Each part of a skill, and when Hiro sees it:

- its line in the skills list (name, when it applies, and its status, built by code from its record for this
  person): in every turn;
- its text: once, at the message where Hiro read it, for the rest of that conversation (``loaded.py``).

Reading the files blocks: call :func:`load` off the loop.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_commons.constants.storage import SKILLS_DIR
from hiro_commons.log import Logger

from ...domain.person_memory import Group
from ...domain.skill_records import Entry

log = Logger.get("SKILLS")

SKILL_FILE = "skill.md"
# The built-in skills, shipped with the core beside its characters
BUILT_IN_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_FIELDS = ("name", "when", "status")

@dataclass(frozen=True)
class Standing:
    """What a skill's status line is built from, for one person and character: the skill's own record with them, and
    what Hiro knows about them (their About you memory, in its groups)."""

    record: Sequence[Entry] = ()
    about: Sequence[Group] = ()


# The code that builds a skill's status line for one person, by the name the skill's file gives
StatusBuilder = Callable[[Standing], str]
_STATUS: dict[str, StatusBuilder] = {}


class SkillFileError(ValueError):
    """A skill file that can't be read as a skill, in words."""


@dataclass(frozen=True)
class Skill:
    """One skill: its id (its folder's name), the name Hiro reads, when it applies, its text, and the name of the
    code that builds its status line ("" for a skill with no record)."""

    id: str
    name: str
    when: str
    text: str
    status: str = ""
    built_in: bool = False


def register_status(name: str, builder: StatusBuilder) -> None:
    """Name the code that builds a status line: a skill's file names it in ``status``."""
    _STATUS[name] = builder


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
                 status=fields.get("status", ""), built_in=built_in)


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


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find(skills: Sequence[Skill], wanted: str) -> Skill | None:
    """The skill Hiro names, by its name or its id, however it is spaced or cased; None when there is none."""
    key = _key(wanted)
    if not key:
        return None
    return next((s for s in skills if key in (_key(s.id), _key(s.name))), None)


def status_line(skill: Skill, standing: Standing) -> str:
    """The skill's status for one person, one line built by code from its record and what Hiro knows about them; ""
    for a skill with no record. A builder that fails, or a name nobody registered, gives no status and one line in
    the log."""
    if not skill.status:
        return ""
    builder = _STATUS.get(skill.status)
    if builder is None:
        log.warning(f"⚠️ Skills: {skill.name} names the status {skill.status!r}, which no code builds — it shows none",
                    skill=skill.id)
        return ""
    try:
        return " ".join(str(builder(standing) or "").split())
    except Exception:  # a skill's own code: guarded, so a turn is never lost to it
        log.error(f"❌ Skills: building the status of {skill.name} failed — it shows none", skill=skill.id,
                  exc_info=True)
        return ""


def index_line(skill: Skill, status: str = "") -> str:
    """The skill in one line, for a turn's record (a wake's, on the owner's page): its name, when it applies, and its
    status when it has one. The turn itself shows the skills list as a table."""
    when = skill.when.rstrip(". ")
    return f"{skill.name}: {when}. {status}".strip() if status else f"{skill.name}: {when}."


def on(prefs: Any) -> bool:
    """Whether the skills are on: they follow memory's own setting (``memory.enabled``), as the memories they work
    with do."""
    return bool(getattr(getattr(prefs, "memory", None), "enabled", False))
