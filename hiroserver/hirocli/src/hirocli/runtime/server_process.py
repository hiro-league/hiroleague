"""Entry point for the detached server process spawned by `hiro start`.

Runs the FastAPI HTTP server and the ExtensionManager concurrently inside a single
asyncio event loop.  Gateway connectivity is owned by the mandatory
`devices` channel plugin.

This module is a **composition root** — it creates a ServerContext, calls
factory functions owned by each subsystem, wires the components together,
and starts the event loop.  No business logic or provider maps live here.

Workspace path resolution:
  - Foreground mode: workspace_path is passed directly by tools/server.py.
  - Background mode: workspace_path is read from the HIRO_WORKSPACE_PATH env var
    set by tools/server.py before Popen.
"""

from __future__ import annotations

import asyncio
import os
import time
import signal
import sys
from contextlib import ExitStack
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from hiro_commons.process import remove_pid, spawn_detached, uv_python_cmd, write_pid

from hirocli.constants import (
    ENV_ADMIN_UI,
    ENV_METRICS,
    ENV_SECRETS_FILE,
    ENV_SERVICE_MANAGER,
    ENV_WORKSPACE,
    ENV_WORKSPACE_PATH,
    PID_FILENAME,
    SERVICE_RESTART_EXIT_CODE,
    TERMINAL_MANAGER,
)

if __name__ == "__main__" and os.environ.get(ENV_WORKSPACE_PATH):
    # The pid before the heavy imports below, a fix: the first start after an install or an upgrade compiles about
    # 2,700 modules for them, which took a slow Mac and a slow Windows 11 more than the 20 s `hiro start` waits for
    # the pid, so a start that was going well was reported as failed. `hiro start` then waits for the server itself
    # while this process lives (tools/server_control.py, wait_until_up). Here and not in a file of its own: the core
    # before an upgrade starts the new one by this file's path.
    write_pid(Path(os.environ[ENV_WORKSPACE_PATH]), PID_FILENAME)

import psutil
from hiro_commons import logging_foundation, tasks
from hiro_commons.env_file import EnvFileError, load_env_file
from hiro_commons.log import Logger
from hiro_commons.open_files import raise_open_files_limit
from hiro_commons.timestamps import utc_now

from hirocli.domain.config import (
    Config,
    State,
    change_state,
    load_config,
    load_state,
    mark_disconnected,
    resolve_log_dir,
    workspace_log_dir,
)
from hirocli.domain.preferences.models_channels import DEFAULT_CORE_STUCK_AFTER_MIN
from hirocli.runtime.loop_sentinel import LoopWatcher
from hirocli.runtime.part_health import BACK_AFTER_S, RestartWaits, Restarts
from hirocli.domain.control_token import new_token, remove_token
from hirocli.domain.workspace import service_group_reads
from hirocli.domain.crypto import load_or_create_master_key
from hirocli.domain.workspace_layout import drop_old_copies
from hirocli.domain.character import renew_shipped_hiro_photo, seed_default_characters
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain.db import db_path, ensure_db, kept_open
from hirocli.domain.events import DomainEventType, get_domain_event_bus
from hirocli.domain.features import feature_active
from hirocli.runtime import first_imports
from hirocli.services import log_store
from hirocli.runtime.communication_manager import CommunicationManager
from hirocli.runtime.emojis import EmojisIn
from hirocli.runtime.event_handler import EventHandler
from hirocli.runtime.extension_manager import ExtensionManager
from hirocli.runtime.http_server import app as http_app, run_http_server
from hirocli.runtime.infra_event_handlers import InfraEventHandlers
from hirocli.runtime.outbox import Outbox
from hirocli.runtime.resource_changes_from_extensions import ResourceChangesFromExtensions
from hirocli.runtime.request_handler import RequestHandler
from hirocli.runtime.resource_change_broadcaster import ResourceChangeBroadcaster
from hirocli.runtime.running_work import NOW, WAIT
from hirocli.runtime.resource_versioning import ResourceVersionStore
from hirocli.runtime.server_context import ServerContext
from hirocli.runtime.service_watch import watch_service_wrapper
from hirocli.services.metrics import MetricsCollector
from hirocli.tools import all_tools
from hirocli.tools.registry import RuntimeContext, ToolRegistry, port_policy_for
from hirocli.tools.server_control import ensure_mandatory_devices_channel

log = Logger.get("SERVER")
# When this process started (before the admin, which may hold work as a job at once): the runner counts as cut off
# only the jobs marked running before it
_PROCESS_STARTED = utc_now()


# ---------------------------------------------------------------------------
# Composition root
# ---------------------------------------------------------------------------


def _start_logging(workspace_path: Path, config: Config, foreground: bool) -> None:
    """The server's own daily file (server-<day>.jsonl) and every safety net, at the config's levels. Started before
    anything else reads the workspace: loading the preferences may convert them, and that conversion's summary line
    was lost when logging started after the context was built."""
    Logger.set_level(config.log_level)
    if config.module_log_levels:
        Logger.set_module_levels(config.module_log_levels)
    # A service has no one at its console: its output goes to a file nothing trims (the Mac's launchd log) or the
    # journal, so only a terminal run gets the colour console; the daily files hold every line (Ground B, phase 4)
    console = foreground and os.environ.get(ENV_SERVICE_MANAGER) in (None, "", TERMINAL_MANAGER)
    Logger.start(resolve_log_dir(workspace_path, config), name="server", service="core", console=console)


