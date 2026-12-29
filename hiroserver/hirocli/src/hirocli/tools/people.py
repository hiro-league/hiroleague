"""People tools — the family list, its roles, and admin sign-ins (the plan's Phase 6).

One operation each, for every caller: the CLI (commands/people.py), the admin
(admin_svelte/routes/people.py), and the agent (``people_list`` only: Hiro can read
who the family is, never change it). The data lives in domain/people.py; passwords
in domain/admin_sign_in.py. A refused change raises ``PeopleError`` with a message
for people.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.access import admin_access, list_sources, roles_with_rights, set_rights
from ..domain.core_features import CORE_SOURCE, every_core_key
from ..domain.admin_sign_in import give_sign_in
from ..domain.people import (
    OWNER_ROLE,
    PeopleError,
    Person,
    add_person,
    add_role,
    clear_sign_in,
    get_person,
    list_people,
    list_roles,
    remove_person,
    remove_role,
    rename_role,
    set_role_admin,
    set_role_says,
    update_person,
)
from ..domain.people_photos import photo_version, remove_photo, set_photo
from ..domain.workspace import resolve_workspace
from .base import Tool, ToolParam
from .rights import OWNER_ONLY

_WORKSPACE = ToolParam(str, "Workspace name (default: registry default)", required=False)


def _resolve_path(workspace: str | None) -> Path:
    entry, _ = resolve_workspace(workspace)
    return Path(entry.path)


def find_person(workspace_path: Path, who: str) -> str:
    """A person's id from their id, name or sign-in name (any case)."""
    wanted = (who or "").strip().lower()
    people = list_people(workspace_path)
    for p in people:
        if p.person_id == who:
            return p.person_id
    matches = [p for p in people if wanted in {p.name.lower(), (p.sign_in or "").lower()}]
    if len(matches) == 1:
        return matches[0].person_id
    if matches:
        raise PeopleError(f"More than one person is called {who}; use their id (hiro people list).")
    raise PeopleError(f"Nobody called {who} is in the family list.")


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class PeopleListResult:
    people: list[dict[str, Any]] = field(default_factory=list)
    roles: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PersonResult:
    person: dict[str, Any]


def _shown(workspace_path: Path, person: Person) -> PersonResult:
    """A person as the admin and the CLI see them, with which photo they have ("" = none)."""
    return PersonResult(person={**person.public(), "photo": photo_version(workspace_path, person.person_id)})


@dataclass
class RoleResult:
    role: dict[str, Any]


def _of(workspace_path: Path, person_id: str) -> PersonResult:
    person = get_person(workspace_path, person_id)
    if person is None:
        raise PeopleError("That person isn't in the family list.")
    return _shown(workspace_path, person)


@dataclass
class RemovedResult:
    removed: str


@dataclass
class AccessResult:
    sources: list[dict[str, Any]] = field(default_factory=list)
    roles: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


class PeopleListTool(Tool):
    name = "people_list"
    right = OWNER_ONLY
    description = (
        "List the family: each person's name, what Hiro calls them, their roles (Owner, Adult, Kid…) "
        "and WhatsApp number; plus the roles"
    )
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> PeopleListResult:
        workspace_path = _resolve_path(workspace)
        return PeopleListResult(
            people=[_shown(workspace_path, p).person for p in list_people(workspace_path)],
            roles=[r.model_dump() for r in list_roles(workspace_path)],
        )


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------


class PersonAddTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "person_add"
    description = "Add a person to the family list"
    params = {
        "name": ToolParam(str, "Their name"),
        "role_ids": ToolParam(list[str], "Their role ids, one or several (owner, adult, kid, …); their rights add up"),
        "calls_them": ToolParam(str, "What Hiro calls them (default: their name)", required=False),
        "whatsapp": ToolParam(str, "WhatsApp number with the country code", required=False),
        "whatsapp_reminders": ToolParam(bool, "Hiro's reminders reach them on WhatsApp too (default: yes)",
                                        required=False),
        "hiro_writes_first": ToolParam(bool, "Hiro may write to them first (default: an Owner yes, anyone else no)",
                                       required=False),
        "replies_with": ToolParam(str, "How Hiro replies to them: same (as they wrote), text, voice, both, random; "
                                       "'' = as the house's setting says", required=False),
        "workspace": _WORKSPACE,
    }

    def execute(
        self,
        name: str,
        role_ids: list[str],
        calls_them: str | None = None,
        whatsapp: str | None = None,
        whatsapp_reminders: bool | None = None,
        hiro_writes_first: bool | None = None,
        replies_with: str | None = None,
        workspace: str | None = None,
    ) -> PersonResult:
        person = add_person(
            _resolve_path(workspace), name=name, role_ids=role_ids, calls_them=calls_them or "", whatsapp=whatsapp or "",
            whatsapp_reminders=True if whatsapp_reminders is None else whatsapp_reminders,
            hiro_writes_first=hiro_writes_first, replies_with=replies_with or "",
        )
        return _shown(_resolve_path(workspace), person)


class PersonUpdateTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "person_update"
    description = ("Change a person's name, what Hiro calls them, roles, WhatsApp number, what reaches them there, "
                   "whether Hiro may write to them first, or how Hiro replies to them")
    params = {
        "person": ToolParam(str, "The person: id, name or sign-in name"),
        "name": ToolParam(str, "New name", required=False),
        "role_ids": ToolParam(list[str], "Their roles from now on, one or several", required=False),
        "calls_them": ToolParam(str, "What Hiro calls them ('' = their name)", required=False),
        "whatsapp": ToolParam(str, "WhatsApp number with the country code ('' = none)", required=False),
        "whatsapp_reminders": ToolParam(bool, "Hiro's reminders reach them on WhatsApp too", required=False),
        "hiro_writes_first": ToolParam(bool, "Hiro may write to them first", required=False),
        "replies_with": ToolParam(str, "How Hiro replies to them: same (as they wrote), text, voice, both, random; "
                                       "'' = as the house's setting says", required=False),
        "workspace": _WORKSPACE,
    }

    def execute(
        self,
        person: str,
        name: str | None = None,
        role_ids: list[str] | None = None,
        calls_them: str | None = None,
        whatsapp: str | None = None,
        whatsapp_reminders: bool | None = None,
        hiro_writes_first: bool | None = None,
        replies_with: str | None = None,
        workspace: str | None = None,
    ) -> PersonResult:
        workspace_path = _resolve_path(workspace)
        updated = update_person(
            workspace_path,
            find_person(workspace_path, person),
            name=name,
            role_ids=role_ids,
            calls_them=calls_them,
            whatsapp=whatsapp,
            whatsapp_reminders=whatsapp_reminders,
            hiro_writes_first=hiro_writes_first,
            replies_with=replies_with,
        )
        return _shown(workspace_path, updated)


class PersonRemoveTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "person_remove"
    description = "Remove a person from the family list (never the only Owner or the only admin sign-in)"
    params = {"person": ToolParam(str, "The person: id, name or sign-in name"), "workspace": _WORKSPACE}

    def execute(self, person: str, workspace: str | None = None) -> RemovedResult:
        workspace_path = _resolve_path(workspace)
        removed = remove_person(workspace_path, find_person(workspace_path, person))
        return RemovedResult(removed=removed.person_id)


