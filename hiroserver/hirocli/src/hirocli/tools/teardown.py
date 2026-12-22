"""Taking workspaces down: what `hiro uninstall`, `hiro workspaces teardown` and `hiro workspaces remove` do to each
(issue 430). Planned first, so the person reads exactly what will happen to which workspace before anything does.

For each workspace: its OS service first (a service would start the server again), only when that service runs *this*
registry's workspace (a Windows service keeps its own workspaces, in its own data folder, so a same-named workspace
here is another one); then its server; then, with purge, its folder. A service that needs an administrator to go
stops the rest for that workspace: its server and folder stay, since the service still runs them, and the words say
what to run. `uninstall` also takes the standalone gateways (`hirogate`) down.

`uninstall`, and a teardown with purge, remove each app the workspace's core installed before anything else of it (the
owner's decision, Ground B): its service, its account and the core's right on it, then the core forgets it, as `hiro
extension remove` does. Its data is kept, or deleted with purge, as the core's own. The apps are read from the
workspace's installs table when the plan is made, before anything is removed: the table goes with the workspace's
folder (read_apps, the one step both take).
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.process import read_running_pid
from hiro_commons.systemd_service import NeedsRootError, ServiceError
from hiro_commons.winsw_service import NeedsAdminError

from ..constants import PID_FILENAME
from ..domain.workspace import WorkspaceEntry, WorkspaceRegistry, load_registry, registry_path, remove_workspace
from . import server_control as ctrl

log = Logger.get("TOOLS.TEARDOWN")


# Hiro can't take its certificate off a device, and doesn't know which ones trust it.
HTTPS_ON_DEVICES = ("the devices set up for https still trust Hiro's certificate: remove \"Hiro League\" from each "
                    "device's certificates by hand")


@dataclass
class AppTeardown:
    """An app the workspace's core installed, removed first by the uninstall."""

    key: str
    title: str
    data: str  # its data folder (under the Hiro home it was installed in): kept, or deleted with purge
    purge: bool


class AppNotRemoved(Exception):
    """An installed app's removal didn't happen (declined, or it failed); the message is for people."""


# What removes one installed app for the uninstall, given by the CLI, which asks for the administrator's yes
# (commands/uninstall_apps.py): (the workspace's folder, its id, the app). Raises AppNotRemoved.
AppRemover = Callable[[Path, str, AppTeardown], None]


@dataclass
class WorkspaceTeardown:
    id: str
    name: str
    path: str
    running: bool
    service: str | None  # the OS service that runs this workspace, removed first
    service_workspace: str | None  # what `hiro service uninstall --workspace` takes for it (None: the default service)
    purge: bool  # its folder is deleted
    leaves_list: bool  # its registry entry goes
    done: list[str] = field(default_factory=list)
    problem: str | None = None  # why the rest was left (a service only an administrator can remove)
    folder_kept: str | None = None  # why a purge kept the folder (it isn't marked as this workspace's)
    apps: list[AppTeardown] = field(default_factory=list)  # removed first (uninstall only)
    apps_unread: bool = False  # its installed apps couldn't be read: nothing of it is touched


@dataclass
class GatewayTeardown:
    name: str
    path: str
    running: bool
    purge: bool
    done: list[str] = field(default_factory=list)
    problem: str | None = None


@dataclass
class TeardownPlan:
    workspaces: list[WorkspaceTeardown] = field(default_factory=list)
    gateways: list[GatewayTeardown] = field(default_factory=list)

    def lines(self) -> list[str]:
        """What will happen, one line per workspace and gateway, in words."""
        out = [_workspace_line(w) for w in self.workspaces]
        out += [_gateway_line(g) for g in self.gateways]
        return out


def _workspace_line(w: WorkspaceTeardown) -> str:
    if w.apps_unread:
        return (f"Workspace '{w.name}' ({w.path}): its installed apps can't be read, so nothing of it is touched "
                "(see the CLI log).")
    parts = [f"its app {a.title} ({a.key}) is removed first: its service and account (needs an administrator); its "
             f"data in {a.data} is {'deleted' if a.purge else 'kept'}" for a in w.apps]
    if w.service:
        parts.append(f"its service {w.service} is removed (needs an administrator)")
    parts.append("its server is stopped" if w.running else "its server isn't running")
    parts.append("its folder is deleted" if w.purge else "its folder is kept")
    if w.leaves_list:
        parts.append("it leaves the workspace list")
    return f"Workspace '{w.name}' ({w.path}): " + "; ".join(parts) + "."


def _gateway_line(g: GatewayTeardown) -> str:
    what = "stopped" if g.running else "not running"
    rest = "its files are deleted and it leaves the list" if g.purge else "its files are kept"
    return f"Gateway '{g.name}' ({g.path}): {what}; {rest}."