def _build_context(
    workspace_path: Path,
    workspace_name: str,
    stop_event: asyncio.Event,
    config: Config,
) -> ServerContext:
    """Load the keys and build the shared ServerContext (the preferences load in it)."""
    desktop_private_key = load_or_create_master_key(workspace_path)
    # The devices channel is told where the key is: a server started without `hiro start` (a self-restart into new
    # code) still gives it the key's place in credentials/, where the line above may just have moved it.
    ensure_mandatory_devices_channel(workspace_path, config)
    drop_old_copies(workspace_path)
    return ServerContext(
        workspace_path=workspace_path,
        workspace_name=workspace_name,
        config=config,
        stop_event=stop_event,
        desktop_private_key=desktop_private_key,
    )


def _wire_runtime(
    ctx: ServerContext,
) -> tuple[CommunicationManager, ResourceChangeBroadcaster, ExtensionManager]:
    """Build handlers, the ExtensionManager, and CommunicationManager.

    The agent graph (formerly the adapter pipeline + post-adapt hooks) is
    owned by ``AgentManager`` now; STT/vision services are constructed
    inside ``AgentManager.serve()`` so this wiring shrinks accordingly.
    """
    event_handler = EventHandler()
    resource_versions = ResourceVersionStore()
    request_handler = RequestHandler(ctx, resource_versions=resource_versions)

    from hirocli.runtime.request_methods import register_request_methods
    register_request_methods(request_handler)

    # The one extension manager: channel plugins and apps sign in on its socket and share the request dispatcher,
    # each kind limited to the methods open to it. On ctx so admin routes can drive live channel actions
    # (enable/disable, logout, reconnect) — same loop, so they await its coroutines directly.
    extension_manager = ExtensionManager(ctx, request_handler)
    ctx.extension_manager = extension_manager

    infra_handlers = InfraEventHandlers(ctx)
    infra_handlers.register_all(extension_manager)
    log.info("Registered special channel event handlers")
    # An extension's own resource.changed goes to the core's bus (unified communication, phase 3).
    ResourceChangesFromExtensions(ctx, extension_manager).register()

    comm_manager = CommunicationManager(
        ctx=ctx,
        sink=extension_manager,
        event_handler=event_handler,
        request_handler=request_handler,
    )
    # A person's emoji from a channel, and the ids a channel gave Hiro's messages
    EmojisIn(ctx, comm_manager.enqueue_outbound).register(event_handler, extension_manager)
    resource_change_broadcaster = ResourceChangeBroadcaster(
        ctx.workspace_path,
        comm_manager.enqueue_outbound,
        version_store=resource_versions,
        targeting=ctx.device_targeting,
    )
    resource_change_broadcaster.start()

    extension_manager.set_chat_handler(comm_manager.receive)
    # Only the send lines hand a person a message; the outbox sends again what waits (Ground B, phase 10). A channel
    # ready to send (signed in, or WhatsApp online again) makes its waiting messages due now.
    ctx.send_lines = comm_manager.send_lines
    ctx.outbox = Outbox(ctx.workspace_path, comm_manager.send_lines)
    extension_manager.on_channel_ready(ctx.outbox.signed_in)
    # InfraEventHandlers answers the devices channel (pairing, the allowed devices) through the manager.
    infra_handlers.set_extension_manager(extension_manager)
    infra_handlers.set_resource_change_broadcaster(resource_change_broadcaster)
    # The same sender tells the apps when their copies (family, AI and voice profiles) are stale (phase 4).
    resource_change_broadcaster.set_extension_manager(extension_manager)

    return comm_manager, resource_change_broadcaster, extension_manager


def _load_service_secrets() -> None:
    """Load the service's secrets file into the environment, where the service names one (Windows and Mac).

    On Linux systemd has already loaded it. A missing or unreadable file stops the start, as a missing
    ``EnvironmentFile=`` does under systemd: a server that runs without its keys looks fine and answers nothing.
    """
    path = os.environ.get(ENV_SECRETS_FILE, "").strip()
    if not path:
        return
    try:
        names = load_env_file(Path(path))
    except EnvFileError as exc:
        log.error("❌ The service's secrets file can't be read — the server stops", path=path, reason=str(exc))
        raise SystemExit(1) from exc
    from hirocli.runtime import service_secrets

    service_secrets.LOADED.update(names)  # kept from the channel plugins' environment
    log.info("🔑 Service secrets loaded", path=path, count=len(names), names=sorted(names))


# A service manager kills a core that hasn't ended this long after its stop signal (systemd's TimeoutStopSec, WinSW's
# stoptimeout, launchd's ExitTimeOut); the parts' own stop needs the reserve (Hiro's memory saves, the databases closed),
# so a signal from a service waits for the running work only the rest
SERVICE_STOP_LIMIT_S = 60.0
STOP_RESERVE_S = 25.0
# Of the reserve: the databases' close and the state file after the parts, and the parts' own stop after the memory saves
CLOSE_RESERVE_S = 5.0
PARTS_RESERVE_S = 10.0

# The order the server's parts stop in (Ground B, phase 12): Hiro and the chat first (no new turn), then the send
# lines, the runner and the background parts, then the channels, the gateway and the admin, the control port last (it
# answered the stop and says "stopping" until the end). A part not named here stops before the control port.
STOP_ORDER = ("Hiro", "knowledge", "reply sender", "scheduler", "AI background", "metrics", "site names",
              "extension socket", "gateway", "admin", "service watch", "control port")
PART_STOP_S = 10.0  # each part's own time to stop once cancelled; past it the next part stops all the same


