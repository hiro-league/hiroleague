"""What each role may do, per source (the plan's Phase 9a).

A source is HiroLeague itself or one paired extension. Each declares features with rights
(hiro_channel_sdk.access); the core keeps, per role, the rights it grants in each extension
(domain/people.py ``Role.rights``) and the extension enforces them. HiroLeague's own source declares the
core's features (Permissions phase 2, domain/core_features.py), kept under ``hiroleague`` like an app's grants; the
admin checks them on every route.

Rights are checked against what the extension declared when they are set, and again when they are
read (a right the extension no longer declares drops out). The owner has every right except the
features not made for the owner, and can't be changed. Permissions phase 1: a right the source declares
``personal`` may be granted for the person's own things (its key ending ``:own``) or everyone's (the plain key).

Synchronous (CLI and admin worker threads), like domain/people.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hiro_channel_sdk.access import OWN, ExtensionFeature, declared_keys, normalize, owner_rights
from pydantic import BaseModel, ValidationError

from hiro_commons.log import Logger

from .extensions import PairedExtension, list_paired_extensions
from .core_features import CORE_AREAS, CORE_FEATURES, CORE_SOURCE, admin_levels, opens_admin
from .people import OWNER_ROLE, PeopleError, Role, get_role, list_roles, set_role_rights, set_role_says

log = Logger.get("ACCESS")



class Source(BaseModel):
    id: str  # "hiroleague", or the extension's name (the key its rights are kept under)
    name: str
    kind: str  # "core" | "extension"
    extension_id: str = ""
    features: list[ExtensionFeature]
    # The areas that group several features ({area id: name}): the core's, and an app's as it declares them
    areas: dict[str, str] = {}


def _declared(ext: PairedExtension) -> list[ExtensionFeature]:
    """The features an extension last declared; a malformed one is skipped (logged), not fatal."""
    out: list[ExtensionFeature] = []
    for raw in ext.info.get("features") or []:
        try:
            out.append(ExtensionFeature.model_validate(raw))
        except ValidationError as exc:
            log.warning(f"⚠️ A declared feature can't be read — {ext.name} · skipped", error=str(exc)[:200])
    return out


def list_sources(workspace_path: Path) -> list[Source]:
    """HiroLeague first, then every paired extension that declared features, in pairing order."""
    sources = [Source(id=CORE_SOURCE, name="HiroLeague", kind="core", features=CORE_FEATURES, areas=CORE_AREAS)]
    for ext in list_paired_extensions(workspace_path):
        features = _declared(ext)
        if features and ext.name:
            sources.append(Source(id=ext.name, name=_title(ext), kind="extension", extension_id=ext.extension_id,
                                  features=features, areas=_areas(ext)))
    return sources


def _areas(ext: PairedExtension) -> dict[str, str]:
    """The areas an extension last declared (Permissions phase 6); anything but {id: name} text is skipped."""
    raw = ext.info.get("areas")
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and k and v}


def _title(ext: PairedExtension) -> str:
    """What people call the extension: its site's title on the Apps card (Phase 8: HomeHiro's is "Home"), else its name."""
    offers = ext.info.get("offers") or {}
    for item in offers.get("shows") or [] if isinstance(offers, dict) else []:
        if isinstance(item, dict) and item.get("title"):
            return str(item["title"])
    return ext.name


def source_features(workspace_path: Path, source: str) -> list[ExtensionFeature]:
    for s in list_sources(workspace_path):
        if s.id == source:
            return s.features
    raise PeopleError(f"{source} hasn't declared any features to give rights in.")


def rights_in(role: Role, source: str, features: list[ExtensionFeature]) -> list[str]:
    """A role's rights in one source, kept to what the source declares now."""
    if role.role_id == OWNER_ROLE:
        return [k for k in normalize(features, owner_rights(features))]
    return normalize(features, role.rights.get(source, []))


def set_rights(workspace_path: Path, role_id: str, source: str, keys: list[str]) -> Role:
    """Give a role exactly these rights in one source (unknown keys refused, an ``:own`` key only for a personal right;
    ``see`` added where needed, reaching as far)."""
    features = source_features(workspace_path, source)
    known = set(declared_keys(features))
    unknown = sorted(set(keys) - known)
    not_personal = [k for k in unknown if k.endswith(OWN) and k.removesuffix(OWN) in known]
    if not_personal:
        raise PeopleError(f"{not_personal[0].removesuffix(OWN)} isn't about people's own things: it is given to "
                          "everyone's or not at all.")
    if unknown:
        raise PeopleError(f"{source} has no right called {', '.join(unknown)}.")
    return set_role_rights(workspace_path, role_id, source, normalize(features, keys))


