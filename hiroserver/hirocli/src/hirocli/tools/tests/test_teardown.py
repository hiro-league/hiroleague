"""Taking workspaces down (issue 430): the plan says what happens to which workspace before anything does; a
workspace's own service goes first; another registry's same-named service is left alone; a service only an
administrator can remove leaves the workspace as it was; uninstall takes every workspace and makes none."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from hiro_commons.winsw_service import NeedsAdminError

from hirocli.constants import ENV_DATA_DIR
from hirocli.domain.workspace import create_workspace, load_registry
from hirocli.tools import service as service_tools
from hirocli.tools import server_control, teardown
from hirocli.tools.workspace import WorkspaceRemoveTool


class _Services:
    """The OS services, as `status` and `uninstall` see them: name → the data folder whose registry it runs."""

    def __init__(self, installed: dict[str, str], *, admin: bool = True) -> None:
        self.installed = installed
        self.admin = admin
        self.removed: list[str] = []

    @staticmethod
    def name(workspace: str | None) -> str:
        return f"hiro-{workspace}" if workspace else "hiro"

    def status(self, *, workspace: str | None = None) -> SimpleNamespace:
        name = self.name(workspace)
        return SimpleNamespace(service=name, installed=name in self.installed, data_dir=self.installed.get(name),
                               user="someone")

    def uninstall(self, *, workspace: str | None = None) -> SimpleNamespace:
        if not self.admin:
            raise NeedsAdminError("Removing the HiroLeague service", f"hiro service uninstall --workspace {workspace}")
        self.removed.append(self.name(workspace))
        return SimpleNamespace(removed=True, https_on_devices=False)


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path))
    stopped: list[Path] = []
    monkeypatch.setattr(server_control, "stop_server", lambda path: (stopped.append(path) or (False, None)))
    import hirogateway.service as gw

    monkeypatch.setattr(gw, "get_status", lambda: SimpleNamespace(instances=[]))
    return tmp_path


def _services(monkeypatch, services: _Services) -> _Services:
    monkeypatch.setattr(service_tools, "system_module", lambda: services)
    return services


def test_the_plan_names_each_workspace_and_what_happens_to_it(data_dir: Path, monkeypatch) -> None:
    create_workspace("home")
    create_workspace("work")
    _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))
    lines = teardown.plan_uninstall(purge=True).lines()
    assert len(lines) == 2
    home = next(line for line in lines if "'home'" in line)
    work = next(line for line in lines if "'work'" in line)
    assert "its folder is deleted" in home and "service" not in home
    assert "its service hiro-work is removed (needs an administrator)" in work


def test_uninstall_removes_the_service_first_then_the_workspace(data_dir: Path, monkeypatch) -> None:
    entry, _ = create_workspace("work")
    services = _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=True))
    assert services.removed == ["hiro-work"]
    assert plan.workspaces[0].done[0] == "service hiro-work removed"
    assert not load_registry().workspaces and not Path(entry.path).exists()


def test_a_same_named_service_of_another_registry_is_left_alone(data_dir: Path, monkeypatch, tmp_path: Path) -> None:
    create_workspace("default")
    # This PC's `hiro` service runs its own workspace, in its own data folder (ProgramData), not this one.
    services = _services(monkeypatch, _Services({"hiro": str(tmp_path / "ProgramData" / "HiroLeague" / "data")}))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=False))
    assert services.removed == [] and plan.workspaces[0].service is None


def test_a_service_needing_an_administrator_leaves_the_workspace_as_it_was(data_dir: Path, monkeypatch) -> None:
    entry, _ = create_workspace("work")
    _services(monkeypatch, _Services({"hiro-work": str(data_dir)}, admin=False))
    stopped: list[Path] = []
    monkeypatch.setattr(server_control, "stop_server", lambda path: (stopped.append(path) or (True, 1)))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=True))
    w = plan.workspaces[0]
    assert "needs an administrator" in (w.problem or "") and "hiro service uninstall --workspace work" in w.problem
    assert stopped == [] and Path(entry.path).exists() and load_registry().workspaces  # the service still runs it


def test_uninstall_with_no_workspace_makes_none(data_dir: Path, monkeypatch) -> None:
    _services(monkeypatch, _Services({}))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=False))
    assert plan.workspaces == [] and not load_registry().workspaces  # before: it made `default` to tear it down


def test_workspace_remove_takes_its_service_down_first(data_dir: Path, monkeypatch) -> None:
    create_workspace("home")
    entry, _ = create_workspace("work")
    services = _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))
    result = WorkspaceRemoveTool().execute(workspace="work", purge=True)
    assert services.removed == ["hiro-work"] and result.teardown is not None
    assert entry.id not in load_registry().workspaces and not Path(entry.path).exists()


# ---------------------------------------------------------------------------------- the apps the core installed


def _installed(workspace_path: Path, home: Path, key: str = "example.hello", title: str = "Hello") -> None:
    from hirocli.domain import installs

    installs.add_install(workspace_path, key=key, kind="app", title=title, version="0.1.0", port=8190,
                         service="hiro-example-hello", account="hiro-example-hello", home=str(home))


class _Remover:
    """Removes an app as the CLI's administrator step would, and says in which order things went."""

    def __init__(self, services: _Services, *, refuse: str = "") -> None:
        self.services = services
        self.refuse = refuse
        self.removed: list[tuple[str, bool, list[str]]] = []

    def __call__(self, workspace_path: Path, workspace_id: str, app: teardown.AppTeardown) -> None:
        if self.refuse:
            raise teardown.AppNotRemoved(self.refuse)
        self.removed.append((app.key, app.purge, list(self.services.removed)))