def stop_order(names: Iterable[str]) -> list[str]:
    """The parts in the order they stop: STOP_ORDER's, any other before the control port. Pure."""
    known = [n for n in STOP_ORDER if n in names]
    others = [n for n in names if n not in STOP_ORDER]
    last = [n for n in known if n == STOP_ORDER[-1]]
    return [n for n in known if n not in last] + others + last


async def stop_parts(parts: dict[str, asyncio.Future[Any]], limit_s: float = PART_STOP_S,
                     total_s: float | None = None) -> list[str]:
    """Stop each part in turn, each within its own time (and all within ``total_s``, a service's rest); one that doesn't
    stop in time is left behind, named in a warning, and the next stops all the same. A fix (Ground B, phase 12): the
    server slept 1.5 s, then cancelled every part at once. Returns the parts that didn't stop in time."""
    loop = asyncio.get_running_loop()
    end = loop.time() + total_s if total_s is not None else None
    late: list[str] = []
    for name in stop_order(list(parts)):
        task = parts[name]
        if task.done():
            continue
        task.cancel()
        wait = limit_s if end is None else max(0.1, min(limit_s, end - loop.time()))
        done, _ = await asyncio.wait({task}, timeout=wait)
        if not done:
            late.append(name)
            log.warning(f"⚠️ A server part didn't stop within {wait:.0f} s: {name}", part=name)
    return late


def _ask_stop(ctx: ServerContext, mode: str, deadline: float | None, service: bool) -> None:
    """On the loop: a signal's stop; a service's first one sets when the whole stop must be over (``ctx.stop_by``)."""
    if service and ctx.stop_by is None:
        ctx.stop_by = ctx.loop.time() + SERVICE_STOP_LIMIT_S - CLOSE_RESERVE_S
    ctx.running_work.ask_stop(ctx.stop_event, mode, why="a stop signal", deadline_s=deadline)


def _left_s(ctx: ServerContext, keep_s: float = 0.0) -> float | None:
    """What is left of a service's stop, less ``keep_s`` for what comes after; None when nothing waits on the core."""
    if ctx.stop_by is None:
        return None
    return max(0.0, ctx.stop_by - ctx.loop.time() - keep_s)


def _register_signal_handlers(ctx: ServerContext) -> None:
    """Wire OS signals to a stop (Ground B, phase 12): the first waits for the running work (under a service, as long
    as the service waits for the core), and refuses new long work meanwhile; a second cuts it now."""
    service = bool(os.environ.get(ENV_SERVICE_MANAGER))

    def _on_signal(*_: object) -> None:
        mode = NOW if ctx.running_work.stopping else WAIT
        if mode == NOW:
            log.info("Shutdown signal received again — stopping now")
        elif ctx.running_work.live() and not service:
            log.info("Shutdown signal received — the running work finishes first; press Ctrl+C again to stop now")
        else:
            log.info("Shutdown signal received")
        deadline = SERVICE_STOP_LIMIT_S - STOP_RESERVE_S if service else None
        ctx.loop.call_soon_threadsafe(_ask_stop, ctx, mode, deadline, service)

    if sys.platform == "win32":
        signal.signal(signal.SIGBREAK, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _on_signal)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


STUCK_LOOP = "stuck loop"
# The exit status of a core ended for a stuck loop: a failure, so the service starts it again (not the restart's 75)
STUCK_EXIT_CODE = 70


class _Watcher(LoopWatcher):
    """The core's loop watcher, with its limit: the owner's setting once the context is built, twice as long for each
    end in a row for a stuck loop."""

    preferences: Any = None
    in_a_row = 0

    def limit_s(self) -> float:
        prefs = self.preferences.current if self.preferences is not None else None
        minutes = prefs.channels.core_stuck_after_min if prefs is not None else DEFAULT_CORE_STUCK_AFTER_MIN
        return minutes * 60.0 * 2 ** min(self.in_a_row, 6)


def _start_loop_watcher(workspace_path: Path) -> tuple[_Watcher, bool]:
    """Start the loop watcher on the running loop; also whether the core last ended for a stuck loop."""
    state = load_state(workspace_path)
    service = bool(os.environ.get(ENV_SERVICE_MANAGER))
    watcher = _Watcher(stuck_after_s=lambda: watcher.limit_s(),
                       on_stuck=lambda held, at: _stuck(workspace_path, service, held, at))
    watcher.in_a_row = state.stuck_in_a_row
    watcher.watch(asyncio.get_running_loop())
    watcher.start()
    return watcher, state.last_end == STUCK_LOOP


def _stuck(workspace_path: Path, service: bool, held: float, at: str) -> None:
    """The watcher's thread, the loop held past its limit: under a service, why is written and the program ends (the
    service starts it again); run by hand (a debugger, a terminal) it is left alone."""
    minutes = held / 60
    if not service:
        log.error(f"❌ The core's main loop answered nothing for {minutes:.0f} min — run by hand, it is left alone",
                  at=at, held_s=round(held))
        return
    log.error(f"❌ The core's main loop answered nothing for {minutes:.0f} min — the core ends, and its service starts "
              "it again", at=at, held_s=round(held))

    def mark(state: State) -> None:
        state.last_end = STUCK_LOOP
        state.stuck_in_a_row += 1

    try:
        change_state(workspace_path, [mark])
    except Exception:  # noqa: BLE001 — it ends all the same: the next start just can't say why
        log.error("❌ Why the core ended couldn't be written", exc_info=True)
    os._exit(STUCK_EXIT_CODE)  # each log handler writes every line as it comes: nothing waits to be flushed


