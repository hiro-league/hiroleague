"""Server process control and bootstrap helpers.

Pure domain logic — no Tool classes, no Console dependency.
Functions return structured data or raise on failure; the Tool and CLI
layers decide how to present results to the user.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_commons.constants.timing import DEFAULT_PING_INTERVAL_SECONDS
from hiro_commons.log import Logger
from hiro_commons.ports import port_free
from hiro_commons.process import (
    find_workspace_root,
    is_running,
    kill_process,
    read_running_pid,
    remove_pid,
    spawn_detached,
    stderr_tail,
    stop_process,
    uv_python_cmd,
    wait_for_pid,
)

from ..constants import (
    ENV_ADMIN_UI,
    ENV_METRICS,
    ENV_SERVICE_MANAGER,
    ENV_WORKSPACE,
    ENV_WORKSPACE_PATH,
    PID_FILENAME,
    SERVICE_RESTART_EXIT_CODE,
    TERMINAL_MANAGER,
)
from ..domain.channel_config import ChannelConfig, load_channel_config, save_channel_config
from ..domain.config import Config, load_config, master_key_path, workspace_log_dir
from ..domain.crypto import load_or_create_master_key
from ..domain.features import feature_active
from ..domain.workspace import WorkspaceError, WorkspaceRegistry, create_workspace, resolve_workspace
from ..domain.workspace_server_client import STARTING_CORE_WAIT_S

log = Logger.get("TOOLS.SERVER")


# ---------------------------------------------------------------------------
# Admin UI readiness
# ---------------------------------------------------------------------------


def port_answers(port: int, timeout: float = 0.3) -> bool:
    """Whether something accepts TCP connections on this machine's ``port``."""
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def admin_ui_ready(admin_port: int, timeout: float = 0.3) -> bool:
    """Return True if something is accepting TCP connections on the admin port.

    A successful connect means the in-process admin UI (see server_process.py)
    has bound ``admin_port`` and is ready to serve. Used to avoid advertising a
    dashboard URL before it actually responds.
    """
    return port_answers(admin_port, timeout)


