"""Service tools: install, remove, start, stop and inspect the Hiro server as a system service.

The same five operations on each system, one module each: Linux runs it under systemd (``service_linux``), Windows
under WinSW (``service_windows``), Mac under launchd (``service_mac``). CLI-only (``hiro service ...``): installing a
system service needs root or an administrator, so neither the agent nor the HTTP surface (both run inside the
unprivileged server) can do it.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.systemd_service import ServiceError

from .. import install_steps
from ..domain.site_names import check_core_name
from .base import Tool, ToolParam
from .service_models import (
    InstallStepsResult,
    ServiceControlResult,
    ServiceInstallResult,
    ServiceStatusResult,
    ServiceUninstallResult,
)

_SYSTEMS = {"linux": "service_linux", "win32": "service_windows", "darwin": "service_mac"}


def current_system() -> str:
    return "linux" if sys.platform.startswith("linux") else sys.platform


def system_module() -> ModuleType:
    """This system's service operations (imported on first use: each pulls in its own system's helpers)."""
    import importlib

    name = _SYSTEMS.get(current_system())
    if name is None:
        from hiro_commons.systemd_service import ServiceError

        raise ServiceError(f"Running Hiro League as a service is not supported on {sys.platform}.")
    return importlib.import_module(f".{name}", __package__)


log = Logger.get("TOOLS.SERVICE")


_WORKSPACE = ToolParam(str, "Workspace the service runs (default: the service's default workspace)", required=False)


class ServiceInstallTool(Tool):
    surfaces = frozenset({"cli"})
    name = "service_install"
    description = (
        "Install the Hiro server as a system service that starts at boot and restarts on failure "
        "(systemd, a Windows service or a Mac LaunchDaemon; needs root or an administrator)"
    )
    params = {
        "user": ToolParam(
            str, "Linux and Mac: the account the service runs as (default: the one installing it)", required=False,
        ),
        "workspace": _WORKSPACE,
        "home": ToolParam(
            str, "Windows: the folder for the program and its Python (default: %ProgramData%\\HiroLeague)",
            required=False,
        ),
        "data_dir": ToolParam(str, "Windows: the folder for the workspace (default: <home>\\data)", required=False),
        "source": ToolParam(
            str, "Windows: what to install for the service (default: this version of hiroleague)", required=False,
        ),
        "core_name": ToolParam(
            str, "The core's name, for the service's new workspace: its admin at <name>.local (default hiro); a "
                 "workspace that exists keeps its own", required=False,
        ),
    }

    def execute(
        self,
        user: str | None = None,
        workspace: str | None = None,
        home: str | None = None,
        data_dir: str | None = None,
        source: str | None = None,
        core_name: str | None = None,
    ) -> ServiceInstallResult:
        # Checked before anything is installed or an admin is asked: the service's first start sets its workspace up
        # with it (ENV_CORE_NAME)
        name = check_core_name(core_name) if core_name and core_name.strip() else None
        return system_module().install(user=user, workspace=workspace, home=home, data_dir=data_dir, source=source,
                                       core_name=name)


def install_walk(
    tool: ServiceInstallTool,
    workspace: str | None,
    *,
    on_step: Callable[[install_steps.StepState], None] = lambda _s: None,
    on_wait: Callable[[install_steps.Step], None] = lambda _s: None,
    **options: str | None,
) -> install_steps.WalkOutcome:
    """`hiro service install`'s steps (install_steps.py): register the service when it is the step to do, start it
    when it is registered but stopped, then wait for each milestone; it stops at the first that fails. Run where the
    install runs (an elevated run on Windows): the service's data folder is its own and an administrator's."""
    system = system_module()
    # Before any step: the walk runs where the install's rights are (it reads the service's own workspace)
    system.require_install_rights(workspace=workspace, **options)
    facts = install_steps.facts_for_install(
        workspace, lambda: system.status(workspace=workspace), service=_service_name(workspace),
    )
    was_there = _installed(system, workspace)
    from ..domain.hiro_home import hiro_home

    home = Path(options["home"]) if options.get("home") else hiro_home()
    outcome = install_steps.walk(
        facts,
        {
            install_steps.SERVICE: lambda: tool.execute(workspace=workspace, **options),
            install_steps.STARTED: lambda: _start_if_stopped(system, workspace),
        },
        on_step=on_step,
        on_wait=on_wait,
        marker=install_steps.marker_path(home, _service_name(workspace)),
        logs=install_steps.ServiceLogs(facts),
    )
    if isinstance(outcome.installed, ServiceInstallResult):
        outcome.installed.first_install = not was_there
        outcome.installed.admin_port, outcome.installed.site_domain = outcome.admin_port, outcome.site_domain
    if outcome.finished:
        outcome.setup_link = _setup_link(outcome, front_door=not workspace)
    return outcome


def _setup_link(outcome: install_steps.WalkOutcome, *, front_door: bool) -> str | None:
    """The link that makes its opener the owner, made here where the install may write the service's workspace (an
    elevated run on Windows); None once there is an owner, or when the workspace isn't known."""
    from ..domain.setup_link import SetupLinkError
    from ..services.setup.link import make_link

    if outcome.workspace_path is None or outcome.admin_port is None or not outcome.site_domain:
        return None
    try:
        return make_link(Path(outcome.workspace_path), outcome.admin_port, outcome.site_domain, front_door=front_door)
    except SetupLinkError:  # an owner exists: the end says where to sign in instead
        return None


