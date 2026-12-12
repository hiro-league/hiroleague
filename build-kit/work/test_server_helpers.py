"""The core's server deploy's root helpers (deploy/hiro-release, deploy/hiro-db-snapshot), as far as they can be tried
without root or systemd (Ground B, phase 13): the release names they take, the data folder the unit names, the links."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def _load(name: str):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(DEPLOY / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the helpers import pwd: Linux's")


@pytest.fixture
def release():
    return _load("hiro-release")


@pytest.fixture
def snapshot():
    return _load("hiro-db-snapshot")


def test_a_release_is_named_as_the_deploy_names_it(release, tmp_path) -> None:
    assert release.release_path(tmp_path, "20261209T101500Z-0.3.23+b4-e8104fd2bd").name.endswith("e8104fd2bd")
    for bad in ("../etc", "20261209T101500Z", "x/y", "20261209T101500Z-../../x"):
        with pytest.raises(release.ReleaseError):
            release.release_path(tmp_path, bad)


def test_a_wrong_form_is_refused_with_its_usage(release, capsys) -> None:
    assert release.main(["hiro-release", "install", "hiro.service"]) == 2
    assert release.main(["hiro-release", "switch", "bad unit"]) == 2
    assert "usage" in capsys.readouterr().out


def test_the_helper_takes_its_home_from_the_unit(release, monkeypatch) -> None:
    monkeypatch.setattr(release, "systemctl_show", lambda unit, prop: "{ path=/opt/hiroleague/current/bin/hiro ; argv[]=... }")
    assert release.hiro_home("hiro.service") == Path("/opt/hiroleague")
    monkeypatch.setattr(release, "systemctl_show", lambda unit, prop: "{ path=/home/m/.local/bin/hiro ; }")
    with pytest.raises(release.ReleaseError, match="install the service first"):
        release.hiro_home("hiro.service")


def test_switch_points_current_at_once_and_drop_keeps_the_current(release, tmp_path) -> None:
    home = tmp_path
    for name in ("20261201T000000Z-0.3.22-a", "20261209T000000Z-0.3.23-b"):
        (home / "releases" / name).mkdir(parents=True)
    release.link(home, "current", home / "releases" / "20261209T000000Z-0.3.23-b")
    assert os.readlink(home / "current").endswith("0.3.23-b")
    assert release.current_name(home) == "20261209T000000Z-0.3.23-b"
    with pytest.raises(release.ReleaseError):
        release.link(home, "next", home / "releases" / "no-such")


def test_the_copy_reads_the_data_folder_the_unit_names(snapshot, monkeypatch) -> None:
    user = type("pw", (), {"pw_dir": "/home/michelhabib"})()
    monkeypatch.setattr(snapshot, "systemctl_show",
                        lambda unit, prop: "PATH=/usr/bin HIRO_DATA_DIR=/opt/hiroleague/data HIRO_HOME=/opt/hiroleague")
    assert snapshot.data_folder("hiro.service", user) == Path("/opt/hiroleague/data")
    # A unit that names none: a core still under a person's account
    monkeypatch.setattr(snapshot, "systemctl_show", lambda unit, prop: "PATH=/usr/bin")
    assert snapshot.data_folder("hiro.service", user) == Path("/home/michelhabib/.local/share/hiro")
