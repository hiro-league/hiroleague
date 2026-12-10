"""The one move of a core that ran under a person's account to its own (the design's phase 13, "The move of a core that
ran under a person's account"): run by the service install itself, as root, when the installed unit or plist names a
person. Simone moves this way once, after the deploy that ships it.

    stop the service ─ copy the person's data folder into <home>/data ─ check the copy ─ the registry's paths follow
    ─ the copy, the channels and the apps' folders given to the core's account ─ the old folder renamed, kept
    ─ (the install writes the new unit and starts the core) ─ healthy? done : back as it was

Going back (``put_back``) stops the new core, writes the old unit or plist again, renames the old folder back, gives
the apps back to the person's account and starts the core as before. The copy stays beside it, renamed, for a look.
No database changes: the workspace is copied whole and checked (every file's size, SQLite's integrity check).
"""

from __future__ import annotations

import json
import os
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from hiro_commons.constants.storage import REGISTRY_FILENAME
from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.systemd_service import ServiceError, ServiceUser

from .constants import ENV_DATA_DIR
from .core_account import CORE_ACCOUNT, data_folder, moved_name

log = Logger.get("CLI.SERVICE")

SQLITE_HEADER = b"SQLite format 3\x00"
SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")
HEALTH_TIMEOUT_S = 240  # the server deploy's (deploy/deploy.sh): a first start on a large graph takes minutes
_POLL_S = 3.0


@dataclass(frozen=True)
class OldCore:
    """A core that runs under a person's account: who, where its data is, and its unit or plist as it was."""

    account: str
    uid: int
    gid: int
    data: Path
    definition: Path
    text: bytes


@dataclass
class Moved:
    """What the move did, for going back and for the person."""

    old: OldCore
    data: Path  # <home>/data
    kept: Path  # the old folder, renamed
    apps: list[tuple[str, str]] = field(default_factory=list)  # (key, command) of each app the core installed
    files: int = 0
    size: int = 0


def person_data_folder(system: str, person_home: Path) -> Path:
    """Where a person's `hiro` keeps its data (platformdirs' folder for another account's home). Pure."""
    if system == "darwin":
        return person_home / "Library" / "Application Support" / "hiro"
    return person_home / ".local" / "share" / "hiro"


def runs_as_person(runs_as: str) -> bool:
    """Whether a service's account (its unit's User=, its plist's UserName) is a person's: neither the core's own nor
    root's. Such a core is the one the install moves."""
    return bool(runs_as) and runs_as not in (CORE_ACCOUNT, "root")


def old_core(system: str, definition: Path, runs_as: str, environment: dict[str, str]) -> OldCore | None:
    """The installed core when it runs under a person's account (``runs_as``: its unit's User=, its plist's UserName);
    None when there is none, or it runs as the core's own account already."""
    if not runs_as_person(runs_as) or not definition.is_file():
        return None
    import pwd

    try:
        pw = pwd.getpwnam(runs_as)
    except KeyError as exc:
        raise ServiceError(f"The core's service runs as {runs_as}, who isn't on this system: nothing was moved.") from exc
    named = environment.get(ENV_DATA_DIR, "").strip()
    data = Path(named) if named else person_data_folder(system, Path(pw.pw_dir))
    return OldCore(account=runs_as, uid=pw.pw_uid, gid=pw.pw_gid, data=data, definition=definition,
                   text=definition.read_bytes())


# ---------------------------------------------------------------------------
# The copy and its check
# ---------------------------------------------------------------------------


def tree_sizes(folder: Path) -> dict[str, int]:
    """Every file under ``folder`` (links as links) by its path from there, with its size."""
    sizes: dict[str, int] = {}
    for root, dirs, files in os.walk(folder, followlinks=False):
        for name in (*files, *(d for d in dirs if (Path(root) / d).is_symlink())):
            path = Path(root) / name
            sizes[path.relative_to(folder).as_posix()] = os.lstat(path).st_size
    return sizes


def copy_problems(source: dict[str, int], copy: dict[str, int]) -> list[str]:
    """What differs between a folder's files and its copy's (tree_sizes), in words; empty when it is whole. Pure."""
    problems = [f"{name} is missing in the copy" for name in sorted(source.keys() - copy.keys())]
    problems += [f"{name} is in the copy only" for name in sorted(copy.keys() - source.keys())]
    problems += [f"{name}: {source[name]} bytes, its copy {copy[name]}"
                 for name in sorted(source.keys() & copy.keys()) if source[name] != copy[name]]
    return problems


def _is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False


