"""Workspace registry for Hiro.

Registry location (per platform):
  Windows:  %LOCALAPPDATA%\\hiro\\registry.json
  macOS:    ~/Library/Application Support/hiro/registry.json
  Linux:    ~/.local/share/hiro/registry.json

Each workspace is a self-contained directory holding config, keys, channels,
logs, and PID files.

Identity model:
  Each workspace has an immutable UUID ``id`` (registry dict key) and a
  mutable ``name`` (display label, CLI convenience).
  Renaming only touches the ``name`` field — no cascading side-effects.

Port allocation — 4 ports per slot, starting at port_range_start (default 18080):
  http_port       = port_range_start + slot * 4
  (offset +1 is unused)
  extension_port  = port_range_start + slot * 4 + 2
  admin_port      = port_range_start + slot * 4 + 3

Example (default port_range_start=18080):
  slot 0 → http=18080, extension=18082, admin=18083
  slot 1 → http=18084, extension=18086, admin=18087
"""

from __future__ import annotations

import functools
import os
import shutil
import sys
import uuid as _uuid
from collections.abc import Callable
from pathlib import Path

from platformdirs import user_data_dir
from pydantic import BaseModel, Field

from hiro_commons.constants.network import (
    PORT_OFFSET_ADMIN,
    PORT_OFFSET_EXTENSION,
    PORT_OFFSET_GATEWAY,
    PORT_RANGE_START,
    PORTS_PER_SLOT,
)
from hiro_commons.ports import port_free
from hiro_commons.systemd_service import ServiceError
from hiro_commons.constants.storage import CONFIG_FILENAME, REGISTRY_FILENAME, WORKSPACE_MARK_FILENAME

from ..constants import APP_NAME, ENV_DATA_DIR, ENV_WORKSPACE
from hiro_commons import files
from hiro_commons.log import Logger

log = Logger.get("WORKSPACE")


class WorkspaceError(Exception):
    pass


class WorkspaceEntry(BaseModel):
    id: str = Field(default_factory=lambda: str(_uuid.uuid4()))
    name: str
    path: str
    port_slot: int


class WorkspaceRegistry(BaseModel):
    default_workspace: str = ""  # workspace *id* (not name)
    port_range_start: int = PORT_RANGE_START
    workspaces: dict[str, WorkspaceEntry] = {}  # keyed by workspace id


# ---------------------------------------------------------------------------
# Platform paths
# ---------------------------------------------------------------------------

def _app_data_dir() -> Path:
    # A Windows service runs as its own account, whose data folder no `hiro` command could reach: the service names
    # a machine-wide folder instead (constants.ENV_DATA_DIR).
    override = _data_dir_override()
    if override is not None:
        return override
    # A fix (Ground B): a normal terminal on a PC with the service found no registry in the person's own folder and
    # said "No workspaces configured"; the service's folder is the core's, and _read_registry words the rights case.
    # Only the person's `hiro` command looks there (find_the_service): never a test, a server or a script.
    service = _services_folder_in_use()
    if service is None:
        return Path(user_data_dir(APP_NAME, appauthor=False))
    _pin_the_service(service)
    return service


_FIND_THE_SERVICE = False
_PINNED_SERVICE: Path | None = None  # the service's folder this process put in HIRO_DATA_DIR (_pin_the_service)


def _pin_the_service(service: Path) -> None:
    """The fallback's folder, put in HIRO_DATA_DIR for this process and every child it starts. A fix (Ground B): a
    core `hiro start` spawned read the person's own empty registry, so it had no workspace id (no credentials, every
    workspace tool refused on its control port)."""
    global _PINNED_SERVICE
    _PINNED_SERVICE = service
    os.environ[ENV_DATA_DIR] = str(service)


def find_the_service() -> None:
    """Called by the `hiro` command (its callback): with no HIRO_DATA_DIR and no registry of the person's own, it
    works on the installed Windows service's workspace, and every process it starts inherits that folder
    (_pin_the_service). Any other process (the tests, the environments, which set HIRO_DATA_DIR or have the person's
    registry) keeps its own folder."""
    global _FIND_THE_SERVICE
    _FIND_THE_SERVICE = True


def _data_dir_override() -> Path | None:
    override = os.environ.get(ENV_DATA_DIR, "").strip()
    return Path(override) if override else None


def _has_registry(folder: Path) -> bool:
    """A registry of this account's own in ``folder`` (its own data folder, from HOME)."""
    try:
        (folder / REGISTRY_FILENAME).stat()
    except (FileNotFoundError, PermissionError):
        # A folder this account may not even look in isn't its own: `sudo -u hiro hiro ...` on a Mac keeps the
        # person's HOME. A fix (Ground B, phase 13): that read the person's folder as the core's own and refused.
        return False
    return True


