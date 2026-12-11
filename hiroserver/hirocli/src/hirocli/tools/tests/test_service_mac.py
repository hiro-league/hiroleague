"""`hiro service` on a Mac (a LaunchDaemon), as far as it can be tested without a Mac: the plist the install writes,
what it asks root for, and the order of the install."""

from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from hiro_commons import launchd_service as ld
from hiro_commons.env_file import parse_env_text
from hiro_commons.systemd_service import NeedsRootError, ServiceUser
from hirocli import front_door_setup as door
from hirocli import linux_service as ls
from hirocli import mac_service as ms
from hirocli.constants import ENV_DATA_DIR, ENV_SECRETS_FILE, ENV_SERVICE_MANAGER
from hirocli.tools import service as service_tools
from hirocli.tools import service_mac

EXE = "/Users/michel/.local/bin/hiro"
PROGRAM = "/Library/Application Support/HiroLeague/current/bin/hiro"
DATA = "/Library/Application Support/HiroLeague/data"
CORE = ServiceUser(name="hiro", uid=401, gid=401, group="hiro", home=Path(DATA))


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(service_tools, "current_system", lambda: "darwin")
    monkeypatch.setattr(service_mac, "require_mac", lambda: None)
    monkeypatch.setattr(service_mac, "_is_root", lambda: False)
    monkeypatch.setattr(ls, "hiro_executable", lambda: EXE)


@pytest.fixture
def mac_as_root(monkeypatch, mac, tmp_path):
    calls: list[tuple] = []
    monkeypatch.setattr(service_mac, "_is_root", lambda: True)
    monkeypatch.setattr(service_mac, "_plist_user", lambda label: "")
    monkeypatch.setattr(service_mac, "plist_path", lambda label: tmp_path / f"{label}.plist")
    monkeypatch.setattr(service_mac, "installed_environment", lambda label: {})
    release = tmp_path / "releases" / "r1"
    monkeypatch.setattr(service_mac.rel, "install_release",
                        lambda lay, source, release_id=None: calls.append(("release", lay.data_dir.as_posix()))
                        or release / "bin" / "hiro")
    monkeypatch.setattr(service_mac.rel, "installed_package_spec", lambda: "hiroleague==0.3.23")
    monkeypatch.setattr(service_mac.rel, "copy_uv_into", lambda home, system: None)
    monkeypatch.setattr(service_mac.rel, "switch_current", lambda lay, r: calls.append(("current", r.name)))
    monkeypatch.setattr(service_mac.rel, "prune_releases", lambda lay, current: [])
    monkeypatch.setattr(service_mac.account, "ensure_account", lambda home, system: calls.append(("account",)) or CORE)
    monkeypatch.setattr(service_mac.account, "installing_person", lambda: "michel")
    monkeypatch.setattr(service_mac.account, "add_admin", lambda person, system: calls.append(("admin", person)))
    monkeypatch.setattr(service_mac.account, "admins", lambda: ["michel"])
    monkeypatch.setattr(service_mac.account, "set_owners", lambda home, core: calls.append(("owners", core.name)))
    monkeypatch.setattr(service_mac.account, "write_sudoers", lambda text: calls.append(("sudoers", text)))
    monkeypatch.setattr(service_mac.account, "lines_by_hand", lambda label: [])
    monkeypatch.setattr(ms, "check_user_can_run", lambda user, exe: calls.append(("check", user.name, exe)))
    monkeypatch.setattr(ms, "prepare_logs", lambda user, workspace: calls.append(("logs", user.name)))

    def fake_env(path, content, user, *, group=None, mode=0o600):
        calls.append(("secrets", path, user.name, group, mode))
        return True

    monkeypatch.setattr(service_mac, "write_env_file", fake_env)

    def fake_install(spec):
        calls.append(("install", spec))
        return ld.plist_path(spec.label)

    monkeypatch.setattr(service_mac, "install_service", fake_install)

    def fake_door(user, home):
        calls.append(("front_door", user.name))
        return door.FrontDoorSetup(admin=door.socket_admin(home), program="caddy", service=door.MAC_LABEL,
                                   account=user.name)

    monkeypatch.setattr(door, "install_mac", fake_door)
    return calls


def test_names_and_paths_follow_the_workspace() -> None:
    assert ms.label(None) == "com.hiroleague.hiro"
    assert ms.label("home") == "com.hiroleague.hiro-home"
    assert ms.secrets_file(None).as_posix() == "/Library/Application Support/HiroLeague/hiro.env"
    assert ms.log_file("home").as_posix() == "/Library/Application Support/HiroLeague/logs/hiro-home.log"