def _service_name(workspace: str | None) -> str:
    from .. import linux_service as ls

    return ls.service_name(workspace)


def _installed(system: ModuleType, workspace: str | None) -> bool:
    try:
        return system.status(workspace=workspace).installed
    except ServiceError as exc:  # the walk's first step says what is wrong with this system
        log.debug("Could not tell whether the service was installed before", error=str(exc))
        return False


def _start_if_stopped(system: ModuleType, workspace: str | None) -> None:
    """Hiro started's action: the service registered but stopped is started (a running one is left alone)."""
    if not system.status(workspace=workspace).running:
        system.start(workspace=workspace)


class InstallStepsTool(Tool):
    """The core's install steps, each done or not with what to do (install_steps.py): the terminal's
    `hiro service steps` and the admin's Setup steps panel. The admin hands it the running server (``server``); the
    terminal reads the service as the install does."""

    surfaces = frozenset({"cli", "http"})
    agent_default = False
    name = "install_steps"
    description = (
        "List the core's install steps (service registered, Hiro started, front door up, name announced, gateway "
        "started, admin answers), each done or not, with what to do"
    )
    params = {"workspace": _WORKSPACE}

    def __init__(self, server: Any = None) -> None:
        self._server = server  # the running server's ServerContext, when the admin asks

    def execute(self, workspace: str | None = None) -> InstallStepsResult:
        if self._server is not None:
            ctx = self._server
            facts = install_steps.facts_in_server(ctx.workspace_path, ctx.workspace_name, ctx.config)
        else:
            system = system_module()
            facts = install_steps.facts_for_install(
                workspace, lambda: system.status(workspace=workspace), service=_service_name(workspace),
            )
        steps = install_steps.check_all(facts)
        unchecked = any(s.state == install_steps.NOT_RUN for s in steps)
        return InstallStepsResult(steps=steps, needs_rights=install_steps.NEEDS_RIGHTS if unchecked else "")


class ServiceUninstallTool(Tool):
    surfaces = frozenset({"cli"})
    name = "service_uninstall"
    description = "Stop and remove the Hiro service (needs root or an administrator; keeps data and secrets)"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> ServiceUninstallResult:
        return system_module().uninstall(workspace=workspace)


class ServiceStatusTool(Tool):
    surfaces = frozenset({"cli"})
    name = "service_status"
    description = "Show the state of the Hiro service"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> ServiceStatusResult:
        return system_module().status(workspace=workspace)


class ServiceStartTool(Tool):
    surfaces = frozenset({"cli"})
    name = "service_start"
    description = "Start the installed Hiro service (needs root or an administrator)"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> ServiceControlResult:
        return system_module().start(workspace=workspace)


class ServiceStopTool(Tool):
    surfaces = frozenset({"cli"})
    name = "service_stop"
    description = "Stop the Hiro service until its next start or the next boot (needs root or an administrator)"
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> ServiceControlResult:
        return system_module().stop(workspace=workspace)