def test_uninstall_lists_each_app_and_what_happens_to_its_data(data_dir: Path, monkeypatch) -> None:
    entry, _ = create_workspace("home")
    _installed(Path(entry.path), data_dir / "HiroHome")
    _services(monkeypatch, _Services({}))
    data = data_dir / "HiroHome" / "apps" / "example.hello" / "data"
    [kept] = teardown.plan_uninstall(purge=False).lines()
    assert "its app Hello (example.hello) is removed first" in kept and f"its data in {data} is kept" in kept
    [deleted] = teardown.plan_uninstall(purge=True).lines()
    assert f"its data in {data} is deleted" in deleted


def test_uninstall_removes_each_app_before_the_core_and_says_where_its_data_stays(data_dir: Path, monkeypatch) -> None:
    # The fix: uninstalling the core left every installed app behind (its service, account and sudo rule)
    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    services = _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))
    remover = _Remover(services)
    plan = teardown.carry_out(teardown.plan_uninstall(purge=False), remove_app=remover)
    assert remover.removed == [("example.hello", False, [])]  # before the core's own service went
    w = plan.workspaces[0]
    data = data_dir / "HiroHome" / "apps" / "example.hello" / "data"
    assert w.done[:2] == [f"app Hello removed, its data kept in {data}", "service hiro-work removed"]


def test_a_purge_reads_the_apps_before_the_workspace_and_its_table_go(data_dir: Path, monkeypatch) -> None:
    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    remover = _Remover(_services(monkeypatch, _Services({})))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=True), remove_app=remover)
    assert remover.removed == [("example.hello", True, [])] and not Path(entry.path).exists()
    assert plan.workspaces[0].done[0] == "app Hello removed, its data deleted"


def test_an_app_not_removed_leaves_the_core_and_its_workspace_as_they_were(data_dir: Path, monkeypatch) -> None:
    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    services = _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))
    plan = teardown.carry_out(teardown.plan_uninstall(purge=True),
                              remove_app=_Remover(services, refuse="sudo was declined"))
    assert "its app Hello wasn't removed (sudo was declined)" in (plan.workspaces[0].problem or "")
    assert services.removed == [] and Path(entry.path).exists() and load_registry().workspaces
    # With no way to remove it (the control port's uninstall), it is said, and nothing goes either
    plan = teardown.carry_out(teardown.plan_uninstall(purge=True))
    assert "`hiro uninstall`" in (plan.workspaces[0].problem or "") and Path(entry.path).exists()


def test_apps_that_cant_be_read_leave_the_workspace_untouched(data_dir: Path, monkeypatch) -> None:
    import sqlite3

    from hirocli.domain import installs

    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    services = _services(monkeypatch, _Services({"hiro-work": str(data_dir)}))

    def unreadable(path: Path) -> list:
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(installs, "list_installs", unreadable)
    plan = teardown.plan_uninstall(purge=True)
    assert "its installed apps can't be read, so nothing of it is touched" in plan.lines()[0]
    teardown.carry_out(plan, remove_app=_Remover(services))
    assert services.removed == [] and Path(entry.path).exists()


def test_a_purging_teardown_removes_the_apps_first_as_uninstall_does(data_dir: Path, monkeypatch) -> None:
    # A fix: `hiro workspaces teardown <ws> --purge` deleted the installs table and left every app behind
    from hirocli.tools.server import plan_teardown

    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    remover = _Remover(_services(monkeypatch, _Services({})))
    step = plan_teardown("work", purge=True)
    data = data_dir / "HiroHome" / "apps" / "example.hello" / "data"
    [line] = teardown.TeardownPlan(workspaces=[step]).lines()
    assert "its app Hello (example.hello) is removed first" in line and f"its data in {data} is deleted" in line
    teardown.carry_out_workspace(step, remove_app=remover)
    assert remover.removed == [("example.hello", True, [])] and not Path(entry.path).exists()
    assert step.done[0] == "app Hello removed, its data deleted"


def test_a_teardown_that_keeps_the_workspace_keeps_its_apps(data_dir: Path, monkeypatch) -> None:
    from hirocli.tools.server import plan_teardown

    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    _services(monkeypatch, _Services({}))
    assert plan_teardown("work", purge=False).apps == []


def test_removing_a_workspace_with_purge_removes_its_apps_first(data_dir: Path, monkeypatch) -> None:
    # A fix: `hiro workspaces remove <ws> --purge` deleted the installs table and left every app behind
    from hirocli.tools.workspace import plan_remove, remove_planned

    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    remover = _Remover(_services(monkeypatch, _Services({})))
    step = plan_remove(entry, load_registry(), purge=True)
    [line] = teardown.TeardownPlan(workspaces=[step]).lines()
    assert "its app Hello (example.hello) is removed first" in line
    result = remove_planned(step, remove_app=remover)
    assert remover.removed == [("example.hello", True, [])] and result.purged and not Path(entry.path).exists()
    assert step.done[0] == "app Hello removed, its data deleted"


def test_the_remove_tool_alone_refuses_a_purge_while_apps_are_installed(data_dir: Path, monkeypatch) -> None:
    # The admin and the tool have no administrator step: the workspace stays, and the words name the command
    from hirocli.domain.workspace import WorkspaceError

    entry, _ = create_workspace("work")
    _installed(Path(entry.path), data_dir / "HiroHome")
    _services(monkeypatch, _Services({}))
    with pytest.raises(WorkspaceError, match="hiro workspaces teardown --purge"):
        WorkspaceRemoveTool().execute(workspace="work", purge=True)
    assert Path(entry.path).exists() and entry.id in load_registry().workspaces