@functools.cache
def installed_service_data_dir() -> Path | None:
    """The data folder of the HiroLeague service installed on this machine: the HIRO_DATA_DIR it names (a Windows
    service's configuration, a Linux unit, a Mac LaunchDaemon); None with no service, or one that names none. Read once
    per process. A fix (Ground B, phase 13): Linux and the Mac had no answer, so a person's `hiro` never found the
    service's workspace, which now lives in the Hiro home's data folder under the core's own account."""
    if sys.platform == "win32":
        from ..tools.service_windows import status  # here: the service's tool imports the domain

        try:
            found = status().data_dir
        except ServiceError as exc:
            log.warning(f"⚠️ Couldn't ask Windows about the HiroLeague service — {exc}")
            return None
        return Path(found) if found else None
    return data_dir_named(_installed_environment())


def _installed_environment() -> dict[str, str]:
    """The installed default service's environment, from its unit or plist (both readable by every account)."""
    if sys.platform == "darwin":
        from hiro_commons.launchd_service import installed_environment

        from ..mac_service import label

        return installed_environment(label(None))
    from hiro_commons.systemd_service import installed_environment

    from ..linux_service import SERVICE_BASE_NAME

    return installed_environment(SERVICE_BASE_NAME)


def data_dir_named(environment: dict[str, str]) -> Path | None:
    """The data folder a service's environment names (HIRO_DATA_DIR), or None. Pure."""
    found = environment.get(ENV_DATA_DIR, "").strip()
    return Path(found) if found else None


def registry_path() -> Path:
    return _app_data_dir() / REGISTRY_FILENAME


def default_workspace_path(name: str) -> Path:
    return _app_data_dir() / "workspaces" / name


# ---------------------------------------------------------------------------
# Port helpers
# ---------------------------------------------------------------------------

def http_port_for(registry: WorkspaceRegistry, slot: int) -> int:
    return registry.port_range_start + slot * PORTS_PER_SLOT


def extension_port_for(registry: WorkspaceRegistry, slot: int) -> int:
    return registry.port_range_start + slot * PORTS_PER_SLOT + PORT_OFFSET_EXTENSION


def admin_port_for(registry: WorkspaceRegistry, slot: int) -> int:
    return registry.port_range_start + slot * PORTS_PER_SLOT + PORT_OFFSET_ADMIN


def gateway_port_for(registry: WorkspaceRegistry, slot: int) -> int:
    return registry.port_range_start + slot * PORTS_PER_SLOT + PORT_OFFSET_GATEWAY


def slot_ports(registry: WorkspaceRegistry, slot: int) -> list[int]:
    start = registry.port_range_start + slot * PORTS_PER_SLOT
    return list(range(start, start + PORTS_PER_SLOT))


_MAX_SLOTS = 1000


def next_free_slot(registry: WorkspaceRegistry, is_free: Callable[[int], bool] = port_free) -> int:
    """The first slot no workspace holds whose ports are all free on this machine (a program listening on one, or a
    range Windows reserves, skips the slot)."""
    used = {e.port_slot for e in registry.workspaces.values()}
    for slot in range(_MAX_SLOTS):
        if slot not in used and all(is_free(p) for p in slot_ports(registry, slot)):
            return slot
    raise WorkspaceError(
        f"No free ports for a new workspace from {registry.port_range_start}: every one of {_MAX_SLOTS} slots has a "
        "port in use."
    )


# ---------------------------------------------------------------------------
# Registry I/O
# ---------------------------------------------------------------------------

def _read_registry(rp: Path) -> str | None:
    """The registry's text, None when there is none yet. stat, not exists(): from Python 3.14 exists() answers False
    for a file this account may not see."""
    try:
        rp.stat()
        return rp.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except PermissionError as exc:
        # Not an empty registry: read as one, a person in a normal terminal was told "No workspaces configured" about
        # the service's data folder, which admits only administrators and the service (a clean laptop, Nov 26, 2026).
        raise WorkspaceError(f"This account may not read {rp.parent}. {who_reads_the_service(sys.platform)}") from exc


def who_reads_the_service(system: str) -> str:
    """Who may read the service's data, in words. Pure. A fix (Ground B, phase 13): Linux and the Mac were told to use
    an administrator terminal, but there the core's data admits its own account and the people of its group."""
    if system == "win32":
        return "The service's data admits only administrators: run the command again from an administrator terminal."
    return ("The core's data admits its own account and the people of its group, hiro: a person the install added "
            "reads it from their next sign-in.")


