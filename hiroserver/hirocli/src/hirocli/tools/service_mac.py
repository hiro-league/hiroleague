"""`hiro service` on a Mac: the server as a LaunchDaemon (``hiro_commons.launchd_service``)."""

from __future__ import annotations

import dataclasses
import os
import plistlib
from pathlib import Path

from hiro_commons.launchd_service import (
    install_service,
    installed_environment,
    plist_path,
    reload_service,
    require_mac,
    service_state,
    start_service,
    stop_service,
    uninstall_service,
)
from hiro_commons.log import Logger
from hiro_commons.systemd_service import NeedsRootError, ServiceError, ServiceUser, write_env_file

from .. import core_account as account
from .. import core_move
from .. import front_door_setup as door
from .. import linux_service as ls
from .. import mac_service as ms
from .. import release_install as rel
from ..constants import ENV_CORE_NAME, ENV_DATA_DIR
from ..domain.front_door import ENV_FRONT_DOOR
from .service_models import ServiceControlResult, ServiceInstallResult, ServiceStatusResult, ServiceUninstallResult

log = Logger.get("TOOLS.SERVICE")

_WHY_ROOT = (
    f"It writes the service to /Library/LaunchDaemons and its secrets file to {ms.HOME.as_posix()}, "
    "and asks launchd to load it."
)


def _is_root() -> bool:
    return os.geteuid() == 0


def _needs_root(action: str, verb: str, *, workspace: str | None, core_name: str | None = None) -> NeedsRootError:
    return NeedsRootError(
        f"{verb} the HiroLeague service",
        ms.sudo_command(ls.hiro_executable(), action, workspace=workspace, core_name=core_name),
        why=_WHY_ROOT,
    )


def require_install_rights(*, workspace: str | None = None, core_name: str | None = None, **_: object) -> None:
    """The install needs root: NeedsRootError with the exact sudo command otherwise."""
    require_mac()
    if not _is_root():
        raise _needs_root("install", "Installing", workspace=workspace, core_name=core_name)


ROOT = ServiceUser(name="root", uid=0, gid=0, group="wheel", home=Path("/var/root"))


def install(*, workspace: str | None = None, core_name: str | None = None, **_: object) -> ServiceInstallResult:
    """The core as a LaunchDaemon under its own hidden account (the design's phase 13), as on Linux (service_linux):
    the program root's in the Hiro home's releases, the data the core's in ``<home>/data``; a core that ran under a
    person's account moved first, and back as it was when it doesn't come up healthy."""
    require_install_rights(workspace=workspace, core_name=core_name)
    home = ms.HOME
    lay = rel.Layout(home=home, data_dir=ms.data_dir(), system="darwin")
    name = ls.service_name(workspace)
    label = ms.label(workspace)
    old = core_move.old_core("darwin", plist_path(label), _plist_user(label), installed_environment(label))
    exe = rel.install_release(lay, rel.installed_package_spec())
    rel.copy_uv_into(home, "darwin")
    core = account.ensure_account(home, "darwin")
    person = account.installing_person()
    if person:
        account.add_admin(person, "darwin")
    moved = None
    if old is not None:
        log.info(f"🚚 The core runs as {old.account}: its data moves to {lay.data_dir}, under its own account")
        stop_service(label)
        try:
            moved = core_move.copy_data(old, home)
        except ServiceError:
            start_service(label)  # nothing was moved: the core runs as before
            raise
    rel.switch_current(lay, exe.parent.parent)
    account.set_owners(home, core)
    if moved is not None:
        core_move.give_to_core(moved, home, core)
    ms.prepare_logs(core, workspace)
    try:
        # Fail before the service is changed when its account can't even start `hiro`
        ms.check_user_can_run(core, ms.program().as_posix())
        secrets = ms.secrets_file(workspace)
        # Root's; the core's account reads it through its group (the server reads it itself: a plist is world-readable)
        created = write_env_file(secrets, ms.env_file_content(name, workspace), ROOT, group=core.gid, mode=0o640)
        spec = ms.build_spec(user=core, workspace=workspace)
        if core_name:
            spec = dataclasses.replace(spec, environment={**spec.environment, ENV_CORE_NAME: core_name})
        # The machine's front door, set up by the default service only (one per machine), as the core's account.
        front = door.install_mac(core, ms.HOME) if not workspace else None
        if front is not None:
            spec = dataclasses.replace(spec, environment={**spec.environment, ENV_FRONT_DOOR: front.admin})
        account.write_sudoers(account.sudoers_text("darwin", account.admins(), home.as_posix(), label))
        path = install_service(spec)
        apps_not_set = core_move.repair_apps(home, moved.apps) if moved is not None else []
        if moved is not None and not core_move.wait_healthy(moved.data):
            raise ServiceError(f"The core didn't answer as {core.name} within {core_move.HEALTH_TIMEOUT_S} s")
    except ServiceError as exc:
        if moved is None:
            raise
        copy = core_move.put_back(moved, home, lambda: _restore_plist(label, old))
        raise ServiceError(f"{exc}. The move went back: the core runs as {old.account} again, on {old.data}; the copy "
                           f"is in {copy} for a look ({ms.log_file(workspace).as_posix()} says why).") from exc
    rel.prune_releases(lay, current=exe.parent.parent)
    log.info("✅ HiroLeague service installed and started — HiroServer · service", service=label, account=core.name)
    return ServiceInstallResult(
        service=spec.label,
        manager="launchd",
        user=core.name,
        definition_path=path.as_posix(),
        secrets_file=secrets.as_posix(),
        secrets_file_created=created,
        exec_start=" ".join(spec.program_args),
        started=True,
        edit_secrets=f"sudo nano '{secrets.as_posix()}'",
        restart_command=f"sudo launchctl kickstart -k system/{spec.label}",
        logs=f"{ms.log_file(workspace).as_posix()} (before the server's own log opens), then the workspace's logs",
        data_dir=lay.data_dir.as_posix(),
        admins=account.admins(),
        sudo_lines=str(account.SUDOERS_FILE),
        by_hand=account.lines_by_hand(),
        moved_from=str(old.data) if old is not None else None,
        kept_folder=str(moved.kept) if moved is not None else None,
        apps_not_set=apps_not_set,
        front_door=front.service if front else None,
        front_door_account=front.account if front else None,
    )