def _after_stuck_end(ctx: ServerContext, part_notices: Any) -> None:
    """The start after an end for a stuck loop: said in the log, the owner told once for the row, and the reason
    cleared (the count stays, so the next limit is twice as long)."""
    state = load_state(ctx.workspace_path)
    log.warning(f"⚠️ The core was ended last time because its main loop answered nothing — started again "
                f"({state.stuck_in_a_row} time(s) in a row)", in_a_row=state.stuck_in_a_row)
    if state.stuck_in_a_row <= 1:
        part_notices.tell_core_restarted(state.stuck_in_a_row)

    def clear(s: State) -> None:
        s.last_end = ""

    ctx.state_file.change(clear)


def _clean_end(state: State) -> None:
    state.last_end = ""
    state.stuck_in_a_row = 0


async def _logged_part(name: str, part, ctx: ServerContext, again: Callable[[], Any] | None = None) -> None:
    """Run one part of the server (a coroutine, or the admin's task); a failure is logged with its traceback, and the
    other parts go on. A part given ``again`` (a fresh run of it) is started again by part health, as a channel is
    (Ground B, phase 12): after growing waits, down past the restarts allowed and still tried, the owner told, back once
    it has run a while. Without it, the part shows as stopped."""
    restarts = Restarts()
    while True:
        started = time.monotonic()
        steady = asyncio.get_running_loop().call_later(BACK_AFTER_S, ctx.part_health.steady, name)
        try:
            await part
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.error(f"❌ Server part stopped with an error: {name}", part=name, exc_info=True)
            if again is None or ctx.stop_event.is_set():
                ctx.part_health.stopped(name, reason="it ended with an error")
                return
        finally:
            steady.cancel()
        waits = RestartWaits.of(ctx.preferences.current.channels)
        wait = restarts.after_stop(time.monotonic() - started, waits)
        if restarts.down(waits):
            ctx.part_health.down(name, restarts=restarts.in_a_row, allowed=waits.allowed, wait_s=wait,
                                 reason=f"it keeps ending with an error, tried every {wait:.0f} s")
        else:
            ctx.part_health.restarting(name, restarts=restarts.in_a_row, allowed=waits.allowed, wait_s=wait,
                                       reason="it ended with an error")
        try:
            await asyncio.wait_for(ctx.stop_event.wait(), timeout=wait)
            return  # the server stops
        except TimeoutError:
            pass
        log.info(f"🔁 Server part started again: {name}", part=name, restart=restarts.in_a_row)
        ctx.part_health.running(name)
        part = again()


async def _knowledge_manager(ctx: ServerContext, credential_store: Any) -> Any:
    """The knowledge stack (a KnowledgeManager), built off the loop, and only while the knowledge feature is shown in
    the feature ledger (domain/features.py); None when hidden. A fix: it was built on the loop at every start, hidden
    or not (13 to 23 s on a slow Windows 11), and the rest of the start waited behind it."""
    if not feature_active("knowledge"):
        log.info("Knowledge is hidden (the feature ledger): its stack isn't built")
        return None
    from hirocli.runtime.knowledge_manager import KnowledgeManager

    return await asyncio.to_thread(KnowledgeManager, ctx, credential_store=credential_store)


def _register_knowledge_jobs(scheduler: Any, knowledge_manager: Any) -> None:
    """Knowledge's two parts on the job table: an import held as a job while it runs, resumed when a stop cut it off;
    a local model's download the owner asked for. Both safe to run again: an import skips the files already ready, a
    download keeps its cache.

    A fix (the lab, Ground B): with knowledge hidden there is no stack (None), and registering its handlers crashed
    every start. Hidden, nothing is registered: a knowledge job already on the table stays there (the runner's one
    "no part answers" warning) and goes on when knowledge is shown again, so an import a stop cut off isn't lost."""
    if knowledge_manager is None:
        return
    from hirocli.runtime.scheduler import KEPT
    from hirocli.services.knowledge import service as knowledge_service

    scheduler.register(knowledge_service.IMPORT_PART, knowledge_manager.run_import, label="Knowledge imports",
                       allowed=3, ending=KEPT, tell_owner=True, may_run_again=True,
                       describe=knowledge_service.import_details)
    scheduler.register(knowledge_service.DOWNLOAD_PART, knowledge_manager.run_download, label="Model downloads",
                       allowed=3, ending=KEPT, tell_owner=True, may_run_again=True,
                       describe=knowledge_service.download_details)