def load_registry() -> WorkspaceRegistry:
    """The registry; an empty one only when there is no file yet. A broken file raises: an empty registry would make
    a new workspace with a new id, which orphans every stored key, and the next save would write over the real one."""
    rp = registry_path()
    text = _read_registry(rp)
    if text is None:
        return WorkspaceRegistry()
    try:
        return WorkspaceRegistry.model_validate_json(text)
    except ValueError as exc:  # pydantic's ValidationError, for bad JSON too
        broken = files.BrokenFileError(rp, str(exc).splitlines()[0])
        log.error(f"❌ Workspace registry unreadable — {broken}", path=str(rp))
        raise WorkspaceError(str(broken)) from exc


def registry_in(folder: Path) -> WorkspaceRegistry | None:
    """The registry in a data folder that may not be this process's own (a service's, a moved core's); None before its
    first start made it, or when it can't be read as one. A folder this account may not read raises PermissionError.
    The one reader of another folder's registry (Ground B, phase 12: three parsers, three rules for the default)."""
    try:
        text = (folder / REGISTRY_FILENAME).read_text(encoding="utf-8")
    except PermissionError:
        raise
    except OSError:
        return None
    try:
        return WorkspaceRegistry.model_validate_json(text)
    except ValueError:  # half written by a first start: read again later
        return None


def entry_in(registry: WorkspaceRegistry, identifier: str | None = None) -> WorkspaceEntry | None:
    """The workspace an identifier names (id or name), else the registry's default; with no default, its only one."""
    key = identifier or registry.default_workspace
    if key:
        return _find_entry(registry, key)
    return next(iter(registry.workspaces.values())) if len(registry.workspaces) == 1 else None


def save_registry(registry: WorkspaceRegistry) -> None:
    """Saved safely: a new file swapped in, the previous one kept (``hiro_commons.files``)."""
    files.write_text(registry_path(), registry.model_dump_json(indent=2))


# ---------------------------------------------------------------------------
# Lookup helpers
# ---------------------------------------------------------------------------

def _find_by_name(registry: WorkspaceRegistry, name: str) -> WorkspaceEntry | None:
    """Find a workspace by display name. Returns None if no match."""
    matches = [e for e in registry.workspaces.values() if e.name == name]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        ids = ", ".join(m.id[:8] for m in matches)
        raise WorkspaceError(
            f"Multiple workspaces named '{name}' (ids: {ids}). "
            "Use the workspace id instead."
        )
    return None


def _find_entry(registry: WorkspaceRegistry, identifier: str) -> WorkspaceEntry | None:
    """Find a workspace by id or name. Returns None if not found."""
    if identifier in registry.workspaces:
        return registry.workspaces[identifier]
    return _find_by_name(registry, identifier)


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

def resolve_workspace(identifier: str | None = None, *, machine: bool = False) -> tuple[WorkspaceEntry, WorkspaceRegistry]:
    """Resolve a workspace entry by id or name.

    Outside a core (a `hiro` command, a test): identifier arg → HIRO_WORKSPACE env var → registry default.
    Inside a running core (:func:`serve_only`): its own workspace, and a call for another is refused
    (:func:`own_workspace`), unless ``machine``: an action on the machine's list (the workspaces, starting or
    stopping another one's core), which the caller holds to the owner.
    Raises WorkspaceError if the workspace cannot be found.
    """
    if _OWN is not None and not machine:
        return own_workspace(identifier)
    registry = load_registry()

    if not registry.workspaces:
        raise WorkspaceError(
            "No workspaces configured. Run 'hiro workspaces create' first."
        )

    target = identifier or os.environ.get(ENV_WORKSPACE) or registry.default_workspace

    if not target:
        available = ", ".join(e.name for e in registry.workspaces.values())
        raise WorkspaceError(
            f"No workspace specified and no default set. Available: {available}"
        )

    entry = _find_entry(registry, target)
    if entry is None:
        available = ", ".join(e.name for e in registry.workspaces.values())
        raise WorkspaceError(
            f"Workspace '{target}' not found. Available: {available}"
        )

    return entry, registry


# The one workspace a running core serves, set at its start (Ground B, phase 12). A fix: a call that named no workspace
# took the machine's default, so a tool or an admin page run in one environment's core wrote another's data (env2
# wrote a chat into env0's). None outside a core.
_OWN: Path | None = None


def serve_only(workspace_path: Path | None) -> None:
    """This process is the core of ``workspace_path`` (None: it no longer is): every call in it acts on that one."""
    global _OWN
    _OWN = workspace_path


def serving() -> Path | None:
    """The workspace this process's core serves; None outside a core."""
    return _OWN