def test_spec_runs_the_homes_release_as_the_cores_account_with_its_data_folder() -> None:
    """Phase 13: the program root's in the Hiro home, the account the core's own, the data folder named."""
    spec = ms.build_spec(user=CORE, workspace=None)
    doc = plistlib.loads(ld.render_plist(spec))

    assert doc["ProgramArguments"] == [PROGRAM, "start", "--foreground"]
    assert doc["UserName"] == "hiro"
    assert doc["WorkingDirectory"] == DATA
    assert doc["KeepAlive"] == {"SuccessfulExit": False}
    env = doc["EnvironmentVariables"]
    assert env[ENV_SERVICE_MANAGER] == "launchd"
    assert env[ENV_SECRETS_FILE] == "/Library/Application Support/HiroLeague/hiro.env"
    assert env["PYTHON_KEYRING_BACKEND"] == "keyring.backends.null.Keyring"
    # Then the Hiro home's channels: their path has a space, so they are set up by name and found here
    assert env["PATH"].startswith("/Library/Application Support/HiroLeague/current/bin:"
                                  "/Library/Application Support/HiroLeague/channels/bin:")
    assert env["HIRO_HOME"] == "/Library/Application Support/HiroLeague"
    assert env[ENV_DATA_DIR] == DATA
    assert env["HOME"] == DATA


def test_secrets_template_says_how_to_reload() -> None:
    text = ms.env_file_content("hiro", None)
    assert "# OPENAI_API_KEY=" in text
    assert "sudo launchctl kickstart -k system/com.hiroleague.hiro" in text
    assert parse_env_text(text) == ({}, [])


def test_install_without_root_says_exactly_what_to_run_and_why(mac) -> None:
    with pytest.raises(NeedsRootError) as info:
        service_tools.ServiceInstallTool().execute(workspace="home")
    assert info.value.command == f"sudo {EXE} service install --workspace home"
    assert "/Library/LaunchDaemons" in info.value.why
    assert "systemd" not in str(info.value)


def test_install_as_root_sets_up_the_cores_account_then_loads_it(mac_as_root) -> None:
    result = service_tools.ServiceInstallTool().execute()

    assert [c[0] for c in mac_as_root] == ["release", "account", "admin", "current", "owners", "logs", "check",
                                           "secrets", "front_door", "sudoers", "install"]
    assert mac_as_root[0] == ("release", DATA)
    # The secrets file is root's, read by the core's account through its group
    assert mac_as_root[7][2:] == ("root", 401, 0o640)
    assert "HIRO_ADMINS ALL=(hiro) NOPASSWD: /Library/Application\\ Support/HiroLeague/current/bin/hiro" in mac_as_root[9][1]
    spec = mac_as_root[-1][1]
    assert spec.environment["HIRO_FRONT_DOOR"] == "unix//Library/Application Support/HiroLeague/caddy/run/admin.sock"
    assert spec.label == "com.hiroleague.hiro"
    assert spec.user == "hiro"
    assert result.user == "hiro" and result.data_dir == DATA and result.admins == ["michel"]
    assert result.manager == "launchd"
    assert result.definition_path == "/Library/LaunchDaemons/com.hiroleague.hiro.plist"
    assert result.restart_command == "sudo launchctl kickstart -k system/com.hiroleague.hiro"


def test_the_cores_name_reaches_the_service_for_its_new_workspace(mac_as_root) -> None:
    service_tools.ServiceInstallTool().execute(core_name="testpc")
    assert mac_as_root[-1][1].environment["HIRO_CORE_NAME"] == "testpc"


def test_stop_without_root_says_what_to_run(mac) -> None:
    with pytest.raises(NeedsRootError) as info:
        service_tools.ServiceStopTool().execute()
    assert info.value.command == f"sudo {EXE} service stop"


def test_status_counts_restarts_from_launchd_runs(mac, monkeypatch) -> None:
    monkeypatch.setattr(
        service_mac, "service_state",
        lambda label: ld.ServiceState(label=label, installed=True, state="running", pid=812, runs=3, last_exit_code=75),
    )
    monkeypatch.setattr(service_mac, "_plist_user", lambda label: "michel")
    result = service_tools.ServiceStatusTool().execute()
    assert (result.running, result.main_pid, result.restarts, result.user) == (True, 812, 2, "michel")
    assert result.at_boot is True


def test_the_run_check_runs_from_the_root_folder(monkeypatch) -> None:
    """Fixed (Ground B, phase 13): `hiro --help` as the core's account ran in the installing person's folder, which
    that account can't read, and the Mac's getcwd() refused it."""
    import subprocess

    seen: dict = {}

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ms.subprocess, "run", fake_run)
    ms.check_user_can_run(ServiceUser(name="hiro", uid=401, gid=401, group="hiro", home=Path("/x")), "/opt/h/current/bin/hiro")
    assert seen["cwd"] == "/"
    assert seen["cmd"][:4] == ["/usr/bin/sudo", "-u", "hiro", "--"]
