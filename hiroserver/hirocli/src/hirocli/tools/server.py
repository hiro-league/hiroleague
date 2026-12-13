"""Server lifecycle tools: setup, start, stop, status, teardown.

These tools own the CLI/agent-facing schema and delegate all heavy lifting
to ``server_control`` (process management, bootstrap) and return dataclasses
from ``server_models``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from hiro_commons.keys import public_key_to_b64
from hiro_commons.log import Logger
from hiro_commons.process import read_pid, read_running_pid

from ..domain.config import Config, load_config, load_state, master_key_path, save_config
from ..domain.crypto import load_or_create_master_key
from ..domain.site_names import SiteNameError, check_core_name
from ..domain.workspace import (
    admin_port_for,
    gateway_port_for,
    http_port_for,
    load_registry,
    resolve_workspace,
    WorkspaceError,
)
from ..constants import ENV_CORE_NAME, PID_FILENAME
from .base import Tool, ToolParam
from . import server_control as ctrl
from . import teardown
from .teardown import TeardownPlan, WorkspaceTeardown
from .server_models import (
    RestartResult,
    SetupResult,
    StartResult,
    StatusResult,
    StopResult,
    UpgradeResult,
    WorkspaceStatusEntry,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _count_configured_providers(workspace_path: Path, workspace_id: str) -> int:
    """Return how many providers have stored credentials (0 on any read error).

    Used only to decide whether `start` prints the "no providers configured"
    nudge after auto-provisioning; a failure here must never block startup, so
    we log and fall back to 0 (which shows the harmless nudge).
    """
    from ..domain.credential_store import CredentialStore

    try:
        return len(CredentialStore(workspace_path, workspace_id).list_configured())
    except Exception:
        Logger.get("TOOLS.START").warning(
            "⚠️ Could not read provider credentials for startup nudge — HiroServer · start",
            exc_info=True,
        )
        return 0


def core_name_for(existing: Config, *, is_new: bool, asked: str | None) -> str:
    """The core's name a setup keeps: the one asked for a new workspace, else the workspace's own. A workspace keeps
    the name it was set up with (nothing renames a core yet: its apps' names and the paired phones' gateway hang on
    it), so another name asked for it is refused in words. Raises WorkspaceError."""
    if asked is None or not asked.strip():
        return existing.core_name
    try:
        name = check_core_name(asked)
    except SiteNameError as exc:
        raise WorkspaceError(str(exc)) from exc
    if not is_new and name != existing.core_name:
        raise WorkspaceError(
            f"This workspace's core is named {existing.core_name} (its admin at {existing.site_domain()}): a "
            "workspace keeps the name it was set up with."
        )
    return name


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


class SetupTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "setup"
    description = (
        "One-time setup: save gateway config, generate device key, "
        "and optionally start the server"
    )
    params = {
        "gateway_url": ToolParam(
            str,
            "The address devices are given for the gateway (default: its LAN name, ws://gate.<core name>.local, "
            "for a new workspace; a workspace keeps its own)",
            required=False,
        ),
        "workspace": ToolParam(str, "Workspace name or id to configure", required=False),
        "http_port": ToolParam(int, "Local HTTP server port override", required=False),
        "start_server": ToolParam(
            bool,
            "Start the server after setup completes (default: false)",
            required=False,
        ),
        "metrics_enabled": ToolParam(bool, "Enable system metrics collection", required=False),
        "metrics_interval": ToolParam(float, "Metrics sampling interval in seconds", required=False),
        "skip_env_import": ToolParam(
            bool,
            "Skip auto-import of API keys from environment (CLI will provision interactively)",
            required=False,
        ),
        "core_name": ToolParam(
            str,
            "The core's name for a new workspace: its admin at <name>.local (default hiro); a workspace keeps its own",
            required=False,
        ),
    }

    def execute(
        self,
        gateway_url: str | None = None,
        workspace: str | None = None,
        http_port: int | None = None,
        start_server: bool = False,
        metrics_enabled: bool | None = None,
        metrics_interval: float | None = None,
        skip_env_import: bool = False,
        core_name: str | None = None,
    ) -> SetupResult:
        entry, registry, workspace_path = ctrl.resolve_or_create(workspace)
        is_new = not (workspace_path / "config.json").exists()
        existing = load_config(workspace_path)
        name = core_name_for(existing, is_new=is_new, asked=core_name)

        # A new workspace's own gateway takes its slot's port, so two workspaces with Devices on don't collide; a
        # workspace made before keeps its own (a phone paired by address and port reaches it there).
        gateway_port = gateway_port_for(registry, entry.port_slot) if is_new else existing.gateway_port
        # The address devices are given: the one asked; else a workspace keeps its own, and a new one takes the
        # gateway's LAN name under its core's name (Config). Never a localhost address: no phone reaches one.
        asked_gateway = (gateway_url or "").strip()
        config = Config(
            device_id=existing.device_id,
            gateway_url=asked_gateway or ("" if is_new else existing.gateway_url),
            gateway_builtin=existing.gateway_builtin,
            gateway_port=gateway_port,
            http_host=existing.http_host,
            http_port=http_port or http_port_for(registry, entry.port_slot),
            admin_port=admin_port_for(registry, entry.port_slot),
            # Carry the extension address forward so re-running setup keeps it.
            extension_host=existing.extension_host,
            extension_port=existing.extension_port,
            pairing_code_length=existing.pairing_code_length,
            pairing_code_ttl_seconds=existing.pairing_code_ttl_seconds,
            attestation_expires_days=existing.attestation_expires_days,
            # Carry forward logging fields so re-setup does not reset a customized config.
            log_level=existing.log_level,
            log_dir=existing.log_dir,
            module_log_levels=existing.module_log_levels,
            metrics_enabled=metrics_enabled if metrics_enabled is not None else existing.metrics_enabled,
            metrics_interval=metrics_interval if metrics_interval is not None else existing.metrics_interval,
            metrics_history_size=existing.metrics_history_size,
            core_name=name,
        )
        save_config(workspace_path, config)
        private_key = load_or_create_master_key(workspace_path)
        public_key_b64 = public_key_to_b64(private_key.public_key())
        ctrl.ensure_mandatory_devices_channel(workspace_path, config)
        ctrl.ensure_default_preferences(workspace_path)

        from ..domain.credential_store import CredentialStore, EnvKeysRefused
        from ..domain.onboarding_defaults import fill_onboarding_defaults
        from ..runtime.preferences_runtime import preferences_runtime_for

        providers_imported = 0
        if not skip_env_import:
            cred_store = CredentialStore(workspace_path, entry.id)
            try:
                providers_imported = cred_store.import_detected_env_keys()
            except EnvKeysRefused as refused:  # a test environment with fake AI: setup goes on without them
                Logger.get("TOOLS.SETUP").info(f"Setup: {refused}", workspace=entry.name)
            if providers_imported:
                Logger.get("TOOLS.SETUP").info(
                    "✅ Imported provider API keys from environment — HiroServer · setup",
                    count=providers_imported,
                    workspace=entry.name,
                )
            # Phase 3c: fill empty default_* slots from catalog (non-interactive — no prompt).
            ordered = [m.provider_id for m in cred_store.list_configured()]
            applied = preferences_runtime_for(workspace_path).change(
                lambda prefs: fill_onboarding_defaults(prefs, workspace_path, entry.id, ordered),
            )
            if applied:
                Logger.get("TOOLS.SETUP").info(
                    "✅ Applied catalog default models — HiroServer · setup · onboarding",
                    models=", ".join(f"{s.catalog_kind}={s.model_id}" for s in applied),
                    workspace=entry.name,
                )

        if start_server:
            ctrl.start_server(workspace_path, config, workspace_name=entry.name, foreground=False)

        return SetupResult(
            workspace=entry.name,
            workspace_id=entry.id,
            workspace_path=str(workspace_path),
            device_id=config.device_id,
            gateway_url=config.gateway_url,
            http_port=config.http_port,
            master_key=str(master_key_path(workspace_path)),
            desktop_pub=public_key_b64,
            server_started=start_server,
            providers_imported=providers_imported,
            core_name=config.core_name,
        )


class StartTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "start"
    description = "Start the Hiro server for a workspace (background by default)"
    params = {
        "workspace": ToolParam(str, "Workspace name or id to start", required=False),
        "foreground": ToolParam(
            bool,
            "Run the server in the foreground with live log output",
            required=False,
        ),
        "admin": ToolParam(
            bool,
            "Also start the admin UI on its dedicated port",
            required=False,
        ),
        "metrics": ToolParam(
            bool,
            "Enable system metrics collection for this run",
            required=False,
        ),
    }

    def execute(
        self,
        workspace: str | None = None,
        foreground: bool = False,
        # Admin UI is on by default (end-user product default); pass admin=False
        # (CLI: --no-admin) for headless runs.
        admin: bool = True,
        metrics: bool = False,
    ) -> StartResult:
        entry, registry, workspace_path = ctrl.resolve_or_create(workspace)

        # Zero-config first run: a truly fresh workspace (no config.json yet) is
        # auto-provisioned with a minimal setup instead of forcing the user to
        # run `hiro workspaces setup` first. Reuses SetupTool (Tool composition)
        # with env-key scanning disabled — writes
        # only the mandatory skeleton (config + default preferences; master key
        # and devices channel are ensured by start_server below). A missing
        # config.json only ever happens pre-first-setup, so this is scoped to
        # genuinely fresh workspaces and never stomps an existing config.
        provisioned = False
        providers_configured = 0
        # A service installed with a name (`hiro service install --name`) makes its workspace here, with that name.
        asked_name = os.environ.get(ENV_CORE_NAME, "").strip() or None
        if not (workspace_path / "config.json").exists():
            SetupTool().execute(
                workspace=entry.name,
                skip_env_import=True,
                core_name=asked_name,
            )
            provisioned = True
            providers_configured = _count_configured_providers(workspace_path, entry.id)

        config = load_config(workspace_path)
        if asked_name and not provisioned and asked_name.lower() != config.core_name:
            Logger.get("TOOLS.START").warning(
                f"⚠️ The service asks for the name {asked_name}, but this workspace's core is named "
                f"{config.core_name}: it keeps its own — HiroServer · start",
                workspace=entry.name,
            )

        pid = read_running_pid(workspace_path, PID_FILENAME)
        if pid:
            return StartResult(
                workspace=entry.name,
                workspace_path=str(workspace_path),
                already_running=True,
                pid=pid,
                http_host=config.http_host,
                http_port=config.http_port,
                admin_port=config.admin_port if admin else None,
            )

        ctrl.start_server(
            workspace_path, config,
            workspace_name=entry.name, foreground=foreground, admin=admin, metrics=metrics,
        )

        new_pid = read_pid(workspace_path, PID_FILENAME)
        return StartResult(
            workspace=entry.name,
            workspace_path=str(workspace_path),
            already_running=False,
            pid=new_pid,
            http_host=config.http_host,
            http_port=config.http_port,
            admin_port=config.admin_port if admin else None,
            provisioned=provisioned,
            providers_configured=providers_configured,
        )


def _mode(mode: str | None) -> str:
    """A stop's mode: wait (the default) or now (Ground B, phase 12)."""
    from ..runtime.running_work import MODES, WAIT

    value = (mode or WAIT).strip().lower()
    if value not in MODES:
        raise ValueError(f"A stop waits for the running work (wait) or cuts it (now), not {mode!r}.")
    return value


class StopTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "stop"
    description = "Stop the running Hiro server for a workspace"
    params = {
        "workspace": ToolParam(str, "Workspace name or id to stop", required=False),
        "mode": ToolParam(
            str,
            "With work running: wait for it to finish (wait, the default) or cut it now (now)",
            required=False,
        ),
    }

    def execute(self, workspace: str | None = None, mode: str = "wait", on_wait: ctrl.OnWait | None = None) -> StopResult:
        entry, _, workspace_path = ctrl.resolve_or_create(workspace)
        # Report what actually happened — stop_server identity-checks the pid, so a stale/recycled
        # pid file yields was_running=False ("not running") instead of a false "Server stopped".
        was_running, pid = ctrl.stop_server(workspace_path, _mode(mode), on_wait=on_wait)
        return StopResult(workspace=entry.name, was_running=was_running, pid=pid)


class RestartTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "restart"
    description = "Gracefully restart the Hiro server for a workspace"
    params = {
        "workspace": ToolParam(str, "Workspace name or id to restart", required=False),
        "foreground": ToolParam(
            bool,
            "Run the restarted server in the foreground with live log output",
            required=False,
        ),
        "admin": ToolParam(
            bool,
            "Also start the admin UI on its dedicated port",
            required=False,
        ),
        "metrics": ToolParam(
            bool,
            "Enable system metrics collection for this run",
            required=False,
        ),
        "mode": ToolParam(
            str,
            "With work running: wait for it to finish (wait, the default) or cut it now (now)",
            required=False,
        ),
    }

    def execute(
        self,
        workspace: str | None = None,
        foreground: bool = False,
        # Admin UI is on by default (end-user product default); pass admin=False
        # (CLI: --no-admin) for headless runs.
        admin: bool = True,
        metrics: bool = False,
        mode: str = "wait",
        on_wait: ctrl.OnWait | None = None,
    ) -> RestartResult:
        entry, _, workspace_path = ctrl.resolve_or_create(workspace)

        if not (workspace_path / "config.json").exists():
            raise ValueError(
                f"Workspace '{entry.name}' is not configured. "
                f"Run 'hiro workspaces setup {entry.name}' first."
            )

        config = load_config(workspace_path)
        pid = read_running_pid(workspace_path, PID_FILENAME)
        was_running = pid is not None

        if was_running:
            if os.getpid() == pid:
                from hirocli.runtime.http_server import request_restart

                request_restart(admin=admin, mode=_mode(mode))
                return RestartResult(
                    workspace=entry.name,
                    workspace_path=str(workspace_path),
                    was_running=True,
                    pid=pid,
                    new_pid=None,
                    http_host=config.http_host,
                    http_port=config.http_port,
                    admin_port=config.admin_port if admin else None,
                )

            ctrl.stop_server(workspace_path, _mode(mode), on_wait=on_wait)

        ctrl.start_server(
            workspace_path, config,
            workspace_name=entry.name, foreground=foreground, admin=admin, metrics=metrics,
        )

        new_pid = read_pid(workspace_path, PID_FILENAME)
        return RestartResult(
            workspace=entry.name,
            workspace_path=str(workspace_path),
            was_running=was_running,
            pid=pid,
            new_pid=new_pid,
            http_host=config.http_host,
            http_port=config.http_port,
            admin_port=config.admin_port if admin else None,
        )


class StatusTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "status"
    description = "Show server and WebSocket connection status for one or all workspaces"
    params = {
        "workspace": ToolParam(
            str,
            "Workspace name or id to query (omit to show all workspaces)",
            required=False,
        ),
    }

    def execute(self, workspace: str | None = None) -> StatusResult:
        registry = load_registry()

        if not registry.workspaces:
            return StatusResult(workspaces=[])

        if workspace is not None:
            entry, _ = resolve_workspace(workspace, machine=True)
            ids = [entry.id]
        else:
            ids = list(registry.workspaces.keys())

        entries = []
        for ws_id in ids:
            ws_entry = registry.workspaces[ws_id]
            ws_path = Path(ws_entry.path)
            pid = read_running_pid(ws_path, PID_FILENAME)
            running = pid is not None
            state = load_state(ws_path)
            config = load_config(ws_path)
            entries.append(
                WorkspaceStatusEntry(
                    id=ws_id,
                    name=ws_entry.name,
                    is_default=ws_id == registry.default_workspace,
                    server_running=running,
                    pid=pid,
                    ws_connected=state.ws_connected,
                    last_connected=state.last_connected,
                    gateway_url=state.gateway_url or config.gateway_url or None,
                    device_id=config.device_id,
                    http_host=config.http_host,
                    http_port=config.http_port,
                    admin_port=config.admin_port,
                    parts={name: part.model_dump() for name, part in state.parts.items()} if running else {},
                )
            )
        return StatusResult(workspaces=entries)