async def _main(
    foreground: bool = False,
    workspace_path: Path | None = None,
    workspace_name: str | None = None,
    admin: bool = False,
    metrics: bool = False,
) -> bool:
    """Run the server until it stops. True when a terminal run (foreground, no service manager) asked to restart: its
    command then starts the next server in the same terminal."""
    if workspace_path is None:
        ws_str = os.environ.get(ENV_WORKSPACE_PATH)
        if not ws_str:
            raise RuntimeError(
                "HIRO_WORKSPACE_PATH environment variable is not set. "
                "The server process must be started via 'hiro start'."
            )
        workspace_path = Path(ws_str)
    if workspace_name is None:
        workspace_name = os.environ.get(ENV_WORKSPACE) or workspace_path.name

    # The pid first, before any settings are read (a fix, Ground B): a command's save between this core reading them
    # and its pid was written to the file only, and this core's next save wrote it away. The one writer
    # (preferences_runtime) hands a save to a core whose pid it sees, waiting for its port.
    write_pid(workspace_path, PID_FILENAME)
    # Every call in this process acts on this workspace; a call for another is refused (Ground B, phase 12)
    from hirocli.domain.workspace import serve_only

    serve_only(workspace_path)
    # The loop watcher, from the core's first moment (Ground B, phase 12): it names stalls, sends systemd its heartbeat,
    # and once the core is ready ends a core whose loop is stuck past its limit (under a service only)
    watcher, was_stuck = _start_loop_watcher(workspace_path)
    # --- Logging first, then the context (which loads, and may convert, the preferences) ---
    config = load_config(workspace_path)
    _start_logging(workspace_path, config, foreground)
    # Ground B, phase 14: a Mac's 256 open files ran out under load; the plugins started below inherit the new limit
    raise_open_files_limit()
    stop_event = asyncio.Event()
    ctx = _build_context(workspace_path, workspace_name, stop_event, config)
    watcher.preferences = ctx.preferences  # its limit is the owner's setting from now on
    # No part runs yet: what a server that crashed left in the status goes.
    ctx.part_health.clear()

    # Bind the process-wide DomainEventBus to this loop *before* any subsystem
    # subscribes or any worker thread can publish. From here on, domain
    # mutations from admin worker threads / CLI sync code are safely
    # trampolined onto the runtime loop.
    get_domain_event_bus().attach_loop(ctx.loop)

    # This loop's errors nobody could catch (a task that failed and was never awaited) land in the server's file too.
    logging_foundation.watch_loop()
    # The lines the apps (and the device app) send are kept in the same folder (logs.send; services/log_store.py)
    log_store.start(ctx.log_dir)
    # The family's words in the logs, and the folder's size, as the owner set them (Preferences › General › Logs)
    from hirocli.runtime.log_keeping import LogKeeping

    LogKeeping(ctx).start()

    log.info("🚀 Hiro Server starting...", workspace=workspace_name, foreground=foreground, admin=admin,
             process_age_s=round(time.time() - psutil.Process().create_time(), 1))
    # Before anything reads a provider key: they come from the environment when the keyring is off (a service).
    _load_service_secrets()
    # The AI calls' traces, to the owner's LangSmith when they turned it on; its key is among the secrets just loaded
    from hirocli.runtime.ai_traces import AiTraces

    await AiTraces(ctx).start()
    log.info(
        f"✅ Loaded workspace '{workspace_name}' config",
        http_port=ctx.config.http_port,
        extension_port=ctx.config.effective_extension_port(),
        admin_port=ctx.config.admin_port,
        gateway_url=ctx.config.gateway_url,
        gateway_builtin=ctx.config.gateway_builtin,
        gateway_port=ctx.config.gateway_port,
        log_dir=str(ctx.log_dir),
    )

    # The control port's token for this start, beside the pid file: what can't read the workspace can't call the port
    http_app.state.control_token = new_token(workspace_path, group_reads=service_group_reads())
    ensure_db(workspace_path)
    # Characters must exist before data.db seeds the default channel (FK by id string).
    seed_default_characters(workspace_path)
    renew_shipped_hiro_photo(workspace_path)
    ensure_data_db(workspace_path)
    # One connection to each stays open until the stop, so no call's close is the last one (db.kept_open)
    databases = ExitStack()
    await asyncio.to_thread(databases.enter_context, kept_open(db_path(workspace_path), data_db_path(workspace_path)))
    # Apps' LAN names: claimed by extensions, published (mDNS) and proxied (Caddy) by the core. A fix: started as soon
    # as the data store is there, so the front door serves the core's names within seconds; it came after the
    # knowledge stack and the agent, and a slow Windows 11 install gave up waiting for it (64 s against 60 s).
    from hirocli.runtime.site_names import SiteNames

    ctx.site_names = SiteNames(ctx)
    site_names_task = asyncio.create_task(ctx.site_names.run(), name="site_names")
    # An app the owner switched off starts with the machine all the same (the system's setting): stopped again here
    from hirocli.services import app_switch

    tasks.keep(asyncio.to_thread(app_switch.keep_off, workspace_path), name="apps-keep-off")

    # --- Launch the admin UI as early as possible ---
    # Once `ctx` is built (line above) and both DBs exist, the admin UI has
    # everything it needs: ctx.workspace_path / ctx.config.admin_port /
    # ctx.stop_event / ctx.preferences (set in ServerContext.__post_init__) and
    # the file-backed registries the disk-reading admin pages query.
    # Routes that need late-bound state (knowledge_manager, memory_service,
    # metrics_collector, main HTTP) are already defensive and fall back to
    # on-demand construction or return a `not available` payload that the UI
    # surfaces via the readiness banner.
    # This shaves ~9 s off the "admin port bound" moment because the rest of
    # _main below (AgentManager, etc.) runs after this point.
    admin_task: asyncio.Task[None] | None = None
    if admin:
        from hirocli.admin.run import run_admin_ui_logged

        admin_task = asyncio.create_task(
            run_admin_ui_logged(ctx), name="admin_ui"
        )
        if foreground and os.environ.get(ENV_SERVICE_MANAGER) in (None, "", TERMINAL_MANAGER):
            # A terminal run says where its admin is, as a background start does (issue 448); a service has no one to
            # tell.
            tasks.keep(_announce_admin(ctx), name="announce_admin")

    from hirocli.domain.credential_store import CredentialStore
    from hirocli.domain.workspace import close_core_folders, ensure_workspace_mark, workspace_id_for_path

    close_core_folders(workspace_path)  # Linux and the Mac: 0700, so no other account reads the family's files
    wid = workspace_id_for_path(workspace_path)
    if wid is not None:
        ensure_workspace_mark(workspace_path, wid)  # so this workspace's own purge can delete its folder
    cred_store = CredentialStore(workspace_path, wid) if wid is not None else None
    knowledge_manager = await _knowledge_manager(ctx, cred_store)

    # --- HTTP app state (tools registered after CommunicationManager exists — see below).
    http_app.state.ctx = ctx

    # --- Metrics ---
    effective_metrics = ctx.config.metrics_enabled or metrics or os.environ.get(ENV_METRICS) == "1"
    metrics_collector = MetricsCollector(
        enabled=effective_metrics,
        interval=ctx.config.metrics_interval,
        history_size=ctx.config.metrics_history_size,
    )
    http_app.state.metrics_collector = metrics_collector
    log.info("Metrics collector configured", enabled=effective_metrics, interval=ctx.config.metrics_interval)

    # --- Wire communication + channel stacks ---
    comm_manager, resource_change_broadcaster, extension_manager = _wire_runtime(ctx)
    http_app.state.channel_info_provider = extension_manager.get_channel_info
    metrics_collector.set_child_pid_provider(extension_manager.get_child_processes)

    # The registry serves the control port's /invoke: its check point keeps cli-only tools and a named writer off it,
    # and every tool in this core's own workspace (a fix, Ground B: a tool fell back to the registry's default)
    tool_registry = ToolRegistry(
        policy=port_policy_for(wid),
        runtime=RuntimeContext(comm_manager=comm_manager, loop=ctx.loop),
    )
    tool_registry.register_all(all_tools())
    http_app.state.tool_registry = tool_registry
    ctx.tool_registry = tool_registry
    log.info(f"✅ Loaded Tool Definitions: ({len(tool_registry.names())})")

    # --- Wire agent ---
    from hirocli.runtime.agent_manager import MEMORY_STOP_WAIT_S, AgentManager

    # Phase 7b step 5: no TTS service to load — voice replies use voice profiles (services/voice).
    agent_manager = AgentManager(
        ctx,
        comm_manager,
        tool_registry=tool_registry,
    )
    # Bind the runner so InboundPipeline can dispatch ``message`` payloads
    # straight into the graph runner without going through a queue.
    comm_manager.attach_agent_manager(agent_manager)
    ctx.agent_manager = agent_manager

    # --- The scheduler, and the parts it wakes (Hiro Row 1 - Mind A) ---
    from hirocli.domain import held_events, mind_events
    from hirocli.domain.reminders import KEEPER
    from hirocli.runtime.delivery import Delivery
    from hirocli.runtime.event_hub import DELIVERY
    from hirocli.runtime.permission_gate import limits_changed
    from hirocli.runtime.scheduler import NEVER, Scheduler
    from hirocli.services.reminders.keeper import ReminderKeeper

    # Delivery: the hub's route for what Hiro starts (a due reminder, a check-in), after the gate
    comm_manager.hub.route(DELIVERY, Delivery(ctx, comm_manager.enqueue_outbound).deliver)
    # A part that goes down, and comes back, is told to the owner through the hub and delivery (Ground B, phase 6)
    from hirocli.runtime.part_notices import PartNotices

    part_notices = PartNotices(workspace_path, comm_manager.hub)
    if was_stuck:  # ended for a stuck loop last time: said in the log; the owner is told once for the row
        _after_stuck_end(ctx, part_notices)
    ctx.part_health.on_turn(part_notices.tell)
    ctx.channel_links.on_turn(part_notices.tell_link)
    # An AI profile close to its daily limit (Hiro's chat): the owner is told before the limit is used
    get_domain_event_bus().subscribe(DomainEventType.AI_LIMIT_CLOSE, part_notices.limit_close)
    scheduler = Scheduler(workspace_path, stop_event, started=_PROCESS_STARTED, running_work=ctx.running_work)
    # A job of a part that asked for it, with no tries left, is told to the owner the same way (Ground B, phase 10)
    scheduler.on_gave_up(part_notices.job_gave_up)
    reminder_keeper = ReminderKeeper(workspace_path, comm_manager.hub)
    # Never given up: a reminder or a look that keeps failing is still tried, and the owner is told once
    scheduler.register(KEEPER, reminder_keeper.run_job, label="Reminders", ending=NEVER, tell_owner=True,
                       describe=mind_events.reminder_job_details(workspace_path))
    # Reminders switched back on by the owner plan their wake-ups again (Settings → Features)
    ctx.preference_reactor.on_change("features", reminder_keeper.features_changed, key="reminders-switch")
    # The gate's review of what it holds, at the end of each wait, and at once when the limits change
    scheduler.register(held_events.GATE, comm_manager.hub.run_review, label="Hiro's limits", ending=NEVER,
                       tell_owner=True, describe=mind_events.gate_job_details(workspace_path))
    ctx.preference_reactor.on_change("limits", limits_changed, key="gate-review")
    # A conversation's memory save: a window that fails 3 times is skipped, so its later windows are remembered
    from hirocli.runtime.scheduler import SKIP
    from hirocli.services.memory import memory_saves

    scheduler.register(memory_saves.PART, agent_manager.memory_saves.run, label="Memory", allowed=memory_saves.ALLOWED,
                       ending=SKIP, describe=memory_saves.describe(workspace_path))
    # Memory extraction (Hiro Row 1 - Mind B): exchanges whose AI call fails 3 times are passed over, so the
    # conversation's later ones are read; its daily sweep removes the short-term items that are over
    from hirocli.services.memory import extraction_jobs

    scheduler.register(extraction_jobs.PART, agent_manager.memory_extractions.run, label="Memory extraction",
                       allowed=extraction_jobs.ALLOWED, ending=SKIP, describe=extraction_jobs.describe(workspace_path))
    await asyncio.to_thread(extraction_jobs.plan_sweep, workspace_path)
    # Initiation (Hiro Row 1 - Mind B): one repeating wake per person, where Hiro decides whether to write first.
    # Never given up: a wake that keeps failing is still tried at its frequency, and the owner is told once. The
    # wakes are planned again when the owner switches the feature or changes the frequency
    from hirocli.services.initiation import wakes as initiation_wakes

    initiation = initiation_wakes.Initiation(workspace_path, comm_manager.hub, comm_manager.hub.gate,
                                             agent_manager._current_preferences,
                                             agent_manager.initiation_turn)
    scheduler.register(initiation_wakes.PART, initiation.run_job, label="Initiation", ending=NEVER, tell_owner=True,
                       describe=initiation_wakes.describe(workspace_path))
    ctx.preference_reactor.on_change("features", initiation.changed, key="initiation-switch")
    ctx.preference_reactor.on_change("initiation.wake_every_min", initiation.changed, key="initiation-frequency")
    # The owner switched a person on or off for Hiro's first messages, or the family list changed
    get_domain_event_bus().subscribe(DomainEventType.PEOPLE_CHANGED, initiation.people_changed)
    # A skill the owner switches off (Settings → Skills and tools) while Hiro uses it stops at once, one switched off while the core
    # was down too
    from hirocli.services.skills import uses as skill_uses_now

    ctx.preference_reactor.on_change("chat.skills_off", skill_uses_now.switched, key="skills-switch")
    await initiation.catch_up()
    await skill_uses_now.switched(workspace_path, {})
    await initiation.prepare()
    # An app's upgrade, held as a job while it runs: one a stop cut off is finished (or put back) by its handler; one
    # that couldn't go back is kept failed and the owner told. Going back is safe to repeat: the owner may run it again
    from functools import partial

    from hirocli.runtime.scheduler import KEPT
    from hirocli.services import app_upgrade

    scheduler.register(app_upgrade.PART, partial(app_upgrade.run_job, workspace_path), label="App upgrades",
                       allowed=3, ending=KEPT, tell_owner=True, may_run_again=True,
                       describe=app_upgrade.describe(workspace_path))
    # The notice of what Hiro missed: a conversation's misses gathered a few seconds, then one notice, by its own id
    from hirocli.runtime import missed_messages

    scheduler.register(missed_messages.PART, agent_manager.missed.run_job, label="Missed messages", allowed=5,
                       ending=KEPT, describe=missed_messages.describe)
    _register_knowledge_jobs(scheduler, knowledge_manager)
    # The outbox: one job per channel sends again what waits for it; it never gives up while a message waits, and a
    # round is safe to run again (each place is taken once). Before any send line opens, the messages a stop left
    # handed over are settled.
    from hirocli.runtime import outbox

    scheduler.register(outbox.PART, ctx.outbox.run_job, label="Outbox", ending=NEVER, tell_owner=True,
                       may_run_again=True, describe=outbox.describe(workspace_path))
    await outbox.settle_at_start(workspace_path)
    await reminder_keeper.prepare()
    # The gate's wake-up set again from what it holds, so a held message is never left with no review
    try:
        await asyncio.to_thread(held_events.plan_review, workspace_path)
    except Exception:  # the server starts all the same: the next change to the list sets it again
        log.error("❌ Gate: the review of what it holds couldn't be planned at start", exc_info=True)
    ctx.scheduler = scheduler

    _register_signal_handlers(ctx)

    log.info(
        "Server ready — launching components",
        workspace=str(workspace_path),
        http=f"http://{ctx.config.http_host}:{ctx.config.http_port}/status",
        extension_ws=f"ws://{ctx.config.extension_host}:{ctx.config.effective_extension_port()}",
        device_id=ctx.config.device_id,
    )

    # --- Launch all coroutines ---
    # Admin UI was started earlier (see the `admin_task` block above) so it can
    # bind admin_port before TTS / AgentManager / metrics startup. We include
    # the existing admin_task in the gather list so cancellation propagates on
    # shutdown.
    from hirocli.services.ai_ask.background import run_ai_background

    from hirocli.runtime.builtin_gateway import BuiltinGateway

    # Each part by the name the status shows it under, when it stops with an error. The ones that can simply run again
    # (no state of their own kept across a run) are started again by part health when they end with an error (AGAIN).
    coros: list[tuple[str, Any]] = [
        ("control port", run_http_server(ctx)),
        # Device chat's relay, beside the server while Devices is on; the devices channel connects to it.
        ("gateway", BuiltinGateway(ctx).run()),
        ("extension socket", extension_manager.run()),
        ("site names", site_names_task),
        ("reply sender", comm_manager.serve()),
        ("Hiro", agent_manager.serve()),
        ("metrics", metrics_collector.run()),
        # Phase 7a Part B: idle local models unloaded, plan sign-ins tidied, plan tools updated weekly.
        ("AI background", run_ai_background(ctx)),
        # Hiro Row 1 - Mind A: the one timer; wakes the reminder keeper (next looks, reminders brought up) and the
        # gate's review
        ("scheduler", scheduler.run()),
        ("channel connections", ctx.channel_links.watch(stop_event)),
    ]
    if knowledge_manager is not None:
        coros.append(("knowledge", knowledge_manager.serve()))
    if admin_task is not None:
        coros.append(("admin", admin_task))
    if os.environ.get(ENV_SERVICE_MANAGER) == "winsw":
        # WinSW doesn't take its children with it: the server stops itself when its WinSW is gone (service_watch).
        coros.append(("service watch", watch_service_wrapper(stop_event)))

    # Each part's failure is logged when it happens, with its traceback: gather's return_exceptions alone kept it
    # until the end, and the cancel at shutdown dropped it unread.
    again: dict[str, Callable[[], Any]] = {
        "metrics": metrics_collector.run,
        "AI background": lambda: run_ai_background(ctx),
        "scheduler": scheduler.run,
        "channel connections": lambda: ctx.channel_links.watch(stop_event),
    }
    parts = {name: asyncio.ensure_future(_logged_part(name, c, ctx, again.get(name))) for name, c in coros}

    ctx.ready = True
    watcher.ready()
    await stop_event.wait()
    # Hiro's memory saves in progress get their time before the parts stop; under a service, only what its stop leaves
    memory_s = MEMORY_STOP_WAIT_S + 5
    if (left := _left_s(ctx, PARTS_RESERVE_S)) is not None:
        memory_s = min(memory_s, left)
    await agent_manager.wait_stopped(memory_s)
    try:
        # Each part in turn, the control port last (it answered the stop and says "stopping" until then)
        await stop_parts(parts, total_s=_left_s(ctx))
        log.debug("Server parts stopped")
    finally:
        resource_change_broadcaster.close()
        if ctx.knowledge_manager is not None:
            await ctx.knowledge_manager.close()
        ctx.preference_reactor.close()
        get_domain_event_bus().detach_loop()
        log_store.stop()
        # No part runs any more (a restart under a service manager exits below)
        ctx.part_health.clear()
        ctx.channel_links.stopping()
        # The state file has it before the server exits, and nothing writes it meanwhile (mark_disconnected below)
        await ctx.state_file.saved()
        # Last: each database's log is written back into it and removed, off the loop
        await asyncio.to_thread(databases.close)

    # A clean end: the next stuck loop starts the row again
    change_state(workspace_path, [_clean_end])

    restart_in_terminal = False
    if ctx.restart_requested:
        _exit_for_service_restart(workspace_path)
        if foreground:
            # A restart keeps the way the server was started: a terminal run comes back in its terminal (Michel,
            # Nov 27), not as a hidden background successor.
            log.info("Restart requested — this terminal starts a fresh server")
            restart_in_terminal = True
        else:
            log.info("Restart requested — spawning new server process")
            _spawn_server(workspace_path, admin=ctx.restart_admin)

    mark_disconnected(workspace_path)
    remove_token(workspace_path, http_app.state.control_token)
    serve_only(None)  # a terminal run's next server, in this process, sets it again
    watcher.stop()
    log.info("hiro server exited")
    return restart_in_terminal


