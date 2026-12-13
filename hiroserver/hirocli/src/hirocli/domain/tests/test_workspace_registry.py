"""Reading the workspace registry (domain/workspace.py): an unreadable one is said, never read as empty."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain import workspace


@pytest.mark.parametrize("denied_call", ["stat", "read_text"])
def test_a_registry_this_account_may_not_read_says_to_run_as_an_administrator(
    tmp_path: Path, monkeypatch, denied_call: str
) -> None:
    # A normal terminal with HIRO_DATA_DIR on the service's data folder was told "No workspaces configured. Run 'hiro
    # workspaces create' first." (a clean laptop, Nov 26, 2026): the folder admits only administrators. On the PC the
    # file's stat is what is denied; read_text stands for a folder that lets it be seen but not read.
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    registry = workspace.registry_path()
    registry.write_text("{}", encoding="utf-8")
    real = getattr(Path, denied_call)

    def denied(self: Path, *args, **kwargs):
        if self == registry:
            raise PermissionError(13, "Access is denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, denied_call, denied)
    with pytest.raises(workspace.WorkspaceError, match="may not read"):
        workspace.resolve_workspace()


def test_who_reads_the_service_names_the_group_on_linux_and_the_mac() -> None:
    assert "administrator terminal" in workspace.who_reads_the_service("win32")
    for system in ("linux", "darwin"):
        words = workspace.who_reads_the_service(system)
        assert "group, hiro" in words and "next sign-in" in words


def test_no_registry_yet_still_says_to_create_a_workspace(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    with pytest.raises(workspace.WorkspaceError, match="No workspaces configured"):
        workspace.resolve_workspace()


def _a_service_with_its_data_in(monkeypatch, own: Path, service: Path) -> None:
    """The person's `hiro` command on a PC with the HiroLeague service: no HIRO_DATA_DIR in this terminal, the
    person's own folder `own`, the service's data folder `service`."""
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    monkeypatch.setattr(workspace, "user_data_dir", lambda *a, **k: str(own))
    monkeypatch.setattr(workspace, "installed_service_data_dir", lambda: service)
    monkeypatch.setattr(workspace, "_FIND_THE_SERVICE", False)
    monkeypatch.setattr(workspace, "_PINNED_SERVICE", None)
    workspace.find_the_service()  # the command's callback


def test_a_normal_terminal_beside_the_service_finds_the_services_workspace(tmp_path: Path, monkeypatch) -> None:
    # On Windows `hiro` in a normal terminal said "No workspaces configured": it looked in the person's own folder.
    service = tmp_path / "service-data"
    monkeypatch.setenv(ENV_DATA_DIR, str(service))
    entry, _ = workspace.create_workspace("default")

    _a_service_with_its_data_in(monkeypatch, tmp_path / "own", service)
    found, _ = workspace.resolve_workspace()
    assert found.id == entry.id


def test_the_services_folder_found_is_handed_to_every_child(tmp_path: Path, monkeypatch) -> None:
    # A core `hiro start` spawned (server_control: the child gets this process's environment) read the person's own
    # empty registry: no workspace id, so no credentials and every workspace tool refused on its control port.
    service = tmp_path / "service-data"
    monkeypatch.setenv(ENV_DATA_DIR, str(service))
    entry, _ = workspace.create_workspace("default")

    _a_service_with_its_data_in(monkeypatch, tmp_path / "own", service)
    assert workspace.resolve_workspace()[0].id == entry.id
    child = subprocess.run([sys.executable, "-c", f"import os; print(os.environ.get({ENV_DATA_DIR!r}, ''))"],
                           capture_output=True, text=True, env=dict(os.environ), check=True)
    assert child.stdout.strip() == str(service)
    # Pinned, it is still the service's folder: no second workspace is made beside it
    with pytest.raises(workspace.WorkspaceError, match="its workspace, in"):
        workspace.create_workspace("second")


def test_the_persons_own_registry_still_wins_over_the_service(tmp_path: Path, monkeypatch) -> None:
    own = tmp_path / "own"
    monkeypatch.setenv(ENV_DATA_DIR, str(own))
    entry, _ = workspace.create_workspace("mine")

    _a_service_with_its_data_in(monkeypatch, own, tmp_path / "service-data")
    assert workspace.resolve_workspace()[0].id == entry.id


def test_creating_a_workspace_beside_the_service_is_refused_in_words(tmp_path: Path, monkeypatch) -> None:
    _a_service_with_its_data_in(monkeypatch, tmp_path / "own", tmp_path / "service-data")
    with pytest.raises(workspace.WorkspaceError, match="service's workspace|its workspace, in"):
        workspace.create_workspace("second")
    assert not (tmp_path / "service-data" / workspace.REGISTRY_FILENAME).exists()


def test_only_the_hiro_command_looks_for_the_service(tmp_path: Path, monkeypatch) -> None:
    # A test, the server `hiro start` spawns or a script keeps the person's own folder, empty or not.
    _a_service_with_its_data_in(monkeypatch, tmp_path / "own", tmp_path / "service-data")
    monkeypatch.setattr(workspace, "_FIND_THE_SERVICE", False)
    assert workspace.registry_path() == tmp_path / "own" / workspace.REGISTRY_FILENAME


def test_a_person_with_workspaces_of_their_own_still_creates_them_beside_the_service(tmp_path: Path,
                                                                                    monkeypatch) -> None:
    # hiro-work's environments: the person's registry, no HIRO_DATA_DIR, `hiro workspaces create envN`.
    own = tmp_path / "own"
    monkeypatch.setenv(ENV_DATA_DIR, str(own))
    workspace.create_workspace("env0")
    _a_service_with_its_data_in(monkeypatch, own, tmp_path / "service-data")
    entry, _ = workspace.create_workspace("env1", path=tmp_path / "env1")
    assert workspace.resolve_workspace("env1")[0].id == entry.id


def test_the_service_itself_creates_its_workspace(tmp_path: Path, monkeypatch) -> None:
    # The service runs with HIRO_DATA_DIR on its own folder: its first start makes the workspace there.
    monkeypatch.setattr(workspace, "installed_service_data_dir", lambda: tmp_path)
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    entry, _ = workspace.create_workspace("default")
    assert Path(entry.path).is_relative_to(tmp_path)


def test_the_service_names_its_data_folder_on_linux_and_the_mac(monkeypatch, tmp_path: Path) -> None:
    """Phase 13: the unit or plist names HIRO_DATA_DIR, which the person's `hiro` finds the service's workspace by."""
    assert workspace.data_dir_named({"HIRO_DATA_DIR": "/opt/hiroleague/data"}) == Path("/opt/hiroleague/data")
    assert workspace.data_dir_named({"HIRO_DATA_DIR": "  "}) is None
    assert workspace.data_dir_named({}) is None
    # Read from the installed unit, which every account may read
    from hiro_commons import systemd_service as sd

    monkeypatch.setattr(workspace.sys, "platform", "linux")
    monkeypatch.setattr(sd, "SYSTEMD_UNIT_DIR", tmp_path)
    unit = '[Service]' + chr(10) + 'Environment="HIRO_DATA_DIR=/opt/hiroleague/data"' + chr(10)
    (tmp_path / "hiro.service").write_text(unit, encoding="utf-8")
    assert workspace.data_dir_named(workspace._installed_environment()) == Path("/opt/hiroleague/data")


def test_a_service_cores_folders_are_read_by_its_group(monkeypatch) -> None:
    """Phase 13: 0750 under the service (its group, the administrators, reads them), 0700 for a person's own core."""
    assert workspace.folder_mode(group_reads=True) == 0o750
    assert workspace.folder_mode(group_reads=False) == 0o700
    for manager, reads in (("systemd", True), ("launchd", True), ("winsw", False), ("", False)):
        monkeypatch.setenv("HIRO_SERVICE_MANAGER", manager)
        assert workspace.service_group_reads() is reads


def test_a_folder_this_account_may_not_look_in_holds_no_registry_of_its_own(tmp_path: Path, monkeypatch) -> None:
    # `sudo -u hiro hiro ...` on a Mac keeps the person's HOME: their folder isn't the core's account's own registry
    real = Path.stat

    def denied(self: Path, *args, **kwargs):
        if self.parent == tmp_path:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied)
    assert workspace._has_registry(tmp_path) is False
