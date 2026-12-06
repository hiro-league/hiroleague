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

import os
import shutil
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
    override = os.environ.get(ENV_DATA_DIR, "").strip()
    if override:
        return Path(override)
    return Path(user_data_dir(APP_NAME, appauthor=False))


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
        raise WorkspaceError(
            f"This account may not read {rp.parent}. The service's data admits only administrators: run the command "
            "again from an administrator terminal."
        ) from exc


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

def resolve_workspace(identifier: str | None = None) -> tuple[WorkspaceEntry, WorkspaceRegistry]:
    """Resolve a workspace entry by id or name.

    Resolution order: identifier arg → HIRO_WORKSPACE env var → registry default.
    Raises WorkspaceError if the workspace cannot be found.
    """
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


def close_to_others(folder: Path) -> None:
    """Linux and the Mac: the folder is its owner's alone (0700). A fix (Ground B): the data folder and the workspaces
    were readable by every account, the WhatsApp session file among them (a copy of it is the WhatsApp link). Folders,
    not a umask: the core unpacks the apps' releases in the Hiro home, which the apps' accounts must read."""
    if os.name == "posix" and folder.is_dir():
        folder.chmod(0o700)


def close_core_folders(workspace_path: Path) -> None:
    """At each start: the core's data folder and this workspace, closed to other accounts (close_to_others)."""
    data = _app_data_dir()
    for folder in (data, workspace_path):
        try:
            close_to_others(folder)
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
    registry = load_registry()
    try:
        resolved = workspace_path.resolve()
    except OSError:
        return None
    for entry in registry.workspaces.values():
        try:
            if Path(entry.path).resolve() == resolved:
                return entry.id
        except OSError:
            continue
    return None