class PersonPhotoTool(Tool):
    """The ``hiro`` command and the admin send the photo's bytes: the running core, the workspace's one writer, keeps
    them."""

    surfaces = frozenset({"cli", "http"})
    name = "person_photo"
    description = "Give a person a photo, or a new one (its middle is cut square)"
    params = {
        "person": ToolParam(str, "The person: id, name or sign-in name"),
        "photo_base64": ToolParam(str, "The picture's bytes, base64 (JPG, PNG, WebP or GIF)"),
        "workspace": _WORKSPACE,
    }

    def execute(self, person: str, photo_base64: str, workspace: str | None = None) -> PersonResult:
        workspace_path = _resolve_path(workspace)
        try:
            image = base64.b64decode(photo_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise PeopleError("The photo didn't arrive whole. Try again.") from exc
        person_id = find_person(workspace_path, person)
        set_photo(workspace_path, person_id, image)
        return _of(workspace_path, person_id)


class PersonPhotoRemoveTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "person_photo_remove"
    description = "Take a person's photo away"
    params = {"person": ToolParam(str, "The person: id, name or sign-in name"), "workspace": _WORKSPACE}

    def execute(self, person: str, workspace: str | None = None) -> PersonResult:
        workspace_path = _resolve_path(workspace)
        person_id = find_person(workspace_path, person)
        remove_photo(workspace_path, person_id)
        return _of(workspace_path, person_id)


# ---------------------------------------------------------------------------
# Admin sign-in
# ---------------------------------------------------------------------------


class PersonSignInTool(Tool):
    # CLI only: not on the local /invoke API (no sign-in there); the admin calls it behind its own.
    surfaces = frozenset({"cli"})
    name = "person_sign_in"
    description = "Give a person an admin sign-in, or change its name or password (also resets a forgotten one)"
    params = {
        "person": ToolParam(str, "The person: id, name or sign-in name"),
        "sign_in": ToolParam(str, "The name they sign in with"),
        "password": ToolParam(str, "Their password (at least 8 characters)"),
        "sign_out_others": ToolParam(
            bool, "Sign them out of their other browsers and apps (default: yes; their phones stay)", required=False),
        "workspace": _WORKSPACE,
    }

    def execute(self, person: str, sign_in: str, password: str, workspace: str | None = None,
                sign_out_others: bool | None = None, *, keep_session: str | None = None) -> PersonResult:
        """``keep_session``: the hash of the admin session that sets it (the admin's own browser), which stays signed
        in; given by the admin in-process, never on the command line."""
        workspace_path = _resolve_path(workspace)
        updated = give_sign_in(workspace_path, find_person(workspace_path, person), sign_in=sign_in, password=password,
                               sign_out_others=sign_out_others is not False, keep_session=keep_session)
        return _shown(workspace_path, updated)


class PersonSignInRemoveTool(Tool):
    # CLI only: not on the local /invoke API (no sign-in there); the admin calls it behind its own.
    surfaces = frozenset({"cli"})
    name = "person_sign_in_remove"
    description = "Take a person's admin sign-in away (never the last one)"
    params = {"person": ToolParam(str, "The person: id, name or sign-in name"), "workspace": _WORKSPACE}

    def execute(self, person: str, workspace: str | None = None) -> PersonResult:
        workspace_path = _resolve_path(workspace)
        updated = clear_sign_in(workspace_path, find_person(workspace_path, person))
        return _shown(workspace_path, updated)


class OwnerSignInTool(Tool):
    """The owner's sign-in, from the machine itself (setup, or a forgotten password)."""

    surfaces = frozenset({"cli"})
    name = "people_owner"
    description = "Set the owner's admin sign-in: adds them as Owner when they aren't in the family list yet"
    params = {
        "name": ToolParam(str, "The owner's name"),
        "sign_in": ToolParam(str, "The name they sign in with"),
        "password": ToolParam(str, "Their password (at least 8 characters)"),
        "workspace": _WORKSPACE,
    }

    def execute(self, name: str, sign_in: str, password: str, workspace: str | None = None) -> PersonResult:
        workspace_path = _resolve_path(workspace)
        updated = owner_sign_in(workspace_path, name=name, sign_in=sign_in, password=password)
        return _shown(workspace_path, updated)


def owner_sign_in(workspace_path: Path, *, name: str, sign_in: str, password: str) -> Person:
    """The owner's sign-in (OwnerSignInTool, and the setup's owner item): adds them as Owner when they aren't in the
    family list yet, makes them Owner when they are, then gives the sign-in."""
    try:
        person_id = find_person(workspace_path, name)
    except PeopleError:
        person_id = add_person(workspace_path, name=name, role_ids=[OWNER_ROLE]).person_id
    person = get_person(workspace_path, person_id)
    if person is not None and OWNER_ROLE not in person.role_ids:
        update_person(workspace_path, person_id, role_ids=[*person.role_ids, OWNER_ROLE])
    return give_sign_in(workspace_path, person_id, sign_in=sign_in, password=password)


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


class RoleAddTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "role_add"
    description = "Add a role (what it may do inside an extension is set in that extension)"
    params = {"name": ToolParam(str, "The role's name"), "workspace": _WORKSPACE}

    def execute(self, name: str, workspace: str | None = None) -> RoleResult:
        return RoleResult(role=add_role(_resolve_path(workspace), name).model_dump())


class RoleRenameTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "role_rename"
    description = "Rename a role (not Owner)"
    params = {"role_id": ToolParam(str, "The role's id"), "name": ToolParam(str, "Its new name"), "workspace": _WORKSPACE}

    def execute(self, role_id: str, name: str, workspace: str | None = None) -> RoleResult:
        return RoleResult(role=rename_role(_resolve_path(workspace), role_id, name).model_dump())


class RoleAdminTool(Tool):
    """Give a role every permission in HiroLeague's own features, or take them all away (Permissions phase 2: the
    Roles page grants them one by one). Phase 8's switch is written beside them, for a release that reads only it."""

    surfaces = frozenset({"cli", "http"})
    name = "role_admin"
    description = "Give a role every permission in HiroLeague's own features, or none (not Owner, which has them all)"
    params = {
        "role_id": ToolParam(str, "The role's id"),
        "admin": ToolParam(bool, "True: every core permission; False: none"),
        "workspace": _WORKSPACE,
    }

    def execute(self, role_id: str, admin: bool, workspace: str | None = None) -> RoleResult:
        path = _resolve_path(workspace)
        set_role_admin(path, role_id, admin)
        role = set_rights(path, role_id, CORE_SOURCE, every_core_key() if admin else [])
        return RoleResult(role=role.model_dump())


class RoleRemoveTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "role_remove"
    description = "Remove a role nobody has (not Owner)"
    params = {"role_id": ToolParam(str, "The role's id"), "workspace": _WORKSPACE}

    def execute(self, role_id: str, workspace: str | None = None) -> RemovedResult:
        remove_role(_resolve_path(workspace), role_id)
        return RemovedResult(removed=role_id)


# ---------------------------------------------------------------------------
# What each role may do (Phase 9a)
# ---------------------------------------------------------------------------


@dataclass
class AdminViewResult:
    owner: bool
    keys: list[str]
    levels: dict[str, str]


class RoleAdminViewTool(Tool):
    """Permissions phase 2: the admin as a role's people see it (People → Roles, "View as"): the role's keys in the
    core, each core feature's level for the pages, and whether it is the owner's."""

    surfaces = frozenset({"cli", "http"})
    name = "role_admin_view"
    description = "Show what a role opens in HiroLeague's admin: its core permissions and each feature's level"
    params = {"role_id": ToolParam(str, "The role's id"), "workspace": _WORKSPACE}

    def execute(self, role_id: str, workspace: str | None = None) -> AdminViewResult:
        workspace_path = _resolve_path(workspace)
        if role_id not in {r.role_id for r in list_roles(workspace_path)}:
            raise PeopleError("That role doesn't exist.")
        access = admin_access(workspace_path, [role_id])
        return AdminViewResult(owner=access.owner, keys=access.keys, levels=access.levels)


class AccessListTool(Tool):
    """Phase 9a: HiroLeague and each extension with the features and rights it declares, and every role's rights."""

    surfaces = frozenset({"cli", "http"})
    name = "access_list"
    description = "List what each role may do: HiroLeague's and each extension's features and rights, per role"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> AccessResult:
        workspace_path = _resolve_path(workspace)
        return AccessResult(
            sources=[s.model_dump() for s in list_sources(workspace_path)],
            roles=roles_with_rights(workspace_path),
        )


class RoleRightsTool(Tool):
    """Phase 9a: the rights a role has in one source (HiroLeague or an extension); the extension enforces them."""

    surfaces = frozenset({"cli", "http"})
    name = "role_rights"
    description = "Give a role exactly these rights in HiroLeague or one extension (not Owner, which has them all)"
    params = {
        "role_id": ToolParam(str, "The role's id"),
        "source": ToolParam(str, "hiroleague, or the extension's name"),
        "rights": ToolParam(list[str], 'Right keys, "<feature>.<right>" (see access_list)'),
        "workspace": _WORKSPACE,
    }

    def execute(self, role_id: str, source: str, rights: list[str], workspace: str | None = None) -> RoleResult:
        role = set_rights(_resolve_path(workspace), role_id, source, [str(k) for k in rights])
        return RoleResult(role=role.model_dump())


class RoleSaysTool(Tool):
    """Phase 9a: the one line on what a role is for (shown when picking a role, here and in the apps)."""

    surfaces = frozenset({"cli", "http"})
    name = "role_says"
    description = "Set the one line on what a role is for"
    params = {
        "role_id": ToolParam(str, "The role's id"),
        "says": ToolParam(str, "One line, e.g. Parents: the whole home, without the settings"),
        "workspace": _WORKSPACE,
    }

    def execute(self, role_id: str, says: str, workspace: str | None = None) -> RoleResult:
        return RoleResult(role=set_role_says(_resolve_path(workspace), role_id, says).model_dump())
