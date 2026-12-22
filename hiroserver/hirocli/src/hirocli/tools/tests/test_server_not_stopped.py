"""A server whose process couldn't be checked, or ended, may still run: no second one starts over it, a stop says so in
words, and a teardown keeps its folder (a fix: each took it for a stopped one)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hiro_commons import process

from hirocli.constants import ENV_DATA_DIR, PID_FILENAME
from hirocli.domain.workspace import WorkspaceError, create_workspace, load_registry
from hirocli.tools import server_control as ctrl
from hirocli.tools import teardown
from hirocli.tools.server import StatusTool


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace whose server is this process, which can't be checked, answers no stop and is never ended here."""
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    entry, _ = create_workspace("work")
    path = Path(entry.path)
    process.write_pid(path, PID_FILENAME)
    monkeypatch.setattr(process, "_pid_exists", lambda pid: None)
    monkeypatch.setattr(ctrl, "graceful_http_stop", lambda *a, **k: False)

    def never(*args: object, **kwargs: object) -> bool:
        raise AssertionError("a process that couldn't be confirmed was about to be ended, or a second one started")

    monkeypatch.setattr(process, "kill_process", never)
    monkeypatch.setattr(ctrl, "spawn_detached", never)
    monkeypatch.setattr(teardown, "_service_running", lambda *a: None)
    return path


def test_the_status_shows_it_running_and_keeps_its_record(workspace: Path) -> None:
    status = StatusTool().execute().workspaces[0]
    assert status.server_running and status.pid == os.getpid()
    assert (workspace / PID_FILENAME).exists()


def test_no_second_server_starts_over_it(workspace: Path) -> None:
    assert ctrl.start_server(workspace, ctrl.load_config(workspace), workspace_name="work") == os.getpid()
    assert (workspace / PID_FILENAME).exists()


def test_a_stop_says_in_words_that_it_couldnt(workspace: Path) -> None:
    with pytest.raises(WorkspaceError, match="couldn't be stopped, and may still be running"):
        ctrl.stop_server(workspace)
    assert (workspace / PID_FILENAME).exists()


def test_a_server_that_couldnt_be_ended_isnt_told_as_not_running(workspace: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process, "_pid_exists", lambda pid: True)
    monkeypatch.setattr(process, "kill_process", lambda pid, **_: False)
    with pytest.raises(WorkspaceError, match="couldn't be stopped"):
        ctrl.stop_server(workspace)


def test_a_teardown_with_purge_keeps_its_folder(workspace: Path) -> None:
    entry = next(iter(load_registry().workspaces.values()))
    step = teardown.plan_workspace(entry, load_registry(), purge=True, leaves_list=True)
    teardown.carry_out_workspace(step)
    assert "its server wasn't stopped" in (step.problem or "")
    assert workspace.exists() and entry.id in load_registry().workspaces


def test_a_stop_of_a_server_that_crashed_clears_its_record(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process, "_pid_exists", lambda pid: False)
    assert ctrl.stop_server(workspace) == (False, None)
    assert not (workspace / PID_FILENAME).exists()
