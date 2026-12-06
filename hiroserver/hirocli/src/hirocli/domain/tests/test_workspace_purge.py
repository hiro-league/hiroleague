"""A workspace's purge deletes only the folder that is its own (Ground B): a new workspace takes a new or empty folder
and marks it with its id; removing it with purge deletes the folder only when the mark names it."""

from __future__ import annotations

from pathlib import Path

import pytest

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain import workspace


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "hiro"))


def test_a_folder_with_other_files_is_refused(tmp_path: Path) -> None:
    family = tmp_path / "photos"
    family.mkdir()
    (family / "holiday.jpg").write_bytes(b"jpg")
    with pytest.raises(workspace.WorkspaceError, match="new or empty folder"):
        workspace.create_workspace("trap", path=family)
    assert (family / "holiday.jpg").exists()


def test_a_folder_another_workspace_uses_is_refused(tmp_path: Path) -> None:
    home, _ = workspace.create_workspace("home")
    with pytest.raises(workspace.WorkspaceError, match="already uses"):
        workspace.create_workspace("trap", path=Path(home.path))


def test_purge_deletes_the_workspaces_own_folder(tmp_path: Path) -> None:
    entry, _ = workspace.create_workspace("work", path=tmp_path / "work")
    assert workspace.workspace_mark(tmp_path / "work") == entry.id
    (tmp_path / "work" / "config.json").write_text("{}", encoding="utf-8")
    assert workspace.remove_workspace(entry.id, purge=True) is None
    assert not (tmp_path / "work").exists()


def test_purge_keeps_a_folder_not_marked_as_this_workspaces(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # A workspace taken over a copy whose mark is another's (or none): the purge keeps it, says so, and logs it
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "config.json").write_text("{}", encoding="utf-8")
    entry, _ = workspace.create_workspace("copy", path=copy)
    workspace.mark_workspace(copy, "someone-else")
    with caplog.at_level("WARNING"):
        kept = workspace.remove_workspace(entry.id, purge=True)
    assert kept is not None and "kept" in kept
    assert (copy / "config.json").exists()
    assert entry.id not in workspace.load_registry().workspaces
    assert any("Workspace folder kept" in r.getMessage() for r in caplog.records)


def test_an_existing_workspace_folder_is_taken_as_it_is(tmp_path: Path) -> None:
    # hiro-work registers each environment's copied workspace by its folder
    copy = tmp_path / "env2"
    copy.mkdir()
    (copy / "config.json").write_text("{}", encoding="utf-8")
    entry, _ = workspace.create_workspace("env2", path=copy)
    assert workspace.workspace_mark(copy) == entry.id


def test_a_workspace_made_before_marks_gets_one_at_start(tmp_path: Path) -> None:
    entry, _ = workspace.create_workspace("old", path=tmp_path / "old")
    (tmp_path / "old" / workspace.WORKSPACE_MARK_FILENAME).unlink()
    workspace.ensure_workspace_mark(tmp_path / "old", entry.id)
    assert workspace.workspace_mark(tmp_path / "old") == entry.id
    workspace.ensure_workspace_mark(tmp_path / "old", "another")  # a mark is never replaced at start
    assert workspace.workspace_mark(tmp_path / "old") == entry.id