def plan_teardown(workspace: str | None, *, purge: bool) -> WorkspaceTeardown:
    """What tearing one workspace down does (tools/teardown.py): read before it is done. A workspace that isn't in
    the registry is a WorkspaceError: none is made to be taken down. With purge, its installed apps go first, as
    `hiro uninstall`'s do (a fix: the purge deleted the table that named them, and they were left behind); without,
    the workspace and its table stay, and so do they."""
    entry, registry = resolve_workspace(workspace, machine=True)
    step = teardown.plan_workspace(entry, registry, purge=purge, leaves_list=purge)
    if purge:
        teardown.read_apps(step, purge=True)
    return step


class TeardownTool(Tool):
    surfaces = frozenset({"cli", "http"})
    port_refused = frozenset({"purge"})  # deletes folders: the hiro command only (Ground B)
    name = "teardown"
    description = (
        "Take a workspace down: remove the OS service that runs it, stop its server; with purge, also delete its "
        "folder and drop it from the list"
    )
    params = {
        "workspace": ToolParam(str, "Workspace name or id to tear down", required=False),
        "purge": ToolParam(
            bool,
            "Also delete the workspace folder (config, state, keys, logs…)",
            required=False,
        ),
    }

    def execute(
        self,
        workspace: str | None = None,
        purge: bool = False,
    ) -> WorkspaceTeardown:
        step = plan_teardown(workspace, purge=purge)
        teardown.carry_out_workspace(step)
        return step