def own_workspace(identifier: str | None = None) -> tuple[WorkspaceEntry, WorkspaceRegistry]:
    """The running core's own workspace, for a call that names none or names it. A call naming another is refused,
    in words. A core whose folder isn't in the registry still serves it: its entry comes from the folder's mark."""
    own = _OWN
    if own is None:
        raise WorkspaceError("This process serves no workspace.")
    try:
        registry = load_registry()
    except WorkspaceError:
        registry = WorkspaceRegistry()
    entry = _entry_for_path(registry, own) or WorkspaceEntry(
        id=workspace_mark(own) or own.name, name=own.name, path=str(own), port_slot=0
    )
    if identifier and identifier not in (entry.id, entry.name, str(own), own.name):
        raise WorkspaceError(
            f"This core serves the workspace '{entry.name}' only: '{identifier}' is another one. "
            "Use that workspace's own core."
        )
    return entry, registry


def _entry_for_path(registry: WorkspaceRegistry, workspace_path: Path) -> WorkspaceEntry | None:
    try:
        resolved = workspace_path.resolve()
    except OSError:
        return None
    for entry in registry.workspaces.values():
        try:
            if Path(entry.path).resolve() == resolved:
                return entry
        except OSError:
            continue
    return None


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def create_workspace(
    name: str,
    *,
    path: Path | None = None,
) -> tuple[WorkspaceEntry, WorkspaceRegistry]:
    """Create a new workspace and add it to the registry.

    Returns (entry, updated_registry).  Raises WorkspaceError if the name is already taken, or the folder can't be
    this workspace's: one another workspace uses, or one that holds other files. A fix (Ground B): any folder was
    taken, so removing the workspace with purge deleted whatever it pointed at. A folder that already holds a workspace
    (a copy, hiro-work's environments) is taken as it is.
    """
    refuse_beside_service()
    registry = load_registry()

    if _find_by_name(registry, name) is not None:
        raise WorkspaceError(f"Workspace '{name}' already exists.")

    workspace_path = path or default_workspace_path(name)
    check_new_folder(registry, workspace_path)
    slot = next_free_slot(registry)
    workspace_path.mkdir(parents=True, exist_ok=True)
    close_to_others(workspace_path)

    entry = WorkspaceEntry(
        name=name,
        path=str(workspace_path),
        port_slot=slot,
    )
    registry.workspaces[entry.id] = entry
    mark_workspace(workspace_path, entry.id)

    if len(registry.workspaces) == 1:
        registry.default_workspace = entry.id

    save_registry(registry)
    return entry, registry


def refuse_beside_service() -> None:
    """The `hiro` command of a person with no workspaces of their own, on a PC with the HiroLeague service, works on
    the service's workspace: it makes no second one beside it (a fix, Ground B: a core nobody runs). A person with
    their own registry (hiro-work's environments), the service itself and anyone who names a data folder
    (HIRO_DATA_DIR) make workspaces as before."""
    service = _services_folder_in_use()
    if service is not None:
        raise WorkspaceError(
            f"The HiroLeague service is installed on this computer: its workspace, in {service}, is the one to use."
            # Linux and the Mac reach it through the hiro group, with no administrator terminal (Ground B, phase 13)
            + (" Run hiro commands from an administrator terminal to work with it." if sys.platform == "win32" else "")
        )


def _services_folder_in_use() -> Path | None:
    """The service's data folder when this process looks there (``_app_data_dir``'s fallback), else None."""
    if not _FIND_THE_SERVICE:
        return None
    override = _data_dir_override()
    if override is not None:  # pinned by the fallback (still the service's), or named by the person (not)
        return override if override == _PINNED_SERVICE else None
    if _has_registry(Path(user_data_dir(APP_NAME, appauthor=False))):
        return None
    return installed_service_data_dir()


def check_new_folder(registry: WorkspaceRegistry, folder: Path) -> None:
    """A new workspace's folder: new, empty, or a workspace's own folder no other workspace in the list uses."""
    target = folder.resolve()
    for other in registry.workspaces.values():
        if Path(other.path).resolve() == target:
            raise WorkspaceError(f"Workspace '{other.name}' already uses {folder}.")
    if folder.exists() and not folder.is_dir():
        raise WorkspaceError(f"{folder} is a file, not a folder.")
    if folder.is_dir() and any(folder.iterdir()) and not (folder / CONFIG_FILENAME).is_file():
        raise WorkspaceError(f"{folder} already holds other files: a workspace needs a new or empty folder.")


