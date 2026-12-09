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