class UninstallTool(Tool):
    surfaces = frozenset({"cli", "http"})
    port_refused = frozenset({"purge"})  # deletes folders: the hiro command only (Ground B)
    name = "uninstall"
    description = (
        "Take every workspace and standalone gateway down (their services, servers; with purge their folders), "
        "before the package is removed"
    )
    params = {
        "purge": ToolParam(bool, "Also delete every workspace's folder and every gateway's files", required=False),
    }

    def execute(self, purge: bool = False) -> TeardownPlan:
        return teardown.carry_out(teardown.plan_uninstall(purge=purge))


# ---------------------------------------------------------------------------
# Upgrade
# ---------------------------------------------------------------------------
#
# `hiro upgrade` exists because `uv tool upgrade hiroleague` alone does not
# always pick up newer versions: uv records the *resolved* version of an
# unconstrained tool spec in its receipt, so subsequent `upgrade` calls can
# report "Nothing to upgrade" even when PyPI has a newer release. The
# documented escape hatch is `uv tool upgrade --reinstall`, which deletes the
# tool venv and re-resolves from scratch. That's safe — Python wheels have no
# install/uninstall hooks, and user-data directories live outside the venv.
#
# We hide that behind a simple `hiro upgrade` so end users never need to know
# about uv's quirks. The same command also handles workspace devs (editable
# installs) and pip/pipx users by detecting the install method.


def _detect_install_method(installed_path: Path | None) -> tuple[str, str]:
    """Classify how the currently-running `hirocli` is installed.

    Returns ``(method, explanation)``. See ``UpgradeResult.install_method``
    for the list of methods.

    Detection is best-effort and based on the install path. We can't ask
    uv "did you install this?" directly, so we recognise its standard
    layout (``…/uv/tools/<name>/…``) and pipx's (``…/pipx/venvs/<name>/…``).
    """
    if installed_path is None:
        return "unknown", "Could not determine where hirocli is installed."

    path_str = str(installed_path).replace("\\", "/").lower()

    # uv tool layout: <data-dir>/uv/tools/<tool-name>/lib/...
    if "/uv/tools/" in path_str:
        if "/uv/tools/hiroleague/" in path_str:
            return (
                "uv-tool-hiroleague",
                "Installed via `uv tool install hiroleague` (end-user meta-package).",
            )
        if "/uv/tools/hirocli/" in path_str:
            return (
                "uv-tool-hirocli",
                "Installed via `uv tool install --editable hirocli` (workspace dev).",
            )
        return (
            "uv-tool-hirocli",
            "Installed via `uv tool install` (uv tool layout detected).",
        )

    # pipx layout: <data-dir>/pipx/venvs/<tool-name>/lib/...
    if "/pipx/venvs/" in path_str:
        return (
            "pipx-hiroleague",
            "Installed via `pipx install hiroleague`.",
        )

    # Editable installs leave a .pth file or an `__editable__` finder; the
    # easiest signal is whether the package metadata points at a source tree
    # we can write into. Best-effort: if the path contains "src/hirocli", it's
    # an editable workspace install (e.g. `uv pip install -e .`).
    if "/src/hirocli" in path_str:
        return (
            "editable",
            "Editable install detected — upgrade by pulling the repo and re-running `uv sync`.",
        )

    return "pip", "Installed via pip into a regular Python environment."


