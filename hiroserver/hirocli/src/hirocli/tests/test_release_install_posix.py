"""The release install on Linux and the Mac (Ground B, phase 13): the uv it finds through sudo, the Python the core's
account can read, the releases ``current`` and ``next`` keep, the program's name. Windows' own are in
tools/tests/test_service_windows.py."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hirocli import release_install as rel


def test_a_posix_layout_names_its_program_and_links() -> None:
    lay = rel.Layout(home=Path("/opt/hiroleague"), data_dir=Path("/opt/hiroleague/data"), system="linux")
    assert lay.program("hiro") == "hiro" and not lay.windows
    assert lay.current == Path("/opt/hiroleague/current") and lay.next == Path("/opt/hiroleague/next")
    assert rel.Layout(home=Path("C:/H"), data_dir=Path("C:/H/data"), system="win32").program("hiro") == "hiro.exe"


def test_a_python_outside_every_persons_folder_is_one_the_core_can_read() -> None:
    lay = rel.Layout(home=Path("/opt/hiroleague"), data_dir=Path("/opt/hiroleague/data"), system="linux")
    assert rel._python_readable(Path("/opt/hiroleague/python/cpython-3.12"), lay)
    assert rel._python_readable(Path("/usr/bin"), lay)  # Simone's releases run on the system's
    assert not rel._python_readable(Path("/home/michel/.local/share/uv/python/cpython-3.12/bin"), lay)
    assert not rel._python_readable(Path("/Users/michel/.local/share/uv/python"), lay)
    win = rel.Layout(home=Path("C:/ProgramData/HiroLeague"), data_dir=Path("C:/ProgramData/HiroLeague/data"),
                     system="win32")
    assert not rel._python_readable(Path("C:/Python312"), win)


def test_sudo_finds_the_persons_own_uv(tmp_path, monkeypatch) -> None:
    """`sudo hiro service install`: sudo's PATH leaves out ~/.local/bin, where uv's installer puts uv."""
    monkeypatch.setattr(rel.shutil, "which", lambda name: None)
    assert rel.find_uv(tmp_path / "home", "linux") is None
    home_uv = tmp_path / "home" / "bin" / "uv"
    home_uv.parent.mkdir(parents=True)
    home_uv.write_bytes(b"uv")
    assert rel.find_uv(tmp_path / "home", "linux") == str(home_uv)


@pytest.mark.skipif(os.name != "posix", reason="symbolic links: POSIX")
def test_current_and_next_keep_their_releases(tmp_path) -> None:
    lay = rel.Layout(home=tmp_path, data_dir=tmp_path / "data", system="linux")
    for name in ("20261101T000000Z", "20261102T000000Z", "20261103T000000Z", "20261104T000000Z", "20261105T000000Z"):
        (lay.releases_dir / name).mkdir(parents=True)
    rel.switch_current(lay, lay.releases_dir / "20261101T000000Z")
    os.symlink(lay.releases_dir / "20261102T000000Z", lay.next)
    assert rel.releases_in_use(lay) == {"20261101T000000Z", "20261102T000000Z"}
    gone = rel.prune_releases(lay, current=lay.releases_dir / "20261101T000000Z")
    assert gone == []  # the newest three, and the two in use, are all there is
    rel.switch_current(lay, lay.releases_dir / "20261105T000000Z")
    assert os.readlink(lay.current).endswith("20261105T000000Z")


def test_the_core_s_packages_are_copied_into_the_release(tmp_path, monkeypatch) -> None:
    """Fixed (Ground B, phase 13): the release named the installing person's packages folder, which the core's account
    can't read, so the core's install of WhatsApp from it failed. They are copied into the release, root's, and the
    core is installed from the copy."""
    import subprocess

    given = tmp_path / "person" / "packages"
    given.mkdir(parents=True)
    (given / "VERSION").write_text("0.3.23\n")
    (given / "hiro-constraints.txt").write_text("")
    wheel = given / "hiroleague-0.3.23-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    lay = rel.Layout(home=tmp_path / "home", data_dir=tmp_path / "home" / "data", system="linux")
    seen: list[list[str]] = []

    def fake_run(cmd, **kw):
        seen.append([str(c) for c in cmd])
        if "tool" in cmd:
            exe = lay.releases_dir / "r1" / "bin" / "hiro"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(rel, "find_uv", lambda home, system: "/usr/bin/uv")
    monkeypatch.setattr(rel.subprocess, "run", fake_run)
    monkeypatch.setattr(rel, "python_home_of", lambda release: lay.python_dir)

    rel.install_release(lay, str(wheel), release_id="r1")

    copied = lay.releases_dir / "r1" / "packages"
    assert (copied / wheel.name).is_file() and (copied / "VERSION").is_file()
    install = seen[0]
    assert install[-1] == str(copied / wheel.name)
    assert install[install.index("--find-links") + 1] == str(copied)
