"""The running core is the one writer of its workspace: a `hiro` command that changes something runs its tool in the
running core, through the control port (the Ground plan, phase 11).

Before: most commands ran their tool in their own process. The stores publish their change on the bus, but the bus
lives in the core's process and drops an event published anywhere else, so while the core ran a revoked phone stayed
connected, a removed person stayed in the channels, and a provider key added from the command line waited for a
restart.
"""

from __future__ import annotations

import asyncio
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from hiro_commons import process
from hiro_commons.process import write_pid

from hirocli.constants import ENV_DATA_DIR, PID_FILENAME
from hirocli.domain import workspace_server_client as client
from hirocli.domain.config import Config, save_config
from hirocli.domain.control_token import new_token
from hirocli.domain.people import PeopleError
from hirocli.domain.workspace import WorkspaceError, create_workspace
from hirocli.runtime import http_server
from hirocli.tools import all_tools
from hirocli.tools.base import Tool, ToolParam
from hirocli.tools.people import PeopleListTool, PersonAddTool, PersonRemoveTool
from hirocli.tools.registry import ToolRegistry, port_policy

COMMANDS = Path(__file__).resolve().parents[2] / "commands"

# Tools a command runs in its own process that only read, and open none of the core's databases: they may stay there.
LOCAL_READS = {
    "AiProfilesListTool", "AiUsesListTool", "AvailableModelsListTool", "InstallStepsTool", "LlmCatalogGetModelTool",
    "LlmCatalogListModelsTool", "LlmCatalogListProvidersTool", "LocalServerCheckTool", "LogProblemsTool",
    "LogSearchTool", "LogStoriesTool", "LogStoryTool", "LogTailTool", "PlanStatusTool", "PlanTestTool",
    "ProviderListConfiguredTool", "ServiceStatusTool", "StatusTool", "VoiceClipCacheTool", "VoiceProfilesListTool",
    "VoiceVoicesTool", "WorkspaceListTool", "WorkspaceShowTool",
}

# Reads that open the core's databases, which writes (their tables, the first roles): they go where the writer is, so
# another account's terminal reads through the running core (Ground B: `hiro people list` crashed on a read-only DB).
READS_THROUGH_CORE = {
    "AccessListTool", "ChannelConfigShowTool", "ChannelListTool", "CharacterGetTool", "CharacterListTool",
    "DeviceListTool", "ExtensionInstallsTool", "ExtensionListTool", "PeopleListTool", "SitesListTool",
}

# The knowledge commands: Qdrant's local store admits one process, the running core's (Ground B: a command beside it
# failed on the store's lock, and its ingest recovered the core's own jobs as abandoned).
KNOWLEDGE_THROUGH_CORE = {
    "KnowledgeIngestTool", "KnowledgeJobStatusTool", "KnowledgeListDocumentsTool", "KnowledgeScanFolderTool",
    "KnowledgeSearchTool",
}

# Tools a command still runs in its own process though they change something, each with its reason.
_FILE_HERE = ("it reads a file the person names, which a service core's own account may not read (a Windows service "
              "can't read their Downloads)")
LOCAL_WRITES = {
    "StartTool": "it starts the core",
    "StopTool": "it stops the core",
    "RestartTool": "it stops and starts the core",
    "UpgradeTool": "it replaces the core",
    "SetupTool": "first setup: it comes before any core",
    "WorkspaceCreateTool": "a new workspace has no core yet",
    "WorkspaceRemoveTool": "it takes the workspace and its core down",
    "TeardownTool": "it takes the workspace and its core down",
    "WorkspaceUpdateTool": "the machine's list of workspaces, not a workspace's own data",
    "ServiceUninstallTool": "the system's service, with the administrator's rights (cli only)",
    "SetupLinkTool": "the setup link is made on this machine only (cli only)",
    "OwnerSignInTool": "a password is asked here and never crosses the port; also how the owner gets back in (cli only)",
    "PersonSignInTool": "a password is asked here and never crosses the port (cli only)",
    "PersonSignInRemoveTool": "a sign-in is changed on this machine only, as it is set (cli only)",
    "AiTryTool": "it asks a model here to try a profile; it keeps only its usage row",
    "VoiceImportHomeHiroTool": _FILE_HERE + "; its preferences reach the core through their one writer",
}


def _tools_run_here() -> dict[str, list[str]]:
    """Each tool a command runs in its own process (``SomeTool().execute(...)``), with the files that do."""
    found: dict[str, list[str]] = {}
    for path in sorted(COMMANDS.glob("*.py")):
        for name in re.findall(r"\b([A-Z]\w*Tool)\(\)\.execute\(", path.read_text(encoding="utf-8")):
            found.setdefault(name, []).append(path.name)
    return found


def _tools_run_through_core() -> set[str]:
    found: set[str] = set()
    for path in COMMANDS.glob("*.py"):
        found |= set(re.findall(r"run_tool(?:_where)?\(\s*([A-Z]\w*Tool)\(\)", path.read_text(encoding="utf-8")))
    return found