def import_rights(workspace_path: Path, source: str, roles: dict[str, Any]) -> list[str]:
    """Once, an extension's own grants from before Phase 9a: fills only roles with no rights in that source yet
    (and an empty ``says``); never overwrites what the admin set. Unknown roles are skipped. Returns the role ids
    whose rights were filled."""
    features = source_features(workspace_path, source)
    filled: list[str] = []
    for role_id, entry in roles.items():
        role = get_role(workspace_path, str(role_id))
        if role is None or role.role_id == OWNER_ROLE or not isinstance(entry, dict):
            continue
        says = str(entry.get("says") or "").strip()
        if says and not role.says:
            set_role_says(workspace_path, role.role_id, says)
        if source in role.rights:
            continue
        keys = [str(k) for k in entry.get("rights") or []]
        set_role_rights(workspace_path, role.role_id, source, normalize(features, keys))
        filled.append(role.role_id)
    return filled


def copy_rights(workspace_path: Path, source: str, copy_from: str) -> list[str]:
    """Once, for an app that takes over features from another (Phase 9b: NetHiro takes System health from Home):
    every role with no rights in ``source`` yet gets the ones it has in ``copy_from`` for the features ``source``
    declares (same feature and right ids), so nobody gains or loses anything. Never overwrites what the admin set;
    the copied keys stay under ``copy_from`` too (dropped from view once that app stops declaring them). Returns the
    role ids filled."""
    if copy_from == source or copy_from == CORE_SOURCE:
        raise PeopleError("Rights are copied from another app.")
    features = source_features(workspace_path, source)
    filled: list[str] = []
    for role in list_roles(workspace_path):
        if role.role_id == OWNER_ROLE or source in role.rights:
            continue
        set_role_rights(workspace_path, role.role_id, source, normalize(features, role.rights.get(copy_from, [])))
        filled.append(role.role_id)
    return filled


def rename_rights(workspace_path: Path, source: str, renamed: dict[str, list[str]]) -> list[str]:
    """Permissions phase 6: an app renamed some of its permissions. Each role holding an old key, one the app no
    longer declares, gets the new keys beside it; the old key stays stored, unread (``rights_in`` keeps to what is
    declared), so the release before still reads every grant as it was, and the role's next save keeps only new keys.
    Asked again, it changes nothing. Returns the role ids given new keys."""
    features = source_features(workspace_path, source)
    known = set(declared_keys(features))
    for old, new in renamed.items():
        if old.removesuffix(OWN) in {k.removesuffix(OWN) for k in known}:
            raise PeopleError(f"{source} still declares {old}: only a permission it no longer has can be renamed.")
        if not new or set(new) - known:
            raise PeopleError(f"{old} is renamed to {', '.join(sorted(set(new) - known)) or 'nothing'}, which "
                              f"{source} doesn't declare.")
    filled: list[str] = []
    for role in list_roles(workspace_path):
        if role.role_id == OWNER_ROLE:
            continue
        stored = list(role.rights.get(source, []))
        added = [k for old in stored if old in renamed for k in renamed[old] if k not in stored]
        added = list(dict.fromkeys(added))
        if added:
            set_role_rights(workspace_path, role.role_id, source, stored + added)
            filled.append(role.role_id)
    return filled


def roles_for_extension(workspace_path: Path, source: str) -> list[dict[str, Any]]:
    """Every role as one extension sees it: its rights there, not the other extensions'."""
    try:
        features = source_features(workspace_path, source)
    except PeopleError:
        features = []
    return [
        {"role_id": r.role_id, "name": r.name, "built_in": r.built_in, "says": r.says, "rights": rights_in(r, source, features)}
        for r in list_roles(workspace_path)
    ]


def roles_with_rights(workspace_path: Path) -> list[dict[str, Any]]:
    """Every role with its rights in every source (the admin's Roles tab)."""
    sources = list_sources(workspace_path)
    return [
        {**r.model_dump(exclude={"rights"}), "rights": {s.id: rights_in(r, s.id, s.features) for s in sources}}
        for r in list_roles(workspace_path)
    ]


class AdminAccess(BaseModel):
    """What a person may do in HiroLeague itself: their keys in the core over all their roles, and each core
    feature's level for the admin's pages (only a grant for everyone's opens one)."""

    owner: bool
    keys: list[str]
    levels: dict[str, str]
    # The features the owner switched off: no route of theirs opens, for anyone (route_rules.py)
    off: list[str] = []
    # Each role the person holds, with its keys in the core: what the SDK's one check adds up (route_rules.py)
    roles: dict[str, list[str]] = {}

    @property
    def opens_admin(self) -> bool:
        return opens_admin(self.levels)


def admin_access(workspace_path: Path, role_ids: list[str], off: frozenset[str] = frozenset()) -> AdminAccess:
    """A person's access to the admin from the roles they hold: the owner has every feature; anyone else the keys their
    roles add up to. An unknown role adds nothing. ``off``: the features the owner switched off, which open nothing."""
    owner = OWNER_ROLE in role_ids
    roles = {r.role_id: rights_in(r, CORE_SOURCE, CORE_FEATURES) for r in list_roles(workspace_path) if r.role_id in role_ids}
    keys = {k for held in roles.values() for k in held}
    ordered = [k for k in declared_keys(CORE_FEATURES) if k in keys]
    return AdminAccess(owner=owner, keys=ordered, levels=admin_levels(ordered, owner, off), roles=roles,
                       off=sorted(off))