def _restore_plist(label: str, old: core_move.OldCore) -> None:
    """A failed move's way back: the person's plist as it was, loaded again (launchd starts it)."""
    plist_path(label).write_bytes(old.text)
    reload_service(label)


def uninstall(*, workspace: str | None = None) -> ServiceUninstallResult:
    require_mac()
    if not _is_root():
        raise _needs_root("uninstall", "Removing", workspace=workspace)
    label = ms.label(workspace)
    removed = uninstall_service(label)
    front = door.uninstall_mac(ms.HOME) if not workspace else door.FrontDoorRemoved(False)
    account_kept = account.remove_account("darwin") if not workspace else ""
    secrets = ms.secrets_file(workspace)
    left = secrets.exists()
    return ServiceUninstallResult(
        service=label, removed=removed, secrets_file=secrets.as_posix() if left else None,
        kept=[ms.data_dir().as_posix(), ms.HOME.as_posix()] + ([account_kept] if account_kept else []),
        delete_secrets=f"sudo rm '{secrets.as_posix()}'" if left else None, front_door_removed=front.removed,
        https_on_devices=front.https,
    )


def _plist_user(label: str) -> str:
    try:
        with plist_path(label).open("rb") as fh:
            return str(plistlib.load(fh).get("UserName", ""))
    except (OSError, plistlib.InvalidFileException):
        log.debug("The LaunchDaemon's plist can't be read for its user — HiroServer · service", exc_info=True)
        return ""


def status(*, workspace: str | None = None) -> ServiceStatusResult:
    require_mac()
    label = ms.label(workspace)
    state = service_state(label)
    secrets = ms.secrets_file(workspace)
    try:
        exe = ls.hiro_executable()
    except Exception:
        # Only used to print the exact install command; status itself doesn't need it.
        log.debug("hiro executable not found for the status hint — HiroServer · service", exc_info=True)
        exe = "hiro"
    return ServiceStatusResult(
        service=label,
        manager="launchd",
        installed=state.installed,
        running=state.state == "running",
        state=state.state,
        detail=f"last exit code {state.last_exit_code}" if state.last_exit_code else "",
        at_boot=True if state.installed else None,  # RunAtLoad: a loaded LaunchDaemon starts at every boot
        boot_detail="RunAtLoad",
        main_pid=state.pid,
        active_since_iso=None,
        user=_plist_user(label) if state.installed else "",
        restarts=(state.runs - 1) if state.runs else None,
        definition_path=state.plist_path.as_posix() if state.plist_path else None,
        secrets_file=secrets.as_posix() if secrets.exists() else None,
        install_command=f"sudo {exe} service install",
        logs=ms.log_file(workspace).as_posix(),
        data_dir=installed_environment(label).get(ENV_DATA_DIR) or None,
    )


def _control(action: str, workspace: str | None) -> ServiceControlResult:
    require_mac()
    if not _is_root():
        raise _needs_root(action, "Starting" if action == "start" else "Stopping", workspace=workspace)
    label = ms.label(workspace)
    (start_service if action == "start" else stop_service)(label)
    state = service_state(label)
    return ServiceControlResult(
        service=label, action="started" if action == "start" else "stopped", state=state.state, main_pid=state.pid,
    )


def start(*, workspace: str | None = None) -> ServiceControlResult:
    return _control("start", workspace)


def stop(*, workspace: str | None = None) -> ServiceControlResult:
    return _control("stop", workspace)