async def _announce_admin(ctx: ServerContext) -> None:
    """Print the "Hiro is running" panel once the admin answers (up to a minute), above the logs that follow."""
    from rich.console import Console

    from hirocli.admin_address import lan_url, print_ready_panel
    from hirocli.tools.server_control import admin_ui_ready

    port = ctx.config.admin_port
    deadline = asyncio.get_running_loop().time() + 60.0
    while not ctx.stop_event.is_set():
        if await asyncio.to_thread(admin_ui_ready, port):
            print_ready_panel(Console(), port, lan_url(ctx.config.site_domain()))
            return
        if asyncio.get_running_loop().time() > deadline:
            log.warning("⚠️ The admin didn't answer within a minute: its address isn't shown", admin_port=port)
            return
        await asyncio.sleep(0.5)


def _exit_for_service_restart(workspace_path: Path) -> None:
    """Under a service manager, end with the status it restarts on; elsewhere, return (the caller spawns a successor).

    A detached successor is held by no service manager, and systemd and WinSW would kill it with this process's
    service. systemd restarts on 75 (RestartForceExitStatus=); WinSW and launchd restart on any exit but 0.
    """
    manager = os.environ.get(ENV_SERVICE_MANAGER)
    if not manager:
        return
    mark_disconnected(workspace_path)
    log.info(
        "Restart requested — exiting so the service manager starts a fresh server",
        manager=manager,
        exit_code=SERVICE_RESTART_EXIT_CODE,
    )
    raise SystemExit(SERVICE_RESTART_EXIT_CODE)


