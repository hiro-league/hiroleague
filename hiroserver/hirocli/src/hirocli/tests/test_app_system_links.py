"""The elevated install step never follows a link the core's account planted (Ground B): it ran as root, so a link at
an app's folder handed /etc to the core's account, and one at its data folder handed over what it pointed at. These
make real folders and links, as this account, so they run on Linux and the Mac only (the check on Simone, the lab)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from hirocli import app_system
from hirocli.domain.system_job import JobRefused

pytestmark = pytest.mark.skipif(not hasattr(os, "fwalk"), reason="links and handles: Linux and the Mac")
ME, MY_GROUP = (os.getuid(), os.getgid()) if hasattr(os, "getuid") else (0, 0)


def test_the_core_folders_are_made_through_handles(tmp_path: Path) -> None:
    os.close(app_system.core_folders(tmp_path, ("apps", "acme.weather", "releases"), ME, MY_GROUP))
    made = tmp_path / "apps" / "acme.weather" / "releases"
    assert made.is_dir() and (made.stat().st_mode & 0o777) == 0o755


def test_a_link_at_an_apps_folder_is_refused(tmp_path: Path) -> None:
    system = tmp_path / "etc"
    system.mkdir()
    system.chmod(0o700)
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "acme.weather").symlink_to(system)
    with pytest.raises(JobRefused, match="link"):
        app_system.core_folders(tmp_path, ("apps", "acme.weather", "releases"), ME, MY_GROUP)
    assert (system.stat().st_mode & 0o777) == 0o700  # never chmodded through the link
    assert not (system / "releases").exists()


def test_a_link_at_an_apps_data_folder_is_refused(tmp_path: Path) -> None:
    root_fd = app_system.core_folders(tmp_path, ("apps", "acme.weather"), ME, MY_GROUP)
    elsewhere = tmp_path / "family"
    elsewhere.mkdir()
    (tmp_path / "apps" / "acme.weather" / "data").symlink_to(elsewhere)
    try:
        with pytest.raises(JobRefused, match="link"):
            app_system.data_folder(root_fd, tmp_path / "apps" / "acme.weather" / "data")
    finally:
        os.close(root_fd)


@pytest.mark.skipif(sys.platform != "linux", reason="POSIX ACLs as extended attributes: Linux")
def test_sharing_the_data_never_goes_through_a_link_inside_it(tmp_path: Path) -> None:
    root_fd = app_system.core_folders(tmp_path, ("apps", "acme.weather"), ME, MY_GROUP)
    data_fd = app_system.data_folder(root_fd, tmp_path / "apps" / "acme.weather" / "data")
    os.close(root_fd)
    data = tmp_path / "apps" / "acme.weather" / "data"
    (data / "notes.txt").write_text("x", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("x", encoding="utf-8")
    (data / "door").symlink_to(outside)
    try:
        try:
            shared = app_system.share_data(data_fd, ME, ME, MY_GROUP)
        except OSError as exc:  # a file system without ACLs (tmpfs on some systems)
            pytest.skip(f"no ACLs here: {exc}")
    finally:
        os.close(data_fd)
    assert shared == 2  # the folder and notes.txt; the link changed owner only, and nothing behind it
    assert not os.listxattr(outside / "secret")