def wait_for_admin_ui(admin_port: int, timeout: float = 15.0) -> bool:
    """Poll ``admin_port`` until the admin UI is bound, or ``timeout`` elapses.

    Background ``hiro start`` returns once the server's control port answers; the
    admin UI binds its own port at about the same time (it is launched as an async task).
    Callers use this to wait for a real, clickable URL and to detect a bind
    failure instead of printing a dead link. Returns True once bound.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if admin_ui_ready(admin_port):
            return True
        time.sleep(0.25)
    return False


# ---------------------------------------------------------------------------
# Server process control
# ---------------------------------------------------------------------------


def start_server(
    workspace_path: Path,
    config: Config,
    *,
    workspace_name: str,
    foreground: bool = False,
    admin: bool = False,
    metrics: bool = False,
) -> int | None:
    """Start the Hiro server for a workspace.

    Returns the child PID on success (``None`` for foreground mode, which
    blocks until the server exits).
    """
    load_or_create_master_key(workspace_path)
    ensure_mandatory_devices_channel(workspace_path, config)

    pid = read_running_pid(workspace_path, PID_FILENAME)
    if pid:
        return pid  # already running — caller decides what to tell the user
    check_ports(config, admin=admin)

    if foreground:
        import asyncio as _asyncio

        try:
            from hirocli.runtime import first_imports
            from hirocli.runtime.server_process import _main
        except ImportError as exc:
            # A fresh Windows lacks Microsoft's C++ runtime, which the graph database needs: say what to install,
            # not a traceback about _kuzu
            from .. import cpp_runtime

            if sys.platform == "win32" and cpp_runtime.missing():
                # ValueError: `hiro start` prints it as words (commands/root.py)
                raise ValueError(f"Microsoft's Visual C++ runtime is missing here: {cpp_runtime.BY_HAND}.") from exc
            raise

        first_imports.load(admin=admin)  # before the loop runs, which they would hold
        try:
            restart = _asyncio.run(
                _main(
                    foreground=True,
                    workspace_path=workspace_path,
                    workspace_name=workspace_name,
                    admin=admin,
                    metrics=metrics,
                )
            )
        except KeyboardInterrupt:
            return None
        if restart:
            restart_in_terminal(workspace_path, workspace_name=workspace_name, admin=admin, metrics=metrics)
        return None

    # Background mode — clear stale PID so wait_for_pid starts clean.
    remove_pid(workspace_path, PID_FILENAME)

    script = str(Path(__file__).parents[1] / "runtime" / "server_process.py")
    env = {**os.environ, ENV_WORKSPACE_PATH: str(workspace_path), ENV_WORKSPACE: workspace_name}
    if admin:
        env[ENV_ADMIN_UI] = "1"
    if metrics:
        env[ENV_METRICS] = "1"

    # Detached-process stderr belongs under <workspace>/logs/, not the workspace root,
    # so all diagnostic files live together under the logs folder.
    log_dir = workspace_log_dir(workspace_path)
    log_dir.mkdir(parents=True, exist_ok=True)
    stderr_log = log_dir / "stderr.log"
    spawn_detached([*uv_python_cmd(), script], env=env, stderr_log=stderr_log)

    child = wait_for_pid(workspace_path, PID_FILENAME, stderr_log=stderr_log)
    wait_until_up(config.http_port, child, stderr_log)
    return child


def wait_until_up(http_port: int, pid: int, stderr_log: Path, *, timeout: float = STARTING_CORE_WAIT_S) -> None:
    """Wait until a server just started answers on its control port, which it opens last, for as long as its process
    lives: the first start after an install or an upgrade compiles every library, which takes a slow machine a minute.

    Raises RuntimeError, with what the server said last, when its process ends first. One still starting after
    ``timeout`` is left to go on, with a warning."""
    deadline = time.monotonic() + timeout
    while not port_answers(http_port):
        if not is_running(pid):
            tail = stderr_tail(stderr_log)
            raise RuntimeError(f"The server ended while it was starting (PID {pid})."
                               + (f"\n\nRecent stderr:\n{tail}" if tail else ""))
        if time.monotonic() >= deadline:
            log.warning(f"⚠️ The server still isn't answering after {timeout:.0f} s: it is left to start", pid=pid,
                        http_port=http_port)
            return
        time.sleep(0.25)


def ports_to_open(config: Config, *, admin: bool) -> list[tuple[int, str]]:
    """The ports a start opens, each with what opens it."""
    ports = [(config.http_port, "the HTTP status API"), (config.effective_extension_port(), "the extension socket")]
    if admin:
        ports.append((config.admin_port, "the admin"))
    if feature_active(MANDATORY_CHANNEL_NAME) and config.gateway_builtin:
        ports.append((config.gateway_port, "the core's gateway"))
    return ports


def check_ports(config: Config, *, admin: bool) -> None:
    """Before a start: a port another program holds is named now, not found later as a part that failed to listen
    (issue 455)."""
    taken = [(port, what) for port, what in ports_to_open(config, admin=admin) if not port_free(port)]
    if taken:
        named = ", ".join(f"{port} ({what})" for port, what in taken)
        which = f"port {named} is" if len(taken) == 1 else f"ports {named} are"
        raise ValueError(
            f"The server can't start: {which} in use on this machine (another program listens there, or Windows "
            "reserves it). Stop that program, or give this workspace other ports in its config.json."
        )


def restart_in_terminal(workspace_path: Path, *, workspace_name: str, admin: bool, metrics: bool) -> None:
    """A terminal run's restart: the next server runs as this command's child, in this terminal (its output here,
    Ctrl-C reaching it). It ends with SERVICE_RESTART_EXIT_CODE when it restarts, and is started again; any other end
    ends this command. It starts with the flags the terminal run was started with, as a service's server does.

    ``sys.executable`` is the interpreter running ``hiro``, which has the core (a debugger attaches to it too).
    """
    script = str(Path(__file__).parents[1] / "runtime" / "server_process.py")
    env = {
        **os.environ,
        ENV_WORKSPACE_PATH: str(workspace_path),
        ENV_WORKSPACE: workspace_name,
        ENV_SERVICE_MANAGER: TERMINAL_MANAGER,
    }
    for name, on in ((ENV_ADMIN_UI, admin), (ENV_METRICS, metrics)):
        if on:
            env[name] = "1"
        else:
            env.pop(name, None)
    while True:
        child = subprocess.Popen([sys.executable, script], env=env)
        if _wait_through_ctrl_c(child) != SERVICE_RESTART_EXIT_CODE:
            return
        log.info("Restart — starting the server again in this terminal", workspace=workspace_name)


def _wait_through_ctrl_c(child: subprocess.Popen[bytes]) -> int:
    """Wait for the server; Ctrl-C reaches it too (one console) and it stops by itself. A second Ctrl-C ends it."""
    interrupted = False
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            if interrupted:
                kill_process(child.pid, include_tree=True)
            interrupted = True


# Once no work runs (or the core no longer answers), the parts' own stop: Hiro's memory saves, the databases closed. A
# core still there after this is stopped as a process.
PARTS_STOP_S = 60.0

# What a waiting stop is told while it waits: the live work still running (each a running-now entry)
OnWait = Callable[[list[dict[str, Any]]], None]


class ServerNotStopped(WorkspaceError):
    """The server couldn't be ended, or not confirmed to be the workspace's: it may still run. A ``WorkspaceError``,
    which every command already prints in words."""


def stop_server(workspace_path: Path, mode: str = "wait", *, on_wait: OnWait | None = None) -> tuple[bool, int | None]:
    """Stop the server for a workspace: ``wait`` lets its running work finish first (Ground B, phase 12: no limit of
    its own, the work's own limits end it), ``now`` cuts it.

    Returns ``(was_running, pid)``. Raises ServerNotStopped when the server couldn't be ended.
    """
    # read_running_pid verifies process identity, so a recycled PID (crashed server, PID reused by another process)
    # reports as not-running instead of falsely "stopped" — and we never try to kill a process that isn't ours.
    pid = read_running_pid(workspace_path, PID_FILENAME)
    if pid is None:
        remove_pid(workspace_path, PID_FILENAME)  # a stale one, if any
        return False, None

    config = load_config(workspace_path)
    if graceful_http_stop(config.http_port, pid, workspace_path, mode=mode, on_wait=on_wait):
        return True, pid

    stopped = stop_process(workspace_path, PID_FILENAME)
    if not stopped and read_running_pid(workspace_path, PID_FILENAME) is not None:
        # A fix: this answered "it wasn't running", and a teardown with purge went on to delete its folder
        log.warning("⚠️ The server couldn't be stopped: it is left running", pid=pid)
        raise ServerNotStopped(f"The server (PID {pid}) couldn't be stopped, and may still be running: try again.")
    return stopped, pid


def live_work(workspace_path: Path) -> list[dict[str, Any]] | None:
    """The live work running in the workspace's core now (Hiro's turns, the apps' asks), which a stop waits for; None
    when the core doesn't answer. The jobs are left out: they run again after the start."""
    import json
    import urllib.request

    from ..domain.workspace_server_client import control_headers
    from ..runtime.running_work import JOB

    config = load_config(workspace_path)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{config.http_port}/status",
                                     headers=control_headers(workspace_path))
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 — 127.0.0.1
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 — not answering is an answer here
        log.debug("The core's status wasn't read", http_port=config.http_port, error=str(exc))
        return None
    return [e for e in data.get("running_now") or [] if isinstance(e, dict) and e.get("kind") != JOB]