def torch_backend(platform: str = sys.platform) -> str | None:
    """On Linux, the torch build this install runs, as uv's torch backend names it (``cpu``, ``cu130``...), from its
    version's build (``2.12.0+cpu``): an upgrade keeps it, since uv's receipt doesn't remember the backend and PyPI's
    Linux torch is NVIDIA's (~2 GB). None elsewhere, and for PyPI's own build, which an upgrade then keeps as it is."""
    if not platform.startswith("linux"):
        return None
    try:
        version = metadata.version("torch")
    except metadata.PackageNotFoundError:
        return "cpu"  # a Linux install with no torch yet gets the processor-only one (Michel, Nov 27, 2026)
    return version.partition("+")[2] or None


def _build_upgrade_command(method: str, backend: str | None = None) -> list[str] | None:
    """Return the recommended shell command for the given install method; ``backend``: the torch build to keep
    (``torch_backend``).

    ``None`` means there's no fully-automatic upgrade path (editable /
    unknown) — the user has to handle it themselves.
    """
    if method == "uv-tool-hiroleague":
        if backend:
            # `uv tool upgrade` takes no torch backend: install it again, newest, on this install's Python and build.
            python = f"{sys.version_info.major}.{sys.version_info.minor}"
            return ["uv", "tool", "install", "--upgrade", "--reinstall", "--python", python, "--torch-backend",
                    backend, "hiroleague"]
        # --reinstall forces uv to drop the cached pin and re-resolve, which
        # is the only way to escape "Nothing to upgrade" on already-pinned
        # tool installs.
        return ["uv", "tool", "upgrade", "--reinstall", "hiroleague"]
    if method == "uv-tool-hirocli":
        return ["uv", "tool", "upgrade", "--reinstall", "hirocli"]
    if method == "pipx-hiroleague":
        return ["pipx", "upgrade", "hiroleague"]
    if method == "pip":
        # `python -m pip` (rather than bare `pip`) so we hit the same
        # interpreter that's running `hiro` — avoids the classic "wrong pip"
        # footgun on systems with multiple Pythons.
        return [sys.executable, "-m", "pip", "install", "--upgrade", "hiroleague"]
    return None


class UpgradeTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "upgrade"
    description = (
        "Detect how Hiro is installed and run the right upgrade command "
        "(uv tool upgrade --reinstall / pipx / pip)"
    )
    params = {
        "workspace": ToolParam(
            str,
            "Workspace whose server should be stopped before upgrading "
            "(default: registry default)",
            required=False,
        ),
        "dry_run": ToolParam(
            bool,
            "Detect install method and print the recommended command, "
            "but do not run it",
            required=False,
        ),
        "stop_server": ToolParam(
            bool,
            "Stop the running server before upgrading (default: true). "
            "Required on Windows to release locked files in the venv.",
            required=False,
        ),
        "restart_server": ToolParam(
            bool,
            "Start the server again after a successful upgrade if it was "
            "running before (default: true)",
            required=False,
        ),
        "mode": ToolParam(
            str,
            "With work running in the server: wait for it to finish (wait, the default) or cut it now (now)",
            required=False,
        ),
    }

    def execute(
        self,
        workspace: str | None = None,
        dry_run: bool = False,
        stop_server: bool = True,
        restart_server: bool = True,
        mode: str = "wait",
        on_wait: ctrl.OnWait | None = None,
    ) -> UpgradeResult:
        log = Logger.get("TOOLS.UPGRADE")

        # Resolve the package version + install path. We prefer the umbrella
        # `hiroleague` metadata when present (end-user install); fall back to
        # `hirocli` for workspace devs.
        version_str = "unknown"
        install_path: Path | None = None
        for name in ("hiroleague", "hirocli"):
            try:
                version_str = metadata.version(name)
                dist = metadata.distribution(name)
                if dist.locate_file(""):
                    install_path = Path(str(dist.locate_file("")))
                break
            except metadata.PackageNotFoundError:
                continue

        method, explanation = _detect_install_method(install_path)
        upgrade_cmd = _build_upgrade_command(method, torch_backend())

        # Inspect the server state for the requested (or default) workspace
        # so we can stop/restart around the upgrade. We tolerate "no
        # workspace yet" — a user might be upgrading before they've ever
        # configured one.
        server_was_running = False
        server_pid: int | None = None
        server_workspace: str | None = None
        workspace_path: Path | None = None
        config_for_restart: Config | None = None
        try:
            entry, _, workspace_path = ctrl.resolve_or_create(workspace)
            server_workspace = entry.name
            server_pid = read_running_pid(workspace_path, PID_FILENAME)
            server_was_running = server_pid is not None
            if server_was_running and (workspace_path / "config.json").exists():
                config_for_restart = load_config(workspace_path)
        except WorkspaceError:
            pass

        if dry_run or upgrade_cmd is None:
            log.info(
                "Upgrade plan — HiroServer · upgrade",
                method=method,
                version=version_str,
                command=" ".join(upgrade_cmd) if upgrade_cmd else "(none)",
            )
            return UpgradeResult(
                installed_version=version_str,
                install_method=method,
                upgrade_command=upgrade_cmd,
                explanation=explanation,
                server_was_running=server_was_running,
                server_pid=server_pid,
                server_workspace=server_workspace,
                executed=False,
                exit_code=None,
                server_restarted=False,
            )

        if stop_server and server_was_running and workspace_path is not None:
            log.info(
                "Stopping server before upgrade — HiroServer · upgrade",
                workspace=server_workspace,
                pid=server_pid,
            )
            ctrl.stop_server(workspace_path, _mode(mode), on_wait=on_wait)

        log.info(
            "⬆️ Running upgrade — HiroServer · upgrade",
            method=method,
            command=" ".join(upgrade_cmd),
        )
        # We deliberately don't capture stdout/stderr — uv/pipx/pip print
        # nicely-formatted progress that the user benefits from seeing live.
        # Failure surfaces via the returncode; we log it and let the CLI
        # layer render it.
        try:
            proc = subprocess.run(upgrade_cmd, check=False)
            exit_code = proc.returncode
        except FileNotFoundError as exc:
            log.error(
                "❌ Upgrade command not found — HiroServer · upgrade",
                command=upgrade_cmd[0],
                error=str(exc),
                exc_info=True,
            )
            exit_code = 127

        upgrade_ok = exit_code == 0
        server_restarted = False
        if (
            upgrade_ok
            and restart_server
            and server_was_running
            and workspace_path is not None
            and config_for_restart is not None
        ):
            log.info(
                "Restarting server after upgrade — HiroServer · upgrade",
                workspace=server_workspace,
            )
            ctrl.start_server(
                workspace_path,
                config_for_restart,
                workspace_name=server_workspace or "default",
                foreground=False,
            )
            server_restarted = True

        return UpgradeResult(
            installed_version=version_str,
            install_method=method,
            upgrade_command=upgrade_cmd,
            explanation=explanation,
            server_was_running=server_was_running,
            server_pid=server_pid,
            server_workspace=server_workspace,
            executed=True,
            exit_code=exit_code,
            server_restarted=server_restarted,
        )
