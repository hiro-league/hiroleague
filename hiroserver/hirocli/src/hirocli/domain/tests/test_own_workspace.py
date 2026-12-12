"""A running core serves one workspace (Ground B, phase 12): every call in it that names none gets that one, a call
for another is refused, and only an action on the machine's list (``machine=True``) reaches another. A fix: a tool run
in env2's core fell back to the machine's default and wrote a chat into env0's data."""

from __future__ import annotations

from pathlib import Path

import pytest

from hirocli.constants import ENV_DATA_DIR, ENV_WORKSPACE
from hirocli.domain import workspace


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "hiro"))
    monkeypatch.delenv(ENV_WORKSPACE, raising=False)
    yield
    workspace.serve_only(None)


def test_outside_a_core_a_call_with_no_workspace_takes_the_default() -> None:
    home, _ = workspace.create_workspace("home")
    workspace.create_workspace("lab")
    assert workspace.resolve_workspace(None)[0].id == home.id
    assert workspace.resolve_workspace("lab")[0].name == "lab"


def test_in_a_core_every_call_acts_on_its_own_workspace() -> None:
    workspace.create_workspace("home")  # the machine's default
    lab, _ = workspace.create_workspace("lab")
    workspace.serve_only(Path(lab.path))
    assert workspace.resolve_workspace(None)[0].id == lab.id
    assert workspace.resolve_workspace("lab")[0].id == lab.id
    assert workspace.resolve_workspace(lab.id)[0].id == lab.id
    with pytest.raises(workspace.WorkspaceError, match="serves the workspace 'lab' only"):
        workspace.resolve_workspace("home")


def test_the_terminals_workspace_setting_reaches_no_core(monkeypatch: pytest.MonkeyPatch) -> None:
    workspace.create_workspace("home")
    lab, _ = workspace.create_workspace("lab")
    monkeypatch.setenv(ENV_WORKSPACE, "home")
    workspace.serve_only(Path(lab.path))
    assert workspace.resolve_workspace(None)[0].id == lab.id


def test_an_action_on_the_machines_list_reaches_another_workspace() -> None:
    home, _ = workspace.create_workspace("home")
    lab, _ = workspace.create_workspace("lab")
    workspace.serve_only(Path(lab.path))
    assert workspace.resolve_workspace("home", machine=True)[0].id == home.id


def test_a_core_whose_folder_isnt_in_the_registry_still_serves_it(tmp_path: Path) -> None:
    folder = tmp_path / "loose"
    folder.mkdir()
    workspace.mark_workspace(folder, "ws-loose")
    workspace.serve_only(folder)
    entry, _ = workspace.resolve_workspace(None)
    assert (entry.id, Path(entry.path)) == ("ws-loose", folder)


def test_another_folders_registry_is_read_with_one_rule_for_its_default(tmp_path: Path) -> None:
    home, _ = workspace.create_workspace("home")
    registry = workspace.registry_in(tmp_path / "hiro")
    assert registry is not None
    assert workspace.entry_in(registry).id == home.id
    assert workspace.entry_in(registry, "home").id == home.id
    assert workspace.registry_in(tmp_path / "nothing") is None
