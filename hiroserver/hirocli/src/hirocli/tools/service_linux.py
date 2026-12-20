"""`hiro service` on Linux: the server as a systemd system service (``hiro_commons.systemd_service``)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.systemd_service import (
    NeedsRootError,
    ServiceError,
    ServiceUser,
    check_user_can_run,
    daemon_reload,
    env_file_path,
    install_service,
    installed_environment,
    is_root,
    require_linux,
    service_state,
    restart_service,
    start_service,
    stop_service,
    uninstall_service,
    unit_file_name,
    unit_path,
)

from .. import core_account as account
from .. import core_move
from .. import front_door_setup as door
from .. import linux_service as ls
from .. import release_install as rel
from ..constants import ENV_CORE_NAME, ENV_DATA_DIR
from ..domain.front_door import ENV_FRONT_DOOR
from ..services.face import browser as face_browser
from .service_models import ServiceControlResult, ServiceInstallResult, ServiceStatusResult, ServiceUninstallResult

log = Logger.get("TOOLS.SERVICE")


def _logs(unit: str) -> str:
    return f"journalctl -u {unit} -f"


def require_install_rights(*, workspace: str | None = None, core_name: str | None = None, **_: object) -> None:
    """The install needs root: NeedsRootError with the exact sudo command otherwise."""
    require_linux()
    if not is_root():
        raise NeedsRootError(
            "Installing the HiroLeague service",
            ls.sudo_command(ls.hiro_executable(), "install", workspace=workspace, core_name=core_name),
        )


ROOT = ServiceUser(name="root", uid=0, gid=0, group="root", home=Path("/root"))


def install(*, workspace: str | None = None, core_name: str | None = None, **_: object) -> ServiceInstallResult:
    """The core as ``hiro.service`` under its own account (the design's phase 13): the program in the Hiro home's
    releases, root's; the data in ``<home>/data``, the core's; its account, its group with the person installing, the
    sudo lines; a core that ran under a person's account moved first (core_move), and back as it was when it doesn't
    come up healthy."""
    require_install_rights(workspace=workspace, core_name=core_name)
    home = Path(ls.home())
    lay = rel.Layout(home=home, data_dir=Path(ls.data_dir(str(home))), system="linux")
    name = ls.service_name(workspace)
    unit = unit_file_name(name)
    old = core_move.old_core("linux", Path(str(unit_path(name))), service_state(name).user,
                             installed_environment(name))
    # The program first, while a running core goes on: root's, in a new release
    exe = rel.install_release(lay, rel.installed_package_spec())
    rel.copy_uv_into(home, "linux")
    core = account.ensure_account(home, "linux")
    person = account.installing_person()
    if person:
        account.add_admin(person, "linux")
    moved = None
    if old is not None:
        log.info(f"🚚 The core runs as {old.account}: its data moves to {lay.data_dir}, under its own account")
        stop_service(name)
        try:
            moved = core_move.copy_data(old, home)
        except ServiceError:
            start_service(name)  # nothing was moved: the core runs as before
            raise
    rel.switch_current(lay, exe.parent.parent)
    account.set_owners(home, core)
    if moved is not None:
        core_move.give_to_core(moved, home, core)
    spec = ls.build_spec(user=core.name, group=core.group, workspace=workspace, home_folder=ls.home())
    if core_name:
        spec = dataclasses.replace(spec, environment={**spec.environment, ENV_CORE_NAME: core_name})
    try:
        # Fail before the service is changed when its account can't even start `hiro`
        check_user_can_run(core, [spec.exec_args[0], "--help"])
        # The machine's front door, set up by the default service only (one per machine), before the core starts: the
        # core's account joins Caddy's group here, which a process started after it has.
        front = door.install_linux(core) if not workspace else None
        # The face's browser is the core's own download (services/face/browser.py); its system libraries need root
        face = face_browser.install_libraries()
        if front is not None:
            spec = dataclasses.replace(spec, environment={**spec.environment, ENV_FRONT_DOOR: front.admin})
        account.write_sudoers(account.sudoers_text("linux", account.admins(), ls.home(), unit))
        env_created = install_service(spec, ROOT, ls.env_file_content(spec.name), start=False)
        apps_not_set = core_move.repair_apps(home, moved.apps) if moved is not None else []
        # A fix: `start` left a running core on its old release and unit when the install ran again (an upgrade)
        restart_service(name)
        if moved is not None and not core_move.wait_healthy(moved.data):
            raise ServiceError(f"The core didn't answer as {core.name} within {core_move.HEALTH_TIMEOUT_S} s")
    except ServiceError as exc:
        if moved is None:
            raise
        copy = core_move.put_back(moved, home, lambda: _restore_unit(name, old))
        raise ServiceError(f"{exc}. The move went back: the core runs as {old.account} again, on {old.data}; the copy "
                           f"is in {copy} for a look (`journalctl -u {unit}` says why).") from exc
    # Once the service runs the new release: the old ones go, past the newest three
    rel.prune_releases(lay, current=exe.parent.parent)
    log.info("✅ HiroLeague service installed and started — HiroServer · service", service=unit, account=core.name)
    return ServiceInstallResult(
        service=unit,
        manager="systemd",
        user=core.name,
        definition_path=str(unit_path(spec.name)),
        secrets_file=str(spec.env_file),
        secrets_file_created=env_created,
        exec_start=" ".join(spec.exec_args),
        started=True,
        edit_secrets=f"sudoedit {spec.env_file}",
        restart_command=f"sudo systemctl restart {unit}",
        logs=_logs(unit),
        data_dir=ls.data_dir(ls.home()),
        admins=account.admins(),
        sudo_lines=str(account.SUDOERS_FILE),
        by_hand=account.lines_by_hand(),
        moved_from=str(old.data) if old is not None else None,
        kept_folder=str(moved.kept) if moved is not None else None,
        apps_not_set=apps_not_set,
        front_door=front.service if front else None,
        front_door_account=front.account if front else None,
        front_door_names=front.names if front else None,
        face_libraries=face,
    )


def _restore_unit(name: str, old: core_move.OldCore) -> None:
    """A failed move's way back: the new core stopped, the person's unit as it was, started."""
    stop_service(name)
    Path(str(unit_path(name))).write_bytes(old.text)
    daemon_reload()
    start_service(name)


def uninstall(*, workspace: str | None = None) -> ServiceUninstallResult:
    require_linux()
    name = ls.service_name(workspace)
    if not is_root():
        raise NeedsRootError(
            "Removing the HiroLeague service",
            ls.sudo_command(ls.hiro_executable(), "uninstall", workspace=workspace),
        )
    removed = uninstall_service(name)
    front = door.uninstall_linux() if not workspace else door.FrontDoorRemoved(False)
    # The default service takes the core's account, its group and the installer's sudo lines with it; the data and
    # the program stay (the uninstall's "kept")
    account_kept = account.remove_account("linux") if not workspace else ""
    env_file = env_file_path(name)
    left = env_file.exists()
    home = ls.home()
    return ServiceUninstallResult(
        service=unit_file_name(name), removed=removed, secrets_file=str(env_file) if left else None,
        kept=[ls.data_dir(home), home] + ([account_kept] if account_kept else []),
        delete_secrets=f"sudo rm {env_file}" if left else None, front_door_removed=front.removed,
        https_on_devices=front.https,
    )


def status(*, workspace: str | None = None) -> ServiceStatusResult:
    require_linux()
    name = ls.service_name(workspace)
    state = service_state(name)
    try:
        exe: str | None = ls.hiro_executable()
    except Exception:
        # Only used to print the exact install command; status itself doesn't need it.
        log.debug("hiro executable not found for the status hint — HiroServer · service", exc_info=True)
        exe = None
    unit = unit_file_name(name)
    return ServiceStatusResult(
        service=unit,
        manager="systemd",
        installed=state.installed,
        running=state.active_state == "active",
        state=state.active_state,
        detail=state.sub_state,
        at_boot=state.enabled_state == "enabled",
        boot_detail=state.enabled_state or "unknown",
        main_pid=state.main_pid,
        active_since_iso=state.active_since.isoformat() if state.active_since else None,
        user=state.user,
        restarts=state.restarts,
        definition_path=str(state.unit_path) if state.unit_path else None,
        secrets_file=str(state.env_file) if state.env_file else None,
        install_command=f"sudo {exe or 'hiro'} service install",
        logs=_logs(unit),
        data_dir=installed_environment(name).get(ENV_DATA_DIR) or None,
    )


def _control(action: str, workspace: str | None) -> ServiceControlResult:
    require_linux()
    name = ls.service_name(workspace)
    if not is_root():
        raise NeedsRootError(
            f"{'Starting' if action == 'start' else 'Stopping'} the HiroLeague service",
            ls.sudo_command(ls.hiro_executable(), action, workspace=workspace),
        )
    (start_service if action == "start" else stop_service)(name)
    state = service_state(name)
    return ServiceControlResult(
        service=unit_file_name(name),
        action="started" if action == "start" else "stopped",
        state=state.active_state,
        main_pid=state.main_pid,
    )


def start(*, workspace: str | None = None) -> ServiceControlResult:
    return _control("start", workspace)


def stop(*, workspace: str | None = None) -> ServiceControlResult:
    return _control("stop", workspace)
