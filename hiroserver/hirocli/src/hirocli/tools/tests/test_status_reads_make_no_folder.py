"""A read of a workspace makes no folder (Dec 8, 2026): `hiro status`, the admin's dashboard and its Workspaces page
read every workspace the registry names, and hirocli's load_config and load_state made a missing one's folder. One
read made env2's core folder again while hiro-work's copy had it set aside, and env2's start stopped (WinError 183)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain.config import Config, load_config, load_state, save_config
from hirocli.domain.workspace import create_workspace
from hirocli.tools.server import StatusTool


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    return tmp_path


def test_status_of_every_workspace_leaves_a_missing_folder_missing(data_dir: Path) -> None:
    create_workspace("home")
    entry, _ = create_workspace("env2", path=data_dir / "env2" / "core" / "default")
    shutil.rmtree(entry.path)  # set aside, as hiro-work's copy does

    rows = {ws.name: ws for ws in StatusTool().execute().workspaces}

    assert not Path(entry.path).exists()
    assert not rows["env2"].server_running and rows["env2"].http_port == Config().http_port  # its defaults


def test_a_read_makes_no_folder_and_a_save_still_makes_it(tmp_path: Path) -> None:
    ws = tmp_path / "gone"
    assert load_config(ws).http_port == Config().http_port and load_state(ws).parts == {}
    assert not ws.exists()
    save_config(ws, Config(http_port=7201))
    assert load_config(ws).http_port == 7201
