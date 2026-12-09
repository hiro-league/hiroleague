"""The core's own account on Linux and the Mac (Ground B, phase 13): the sudo lines, the owners and modes of the Hiro
home, the old folder's new name. Pure rules, checked on any system; the owners set on a real folder where it is POSIX."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from hiro_commons.systemd_service import ServiceError, ServiceUser
from hirocli import core_account as account


def test_linux_sudo_lines_name_each_admin_never_the_cores_account() -> None:
    text = account.sudoers_text("linux", ["michelhabib", "hiro", "root"], "/opt/hiroleague", "hiro.service")
    assert "User_Alias HIRO_ADMINS = michelhabib\n" in text
    root_line = next(line for line in text.splitlines() if "=(root)" in line)
    for cmd in ("/usr/bin/systemctl start hiro.service", "/usr/bin/systemctl stop hiro.service",
                "/usr/local/sbin/hiro-db-snapshot save hiro.service", "/usr/local/sbin/hiro-db-snapshot trial hiro.service",
                "/usr/local/sbin/hiro-db-snapshot restore hiro.service", "/usr/local/sbin/hiro-release * hiro.service *"):
        assert cmd in root_line
    assert "HIRO_ADMINS ALL=(hiro) NOPASSWD: /opt/hiroleague/current/bin/hiro\n" in text
    # The core's account is never given a line: it is no administrator
    assert not any(line.startswith("hiro ") for line in text.splitlines())


def test_mac_sudo_lines_start_and_stop_the_daemon_and_escape_the_homes_space() -> None:
    text = account.sudoers_text("darwin", ["michel"], "/Library/Application Support/HiroLeague", "com.hiroleague.hiro")
    assert "/bin/launchctl kickstart system/com.hiroleague.hiro, /bin/launchctl kill SIGTERM system/com.hiroleague.hiro" in text
    assert "hiro-db-snapshot" not in text and "hiro-release" not in text  # the server deploy is Linux's
    assert "NOPASSWD: /Library/Application\\ Support/HiroLeague/current/bin/hiro\n" in text


def test_no_admin_means_no_sudo_file() -> None:
    assert account.sudoers_text("linux", [], "/opt/hiroleague", "hiro.service") == ""
    assert account.sudoers_text("linux", ["hiro"], "/opt/hiroleague", "hiro.service") == ""


def test_a_name_sudo_would_misread_is_refused() -> None:
    with pytest.raises(ServiceError):
        account.sudoers_text("linux", ["bad name"], "/opt/hiroleague", "hiro.service")


def test_the_homes_owners_follow_the_design() -> None:
    """§8: the home, releases, python and bin root's (the administrator step runs them); data and channels the core's;
    data closed to all but the core's group."""
    owners = {o.path: o for o in account.program_owners()}
    assert owners[""].owner == "root" and not owners[""].whole
    for part in ("releases", "python", "bin"):
        assert (owners[part].owner, owners[part].mode, owners[part].whole) == ("root", 0o755, True)
    assert (owners["data"].owner, owners["data"].mode) == ("core", 0o750)
    assert owners["channels"].owner == "core"


def test_the_old_folder_keeps_its_place_under_a_new_name() -> None:
    assert account.moved_name(Path("/home/m/.local/share/hiro")) == Path("/home/m/.local/share/hiro-before-own-account")


@pytest.mark.skipif(os.name != "posix" or os.geteuid() != 0, reason="sets owners: POSIX, as root")
def test_set_owners_gives_the_program_to_root_and_the_data_to_the_core(tmp_path) -> None:
    home = tmp_path / "home"
    (home / "releases" / "r1" / "bin").mkdir(parents=True)
    (home / "releases" / "r1" / "bin" / "hiro").write_text("x")
    os.chmod(home / "releases" / "r1" / "bin" / "hiro", 0o775)
    core = ServiceUser(name="nobody", uid=65534, gid=65534, group="nogroup", home=home / "data")
    account.set_owners(home, core)
    hiro = (home / "releases" / "r1" / "bin" / "hiro").stat()
    assert (hiro.st_uid, stat.S_IMODE(hiro.st_mode)) == (0, 0o755)
    data = (home / "data").stat()
    assert (data.st_uid, stat.S_IMODE(data.st_mode)) == (65534, 0o750)