def test_every_change_a_command_makes_goes_through_the_core_or_says_why_not() -> None:
    unexplained = {name: files for name, files in _tools_run_here().items()
                   if name not in LOCAL_READS and name not in LOCAL_WRITES}
    assert not unexplained, (
        f"These commands run a tool in their own process: {unexplained}. A change goes through the running core "
        "(workspace_server_client.run_tool); a read, or a change with a reason not to, is listed here.")


@pytest.mark.parametrize("which", [READS_THROUGH_CORE, KNOWLEDGE_THROUGH_CORE], ids=["databases", "knowledge"])
def test_reads_that_open_the_cores_stores_go_through_the_core(which: set[str]) -> None:
    here = set(_tools_run_here()) & which
    assert not here, f"These open the core's stores in the command's own process: {sorted(here)}"
    assert which <= _tools_run_through_core()


def test_with_no_core_a_read_only_workspace_is_said_in_words(tmp_path: Path, monkeypatch) -> None:
    import sqlite3

    class _ReadOnly(PeopleListTool):
        def execute(self, workspace: str | None = None):  # type: ignore[override]
            raise sqlite3.OperationalError("attempt to write a readonly database")

    monkeypatch.setattr(client, "resolve_workspace", lambda _ws: (SimpleNamespace(path=str(tmp_path), id="w"), None))
    with pytest.raises(WorkspaceError, match="may not change Hiro's workspace"):
        client.run_tool(_ReadOnly(), workspace=None)


def test_every_tool_a_command_hands_the_core_can_run_there_and_comes_back_as_its_result() -> None:
    import typing

    from pydantic import TypeAdapter

    registered = {type(tool).__name__: tool for tool in all_tools()}
    for name in _tools_run_through_core():
        tool = registered.get(name)
        assert tool is not None, f"{name} isn't in all_tools(): the control port can't run it"
        assert "http" in type(tool).surfaces, f"{name} is kept off the control port"
        TypeAdapter(typing.get_type_hints(type(tool).execute)["return"])  # run_tool rebuilds its result from it


# --------------------------------------------------------------------------------------------- the running core


@dataclass
class _BrokenResult:
    done: bool


class _BrokenTool(Tool):
    """A tool with a bug: the port answers 500, and its text stays in the core's log."""

    name = "broken_for_test"
    description = "Fails with a bug."
    params = {"workspace": ToolParam(str, "Workspace", required=False)}

    def execute(self, workspace: str | None = None) -> _BrokenResult:
        raise RuntimeError("secret detail of the bug")


class _RunningCore:
    """The core's control port with the people tools, served in a thread on a free port, as `hiro start` does. It
    keeps the name of every tool it ran."""

    def __init__(self, workspace: Path) -> None:
        self.ran: list[str] = []
        registry = ToolRegistry(policy=port_policy, runtime=SimpleNamespace())  # type: ignore[arg-type]
        for tool in (PersonAddTool(), PersonRemoveTool(), PeopleListTool(), _BrokenTool()):
            registry.register(tool)
        invoke = registry.invoke_async

        async def recorded(tool_name: str, params: dict[str, Any] | None = None) -> Any:
            self.ran.append(tool_name)
            return await invoke(tool_name, params)

        registry.invoke_async = recorded  # type: ignore[method-assign]
        http_server.app.state.tool_registry = registry
        http_server.app.state.ctx = None
        http_server.app.state.control_token = new_token(workspace)
        self._server = uvicorn.Server(uvicorn.Config(http_server.app, host="127.0.0.1", port=0, log_level="warning"))
        self._thread = threading.Thread(target=lambda: asyncio.run(self._server.serve()), daemon=True)
        self._thread.start()
        for _ in range(500):
            if self._server.started:
                break
            threading.Event().wait(0.01)
        port = self._server.servers[0].sockets[0].getsockname()[1]
        save_config(workspace, Config(http_port=port))
        write_pid(workspace, PID_FILENAME, os.getpid())

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(5)


@dataclass
class _Workspace:
    name: str
    path: Path


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Workspace:
    # A fix: its own registry, in the test's folder. In the run's shared one, its entry stayed, and a later test on
    # the same worker found workspaces where it expects none (tests/test_test_run_isolation.py, the lab's Windows runs)
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "data"))
    entry, _ = create_workspace(f"ws-{tmp_path.name}", path=tmp_path / "ws")
    return _Workspace(entry.name, Path(entry.path))


@pytest.fixture
def core(workspace: _Workspace, monkeypatch: pytest.MonkeyPatch):
    for name in ("tool_registry", "ctx", "control_token"):
        monkeypatch.setattr(http_server.app.state, name, getattr(http_server.app.state, name, None))
    running = _RunningCore(workspace.path)
    # The core is this test's own process: as the `hiro` command sees it, it runs in another one
    monkeypatch.setattr(client, "core_runs_elsewhere", lambda path: Path(path) == workspace.path)
    yield running
    running.stop()