def unsound_databases(folder: Path) -> list[str]:
    """The SQLite databases under ``folder`` whose integrity check isn't "ok", with its first words."""
    bad: list[str] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.name.endswith(SQLITE_SIDE_FILES) or not _is_sqlite(path):
            continue
        try:
            with opened(f"file:{path.as_posix()}?mode=ro", uri=True) as conn:
                result = conn.execute("PRAGMA integrity_check").fetchone()
        except Exception as exc:  # noqa: BLE001 — any failure to read it makes the copy unsound; said in words
            log.warning("⚠️ A database of the core's copy couldn't be checked — HiroServer · service",
                        path=str(path), error=str(exc))
            bad.append(f"{path.relative_to(folder).as_posix()}: {exc}")
            continue
        if not result or result[0] != "ok":
            bad.append(f"{path.relative_to(folder).as_posix()}: {result[0] if result else 'no answer'}")
    return bad


def rewrite_paths(registry: dict, old: str, new: str) -> dict:
    """The registry with each workspace's folder under ``old`` moved under ``new``. Pure."""
    out = json.loads(json.dumps(registry))
    base = old.rstrip("/\\")
    for entry in (out.get("workspaces") or {}).values():
        path = str(entry.get("path", ""))
        if path == base or path.startswith((base + "/", base + "\\")):
            entry["path"] = new.rstrip("/\\") + path[len(base):]
    return out


def copy_data(old: OldCore, home: Path) -> Moved:
    """The person's data folder copied into ``<home>/data`` and checked (every file and its size, every SQLite
    database's integrity), the registry's paths moved with it. ServiceError when the copy can't be made or isn't whole:
    the copy is removed and nothing else changed."""
    data = data_folder(home)
    if not old.data.is_dir():
        raise ServiceError(f"The core's data folder {old.data} isn't there: nothing was moved.")
    if data.exists() and any(data.iterdir()):
        raise ServiceError(f"{data} already holds files: move them away, then run the install again. Nothing was moved.")
    kept = moved_name(old.data)
    if kept.exists():
        raise ServiceError(f"{kept} already exists (an earlier move's): move it away, then run the install again.")
    need = sum(tree_sizes(old.data).values())
    free = shutil.disk_usage(home).free
    if need * 1.1 > free:
        raise ServiceError(f"Not enough disk space to copy the core's data: {need / 1e6:.0f} MB to copy, "
                           f"{free / 1e6:.0f} MB free in {home}. Nothing was moved.")
    data.mkdir(mode=0o750, parents=True, exist_ok=True)
    try:
        shutil.copytree(old.data, data, symlinks=True, dirs_exist_ok=True)
        source, copy = tree_sizes(old.data), tree_sizes(data)
        problems = copy_problems(source, copy) + unsound_databases(data)
        if problems:
            raise ServiceError("The copy of the core's data isn't whole: " + "; ".join(problems[:5]) +
                               ". Nothing was moved.")
        registry = data / REGISTRY_FILENAME
        if registry.is_file():
            text = json.loads(registry.read_text(encoding="utf-8"))
            registry.write_text(json.dumps(rewrite_paths(text, str(old.data), str(data)), indent=2), encoding="utf-8")
    except (OSError, ValueError) as exc:
        _remove_copy(data)
        raise ServiceError(f"Copying the core's data into {data} failed: {exc}. Nothing was moved.") from exc
    except ServiceError:
        _remove_copy(data)
        raise
    moved = Moved(old=old, data=data, kept=kept, files=len(source), size=sum(source.values()))
    moved.apps = installed_apps(data)
    log.info(f"✅ The core's data copied and checked — {len(source)} files, {moved.size / 1e6:.1f} MB",
             source=str(old.data), copy=str(data))
    return moved


def _remove_copy(data: Path) -> None:
    """Only the copy this move made."""
    shutil.rmtree(data, ignore_errors=True)