def graceful_http_stop(http_port: int, pid: int, workspace_path: Path, *, mode: str = "wait",
                       on_wait: OnWait | None = None) -> bool:
    """POST /_shutdown to the server and wait for the process to exit: while its live work runs (told through
    ``on_wait`` as it changes), then :data:`PARTS_STOP_S` for its parts. A fix (Ground B, phase 12): the process was
    killed 10 s after the ask, whatever ran, which cut AI reviews and Hiro's memory saves.

    Returns True if the process exited gracefully.
    Avoids Windows ``taskkill /F`` which bypasses signal handlers and
    orphans channel-plugin subprocesses.
    """
    import json
    import time
    import urllib.request

    from ..domain.workspace_server_client import control_headers

    try:
        url = f"http://127.0.0.1:{http_port}/_shutdown"
        # The control port's token; a terminal that can't read it falls back to stopping the process, as before
        headers = {**control_headers(workspace_path), "Content-Type": "application/json"}
        req = urllib.request.Request(url, method="POST", data=json.dumps({"mode": mode}).encode(), headers=headers)
        urllib.request.urlopen(req, timeout=5)
    except Exception as exc:
        log.debug("Graceful shutdown request failed — the caller falls back to stopping the process", http_port=http_port, error=str(exc))
        return False

    deadline: float | None = None
    told: list[str] = []
    while True:
        if not is_running(pid):
            remove_pid(workspace_path, PID_FILENAME)
            return True
        if deadline is None:
            live = live_work(workspace_path)
            if not live:  # nothing runs, or the port has closed: the parts stop now
                deadline = time.monotonic() + PARTS_STOP_S
            elif [str(e.get("id")) for e in live] != told:
                told = [str(e.get("id")) for e in live]
                if on_wait is not None:
                    on_wait(live)
        elif time.monotonic() > deadline:
            log.warning("⚠️ The core didn't end after its work: stopped as a process", pid=pid)
            return False
        time.sleep(0.5)