def test_while_the_core_runs_a_change_is_made_by_the_core_and_comes_back_as_the_tools_result(
    core: _RunningCore, workspace: _Workspace
) -> None:
    ran = client.run_tool_where(PersonAddTool(), name="Maro", role_ids=["adult"], workspace=workspace.name)
    assert ran.live and core.ran == ["person_add"]
    assert type(ran.result).__name__ == "PersonResult" and ran.result.person["name"] == "Maro"

    client.run_tool(PersonRemoveTool(), person="Maro", workspace=workspace.name)
    assert core.ran == ["person_add", "person_remove"]
    assert [p["name"] for p in PeopleListTool().execute(workspace=workspace.name).people] == []


def test_the_cores_refusal_is_raised_in_the_tools_own_class_and_words(core: _RunningCore, workspace: _Workspace) -> None:
    with pytest.raises(PeopleError) as refused_there:
        client.run_tool(PersonRemoveTool(), person="Nobody", workspace=workspace.name)
    with pytest.raises(PeopleError) as refused_here:
        PersonRemoveTool().execute(person="Nobody", workspace=workspace.name)
    assert str(refused_there.value) == str(refused_here.value)


def test_a_bug_in_the_core_comes_back_in_words_without_its_text(core: _RunningCore, workspace: _Workspace) -> None:
    with pytest.raises(client.CoreUnreachable) as failed:
        client.run_tool(_BrokenTool(), workspace=workspace.name)
    assert "something went wrong" in str(failed.value)
    assert "secret detail" not in str(failed.value)
    assert isinstance(failed.value, WorkspaceError)  # every command prints a WorkspaceError's words


def test_with_no_core_running_the_command_makes_the_change_itself(workspace: _Workspace) -> None:
    ran = client.run_tool_where(PersonAddTool(), name="Maro", role_ids=["adult"], workspace=workspace.name)
    assert not ran.live and ran.result.person["name"] == "Maro"


def test_a_pid_file_naming_this_process_is_not_another_core(workspace: _Workspace) -> None:
    write_pid(workspace.path, PID_FILENAME, os.getpid())
    assert not client.core_runs_elsewhere(workspace.path)


def _core_of_another_account(monkeypatch: pytest.MonkeyPatch, workspace: _Workspace, *, now_started: float) -> None:
    """A pid file a service core wrote (pid 4242, started at 1000.0), seen from a terminal of another account, as
    POSIX answers it: the process exists but may not be signalled; ``now_started`` is when pid 4242 started now."""
    (workspace.path / PID_FILENAME).parent.mkdir(parents=True, exist_ok=True)
    (workspace.path / PID_FILENAME).write_text("4242\n1000.0", encoding="utf-8")

    def kill(pid: int, sig: int) -> None:
        raise PermissionError(pid)

    monkeypatch.setattr(process, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(process.os, "kill", kill)
    monkeypatch.setattr(process, "_proc_create_time", lambda pid: now_started)


def test_a_core_running_under_another_account_is_the_core(monkeypatch: pytest.MonkeyPatch,
                                                          workspace: _Workspace) -> None:
    # The lab (Ubuntu, Dec 5, 2026): another account's terminal read the core as stopped, and its `hiro people add`
    # wrote beside it ("attempt to write a readonly database"); its change goes to the core, which asks for the token
    _core_of_another_account(monkeypatch, workspace, now_started=1000.0)
    assert client.core_runs_elsewhere(workspace.path)


def test_a_pid_now_given_to_another_program_is_no_core(monkeypatch: pytest.MonkeyPatch, workspace: _Workspace) -> None:
    _core_of_another_account(monkeypatch, workspace, now_started=5000.0)
    assert not client.core_runs_elsewhere(workspace.path)


def test_another_account_that_cant_look_inside_the_workspace_is_told_in_words(monkeypatch: pytest.MonkeyPatch,
                                                                              workspace: _Workspace) -> None:
    # The lab (Ubuntu and Sequoia, Dec 6, 2026): the workspace closed to the core's account made another account's
    # `hiro people add` end in a traceback at the pid file
    def closed(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(client, "read_pid_record", closed)
    with pytest.raises(client.CoreUnreachable, match="can't read Hiro's workspace"):
        client.core_runs_elsewhere(workspace.path)


def test_a_refusal_is_raised_again_only_as_an_expected_error() -> None:
    assert type(client.CoreRefusal("No such person.", "hirocli.domain.people:PeopleError").as_raised_here()) is PeopleError
    # A bug's class, or one from elsewhere, becomes the words alone
    assert type(client.CoreRefusal("'k'", "builtins:KeyError").as_raised_here()) is ValueError
    assert type(client.CoreRefusal("x", "os:system").as_raised_here()) is ValueError
    assert type(client.CoreRefusal("x", "hirocli.nothing:Here").as_raised_here()) is ValueError
    assert client.is_expected(PeopleError("x")) and not client.is_expected(KeyError("x"))