def _same_path(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _service_running(entry: WorkspaceEntry, is_default: bool) -> tuple[str, str | None] | None:
    """The installed OS service that runs this workspace: (its name, the --workspace it was installed with)."""
    from .service import system_module

    candidates = [entry.name] + ([None] if is_default else [])
    for asked in candidates:
        try:
            st = system_module().status(workspace=asked)
        except ServiceError as exc:  # no service manager here (or an unsupported system): no service to remove
            log.debug("No service status for the workspace", workspace=entry.name, error=str(exc))
            return None
        if not st.installed:
            continue
        # The service names its data folder on every system (HIRO_DATA_DIR). A fix (Ground B, phase 13): Linux and the
        # Mac matched the account it runs as to this one, and the core runs under its own account now.
        if st.data_dir and _same_path(st.data_dir, registry_path().parent):
            return st.service, asked
    return None


def plan_workspace(entry: WorkspaceEntry, registry: WorkspaceRegistry, *, purge: bool, leaves_list: bool) -> WorkspaceTeardown:
    service = _service_running(entry, registry.default_workspace == entry.id)
    return WorkspaceTeardown(
        id=entry.id,
        name=entry.name,
        path=entry.path,
        running=read_running_pid(Path(entry.path), PID_FILENAME) is not None,
        service=service[0] if service else None,
        service_workspace=service[1] if service else None,
        purge=purge,
        leaves_list=leaves_list or purge,
    )


def installed_apps(workspace_path: Path, *, purge: bool) -> list[AppTeardown]:
    """The apps the workspace's core installed (its installs table), each with its data folder. Raises sqlite3.Error
    or OSError when the table can't be read."""
    from ..domain import installs
    from ..domain.db import db_path
    from ..domain.hiro_home import app_folder

    if not db_path(workspace_path).exists():  # a workspace never started has none (and gets no database here)
        return []
    return [AppTeardown(key=r.key, title=r.title, data=str(app_folder(r.key, Path(r.home)).data), purge=purge)
            for r in installs.list_installs(workspace_path)]


def read_apps(w: WorkspaceTeardown, *, purge: bool) -> None:
    """The apps the workspace's core installed, into its plan: removed first when it is carried out. A fix (Ground
    B): uninstalling the core, or purging a workspace, left every installed app behind (its service, account and sudo
    rule), and the purge deleted the table that named them. Read before anything is removed; a table that can't be
    read leaves the whole workspace as it is."""
    try:
        w.apps = installed_apps(Path(w.path), purge=purge)
    except (sqlite3.Error, OSError):
        log.error(f"❌ A workspace's installed apps couldn't be read: it is left as it is — {w.name}", path=w.path,
                  exc_info=True)
        w.apps_unread = True


def plan_uninstall(*, purge: bool) -> TeardownPlan:
    """Every workspace of this registry, each with the apps its core installed, and every standalone gateway."""
    registry = load_registry()
    plan = TeardownPlan(
        workspaces=[plan_workspace(e, registry, purge=purge, leaves_list=purge) for e in registry.workspaces.values()]
    )
    for w in plan.workspaces:
        read_apps(w, purge=purge)
    try:
        from hirogateway.service import get_status

        gateways = get_status().instances
    except Exception as exc:  # the gateway package or its registry unreadable: say so, take the workspaces down
        log.warning("⚠️ The standalone gateways couldn't be listed: they are left as they are", error=str(exc))
        gateways = []
    plan.gateways = [GatewayTeardown(name=g.name, path=g.path, running=g.running, purge=purge) for g in gateways]
    return plan


def carry_out_workspace(w: WorkspaceTeardown, remove_app: AppRemover | None = None) -> None:
    from .service import ServiceUninstallTool

    if w.apps_unread:
        w.problem = "its installed apps couldn't be read, so nothing of it was touched (see the CLI log)"
        return
    for a in w.apps:  # first: the core still runs, and forgets each one
        if remove_app is None:
            w.problem = (f"its app {a.title} is removed first, by the hiro command in a terminal (`hiro uninstall`, "
                         "`hiro workspaces teardown --purge`): it asks for an administrator")
            return
        try:
            remove_app(Path(w.path), w.id, a)
        except AppNotRemoved as exc:
            w.problem = f"its app {a.title} wasn't removed ({exc}): the rest of it is kept"
            return
        w.done.append(f"app {a.title} removed, its data " + ("deleted" if a.purge else f"kept in {a.data}"))
    if w.service:
        try:
            removed = ServiceUninstallTool().execute(workspace=w.service_workspace)
            w.done.append(f"service {w.service} removed")
            if removed.https_on_devices:
                w.done.append(HTTPS_ON_DEVICES)
        except (NeedsAdminError, NeedsRootError) as exc:
            # The service still runs the server and its folder: both stay until it is gone.
            w.problem = f"its service {w.service} needs an administrator to remove: run {exc.command}, then again"
            return
        except ServiceError as exc:
            w.problem = f"its service {w.service} couldn't be removed ({exc}): its server and folder are kept"
            return
    try:
        was_running, _ = ctrl.stop_server(Path(w.path))
    except ctrl.ServerNotStopped as exc:  # never delete the folder of a server that may still run
        w.problem = f"its server wasn't stopped ({exc}): its folder is kept"
        return
    if was_running:
        w.done.append("server stopped")
    if w.leaves_list:
        kept = remove_workspace(w.id, purge=w.purge)
        if kept:
            w.folder_kept = kept
            w.done.append(f"left the list; {kept}")
        else:
            w.done.append("folder deleted, left the list" if w.purge else "left the list")


def carry_out_gateway(g: GatewayTeardown) -> None:
    from hirogateway.instance import GatewayInstanceError
    from hirogateway.service import teardown_instance

    try:
        result = teardown_instance(g.name, purge=g.purge)
    except GatewayInstanceError as exc:
        g.problem = str(exc)
        return
    if result.stopped:
        g.done.append("stopped")
    if result.purged:
        g.done.append("files deleted")


def carry_out(plan: TeardownPlan, remove_app: AppRemover | None = None) -> TeardownPlan:
    for w in plan.workspaces:
        carry_out_workspace(w, remove_app)
    for g in plan.gateways:
        carry_out_gateway(g)
    return plan