def installed_apps(data: Path) -> list[tuple[str, str]]:
    """The apps each workspace's core installed (its installs table): their key and command, to set them up again for
    the core's new account."""
    found: list[tuple[str, str]] = []
    try:
        registry = json.loads((data / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    from .domain.db import db_path

    for entry in (registry.get("workspaces") or {}).values():
        db = db_path(Path(entry["path"]))
        if not db.is_file():
            continue
        try:
            with opened(f"file:{db.as_posix()}?mode=ro", uri=True) as conn:
                rows = conn.execute("SELECT key, command FROM installs").fetchall()
        except Exception:  # noqa: BLE001 — no installs table (a core that never installed an app): none to set up
            log.debug("No installed apps read", db=str(db), exc_info=True)
            continue
        found += [(str(k), str(c or "")) for k, c in rows]
    return sorted(set(found))


def give_tree(folder: Path, uid: int, gid: int, *, skip: tuple[str, ...] = ()) -> None:
    """``folder`` and everything in it to that owner, never through a link; ``skip`` names folders under it left as
    they are (an app's data, the app's own)."""
    if not folder.exists():
        return
    for root, dirs, files in os.walk(folder, followlinks=False):
        here = Path(root)
        dirs[:] = [d for d in dirs if (here / d).relative_to(folder).as_posix() not in skip]
        os.chown(here, uid, gid, follow_symlinks=False)
        for name in (*dirs, *files):
            os.chown(here / name, uid, gid, follow_symlinks=False)


def give_apps(home: Path, apps: list[tuple[str, str]], uid: int, gid: int) -> None:
    """The apps' folders the core changes (``apps/``, each app's but its data) to an account: the app system refuses a
    folder another account owns (app_system.core_folders)."""
    apps_root = home / "apps"
    if not apps_root.is_dir():
        return
    os.chown(apps_root, uid, gid, follow_symlinks=False)
    for key, _command in apps:
        give_tree(apps_root / key, uid, gid, skip=("data",))


def repair_apps(home: Path, apps: list[tuple[str, str]]) -> list[str]:
    """Each installed app's account, service and rights set up again for the core's account now in the unit or plist
    (the app system's repair: its polkit rule or sudoers line names the core's account). Returns the apps that
    couldn't be, in words; the install goes on."""
    from . import app_system
    from .domain.system_job import INSTALL, JobRefused, SystemJob, check_job

    failed: list[str] = []
    for key, command in apps:
        try:
            job = check_job(SystemJob(action=INSTALL, key=key, command=command), home)
            app_system.apply(job, INSTALL)
        except (ServiceError, JobRefused, OSError) as exc:
            log.warning(f"⚠️ An app couldn't be set up for the core's account — {key}", error=str(exc))
            failed.append(f"{key}: {exc}")
    return failed


def give_to_core(moved: Moved, home: Path, core: ServiceUser) -> None:
    """The copy, the channels and the apps' folders to the core's account; the old folder renamed, kept."""
    give_tree(moved.data, core.uid, core.gid)
    moved.data.chmod(0o750)
    give_tree(home / "channels", core.uid, core.gid)
    give_apps(home, moved.apps, core.uid, core.gid)
    moved.old.data.rename(moved.kept)
    log.info("✅ The core's old data folder renamed, kept until deleted — HiroServer · service", kept=str(moved.kept))


def put_back(moved: Moved, home: Path, restore_definition: Callable[[], None]) -> Path:
    """Back as it was: the old folder under its own name, the copy beside the data folder for a look, the channels and
    the apps the person's account's again, and the old unit or plist (``restore_definition``, which starts it).
    Returns where the copy went."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    failed_copy = moved.data.with_name(f"{moved.data.name}.failed-{stamp}")
    if moved.kept.exists() and not moved.old.data.exists():
        moved.kept.rename(moved.old.data)
    if moved.data.exists():
        moved.data.rename(failed_copy)
    give_tree(home / "channels", moved.old.uid, moved.old.gid)
    give_apps(home, moved.apps, moved.old.uid, moved.old.gid)
    restore_definition()
    repair_apps(home, moved.apps)
    log.warning("⚠️ The move went back: the core runs as before — HiroServer · service", account=moved.old.account,
                copy=str(failed_copy))
    return failed_copy


# ---------------------------------------------------------------------------
# Is the moved core healthy?
# ---------------------------------------------------------------------------


def health_target(data: Path) -> tuple[str, Path] | None:
    """The default workspace's /status address and its control token's file, from the registry; None before its first
    start made it."""
    from .domain.control_token import token_path
    from .domain.workspace import WorkspaceRegistry, http_port_for

    try:
        registry = WorkspaceRegistry.model_validate_json((data / REGISTRY_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = registry.workspaces.get(registry.default_workspace) or next(iter(registry.workspaces.values()), None)
    if entry is None:
        return None
    return f"http://127.0.0.1:{http_port_for(registry, entry.port_slot)}/status", token_path(Path(entry.path))


def answers_running(url: str, token: str) -> bool:
    """One ask of /status with the token: True when it answers 200 with "running": true."""
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})  # noqa: S310 — 127.0.0.1
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:  # noqa: S310
            body = json.loads(answer.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, ValueError):
        return False
    return bool(body.get("running")) if isinstance(body, dict) else False


def wait_healthy(data: Path, timeout_s: float = HEALTH_TIMEOUT_S) -> bool:
    """Whether the core started on ``data`` answers /status, running, within the time: the server deploy's own
    check (deploy/deploy.sh), the token read at each try (each start writes its own)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        target = health_target(data)
        if target is not None:
            url, token_file = target
            try:
                token = token_file.read_text(encoding="ascii").strip()
            except OSError:
                token = ""
            if token and answers_running(url, token):
                return True
        time.sleep(_POLL_S)
    return False