def _spawn_server(workspace_path: Path, admin: bool = False) -> None:
    """Spawn a new detached server process (used for self-restart).

    Uses spawn_detached from hiro_commons; the new child writes its own PID
    via write_pid() at startup, so we don't write it here.
    """
    script = str(Path(__file__))
    env = {**os.environ, ENV_WORKSPACE_PATH: str(workspace_path)}
    if admin:
        env[ENV_ADMIN_UI] = "1"
    elif ENV_ADMIN_UI in env:
        del env[ENV_ADMIN_UI]

    remove_pid(workspace_path, PID_FILENAME)

    # Keep the detached-process stderr log inside <workspace>/logs/ rather than the
    # workspace root, so all diagnostic files live together under the logs folder.
    log_dir = workspace_log_dir(workspace_path)
    log_dir.mkdir(parents=True, exist_ok=True)
    stderr_log = log_dir / "stderr.log"
    spawn_detached([*uv_python_cmd(), script], env=env, stderr_log=stderr_log)
    log.info("New server process spawning (child will write its own PID)")


if __name__ == "__main__":
    _admin = os.environ.get(ENV_ADMIN_UI) == "1"
    _metrics = os.environ.get(ENV_METRICS) == "1"
    _ws_name = os.environ.get(ENV_WORKSPACE) or None
    # A terminal run's next server shows its output in the terminal, as the first one did.
    _foreground = os.environ.get(ENV_SERVICE_MANAGER) == TERMINAL_MANAGER
    first_imports.load(admin=_admin)  # before the loop runs, which they would hold
    asyncio.run(_main(foreground=_foreground, workspace_name=_ws_name, admin=_admin, metrics=_metrics))