# ---------------------------------------------------------------------------
# Bootstrap helpers
# ---------------------------------------------------------------------------


def ensure_mandatory_devices_channel(workspace_path: Path, config: Config) -> None:
    """Create/update the mandatory ``devices`` channel config inside the workspace.

    Gated by the ``devices`` feature: when it is hidden (first public builds that
    rely only on the admin chat + WhatsApp), the devices channel is NOT seeded or
    enabled, so ExtensionManager never spawns it and no gateway connection is
    attempted. An already-seeded row is flipped to disabled so existing
    workspaces self-heal on the next restart; a fresh workspace gets no row at all.
    """
    existing = load_channel_config(workspace_path, MANDATORY_CHANNEL_NAME)
    if not feature_active(MANDATORY_CHANNEL_NAME):
        if existing is not None and existing.enabled:
            existing.enabled = False
            save_channel_config(workspace_path, existing)
        return
    uv_workspace = find_workspace_root()
    # Installed packages should use the installed hiro-channel-devices executable,
    # not a stale dev workspace recorded by an earlier source checkout.
    workspace_dir = str(uv_workspace) if uv_workspace else ""
    channel_cfg = ChannelConfig(
        name=MANDATORY_CHANNEL_NAME,
        enabled=True,
        command=existing.command if existing and existing.command else [f"hiro-channel-{MANDATORY_CHANNEL_NAME}"],
        config={
            **(existing.config if existing else {}),
            "gateway_url": config.gateway_connect_url(),
            "device_id": config.device_id,
            "master_key_path": str(master_key_path(workspace_path)),
            "ping_interval": (
                existing.config.get("ping_interval", DEFAULT_PING_INTERVAL_SECONDS)
                if existing
                else DEFAULT_PING_INTERVAL_SECONDS
            ),
        },
        workspace_dir=workspace_dir,
    )
    save_channel_config(workspace_path, channel_cfg)


def ensure_default_preferences(workspace_path: Path) -> None:
    """Materialize ``preferences.json`` when missing (``load_preferences`` persists defaults)."""
    from ..domain.preferences import load_preferences, preferences_file

    if preferences_file(workspace_path).exists():
        return

    load_preferences(workspace_path)


# ---------------------------------------------------------------------------
# Workspace resolution
# ---------------------------------------------------------------------------


def resolve_or_create(workspace: str | None) -> tuple[Any, WorkspaceRegistry, Path]:
    """Resolve a workspace entry, auto-creating ``'default'`` if none exist."""
    try:
        entry, registry = resolve_workspace(workspace, machine=True)
        return entry, registry, Path(entry.path)
    except WorkspaceError:
        if workspace is not None:
            raise
        entry, registry = create_workspace("default")
        return entry, registry, Path(entry.path)