def service_group_reads() -> bool:
    """Whether this core runs as the Linux or Mac service, under its own account: its data folder, its workspace and its
    control token are then read by its group, the administrators the installer put in it (the design's phase 13). A
    core a person runs keeps them to that person alone."""
    from ..constants import ENV_SERVICE_MANAGER

    return os.environ.get(ENV_SERVICE_MANAGER, "") in ("systemd", "launchd")


def folder_mode(*, group_reads: bool) -> int:
    """0750 for a service core's folders (its group reads them), 0700 otherwise. Pure."""
    return 0o750 if group_reads else 0o700


def close_to_others(folder: Path, *, group_reads: bool = False) -> None:
    """Linux and the Mac: the folder is closed to every other account (folder_mode). A fix (Ground B): the data folder
    and the workspaces were readable by every account, the WhatsApp session file among them (a copy of it is the
    WhatsApp link). Folders, not a umask: the core unpacks the apps' releases in the Hiro home, which the apps' accounts
    must read."""
    if os.name == "posix" and folder.is_dir():
        folder.chmod(folder_mode(group_reads=group_reads))


def close_core_folders(workspace_path: Path) -> None:
    """At each start: the core's data folder and this workspace, closed to other accounts (close_to_others), open to
    the core's group when it runs as the service."""
    data = _app_data_dir()
    group_reads = service_group_reads()
    for folder in (data, workspace_path):
        try:
            close_to_others(folder, group_reads=group_reads)
        except OSError as exc:  # a folder another account owns (a shared HIRO_DATA_DIR): said, and the start goes on
            log.warning(f"⚠️ Couldn't close {folder} to other accounts — {exc}", path=str(folder))


def workspace_mark(folder: Path) -> str | None:
    """The id in a workspace folder's mark; None when it has none."""
    try:
        return (folder / WORKSPACE_MARK_FILENAME).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def mark_workspace(folder: Path, ws_id: str) -> None:
    """Write the folder's mark: the workspace this folder is."""
    files.write_text(folder / WORKSPACE_MARK_FILENAME, ws_id + "\n")


def ensure_workspace_mark(folder: Path, ws_id: str) -> None:
    """At each start: a workspace made before marks existed gets its mark, so its own purge can delete it."""
    if workspace_mark(folder) is None:
        mark_workspace(folder, ws_id)


def remove_workspace(ws_id: str, *, purge: bool = False) -> str | None:
    """Remove a workspace from the registry by id.

    With purge, also deletes its folder, only when the folder's mark names this workspace (a fix, Ground B: the folder
    was deleted whatever it was). Returns why a purge kept the folder; None when nothing was kept.
    Raises WorkspaceError if the workspace does not exist.
    """
    registry = load_registry()

    if ws_id not in registry.workspaces:
        raise WorkspaceError(f"Workspace id '{ws_id}' not found.")

    entry = registry.workspaces.pop(ws_id)

    if registry.default_workspace == ws_id:
        remaining = list(registry.workspaces.keys())
        registry.default_workspace = remaining[0] if remaining else ""

    save_registry(registry)

    if not purge:
        return None
    workspace_path = Path(entry.path)
    if not workspace_path.exists():
        return None
    if workspace_mark(workspace_path) != ws_id:
        log.warning(
            f"⚠️ Workspace folder kept — {entry.name} · its folder isn't marked as this workspace's",
            path=str(workspace_path), ws_id=ws_id,
        )
        return f"its folder {workspace_path} isn't marked as this workspace's, so it was kept: delete it by hand"
    shutil.rmtree(workspace_path, ignore_errors=True)
    return None


def rename_workspace(ws_id: str, new_name: str) -> WorkspaceEntry:
    """Rename a workspace.  Only changes the display name in the registry."""
    registry = load_registry()

    if ws_id not in registry.workspaces:
        raise WorkspaceError(f"Workspace id '{ws_id}' not found.")

    existing = _find_by_name(registry, new_name)
    if existing is not None and existing.id != ws_id:
        raise WorkspaceError(f"A workspace named '{new_name}' already exists.")

    entry = registry.workspaces[ws_id]
    entry.name = new_name
    save_registry(registry)
    return entry


def set_default_workspace(ws_id: str) -> None:
    """Set the default workspace by id. Raises WorkspaceError if not found."""
    registry = load_registry()
    if ws_id not in registry.workspaces:
        raise WorkspaceError(f"Workspace id '{ws_id}' not found.")
    registry.default_workspace = ws_id
    save_registry(registry)


def workspace_id_for_path(workspace_path: Path) -> str | None:
    """Return the registry workspace id for an on-disk path, or None if unknown."""
    entry = _entry_for_path(load_registry(), workspace_path)
    return entry.id if entry is not None else None
