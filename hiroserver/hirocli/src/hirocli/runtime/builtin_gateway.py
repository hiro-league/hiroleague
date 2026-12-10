"""The core's own gateway (Hiro Gate relay) for device chat, run beside the server while Devices is on.

The gateway stays its own package and process (``hirogate``; the core already depends on it): this part only starts
``hirogate serve`` on 127.0.0.1 with this workspace's public key as its trust root, starts it again when it stops (the
core's one way for a part that stops: runtime/part_health.py), and stops it with the server. The devices channel
connects to it (``Config.gateway_connect_url``); devices reach it by the address they were given when they paired
(``Config.gateway_url``: on a LAN server its LAN name, through Caddy). A gateway run elsewhere is still possible:
``gateway_builtin: false`` and ``gateway_url`` set to it.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from typing import IO, TYPE_CHECKING, Any

from hiro_commons import logging_foundation
from hiro_commons.constants.network import DEFAULT_LOCALHOST
from hiro_commons.constants.storage import RUN_DIR
from hiro_commons.keys import public_key_to_b64
from hiro_commons.log import Logger
from hiro_commons.process import kill_process, read_running_pid, remove_pid, write_pid
from hiro_commons.process_job import ProcessJob

from hirocli.domain.features import feature_active
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.runtime.part_health import BACK_AFTER_S, RestartWaits, Restarts

if TYPE_CHECKING:
    from hirocli.runtime.server_context import ServerContext

log = Logger.get("GATEWAY")

PID_FILENAME = f"{RUN_DIR}/gateway.pid"
STATE_DIR = "gateway"  # the gateway's own state file (desktop connected, last sign-in error), in the workspace
PART = "gateway"  # its name in the status (part_health)


def gateway_command(ctx: ServerContext) -> list[str]:
    """``hirogate serve`` from the server's own environment, which has the gateway package (hirocli depends on it)."""
    return [
        sys.executable, "-m", "hirogateway.main", "serve",
        "--dir", str(ctx.workspace_path / STATE_DIR),
        "--desktop-pubkey", public_key_to_b64(ctx.desktop_private_key.public_key()),
        "--host", DEFAULT_LOCALHOST,
        "--port", str(ctx.config.gateway_port),
        "--log-dir", str(ctx.log_dir),
    ]


def _start(cmd: list[str], out: IO[str] | None) -> tuple[subprocess.Popen[bytes], ProcessJob]:
    """Start the gateway on its own (a new process group, no window), its output into `out` (or nowhere), and hold it
    in a job (Windows): ``sys.executable`` is a venv's launcher, and the real Python it starts would otherwise outlive
    a server that was killed."""
    target: Any = out if out is not None else subprocess.DEVNULL
    job = ProcessJob("the gateway")
    if sys.platform == "win32":
        proc = subprocess.Popen(
            cmd,
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW),
            close_fds=True,
            stdout=target,
            stderr=target,
        )
        job.hold(proc.pid)
        return proc, job
    proc = subprocess.Popen(cmd, start_new_session=True, close_fds=True, stdout=target, stderr=target)
    job.hold(proc.pid)  # its process group: ended whole, even once the launcher that leads it is gone
    return proc, job


# How often the core asks the gateway "are you there?" (its /health)
CHECK_EVERY_S = 20.0


def _answers(port: int) -> bool:
    """Whether the gateway answers its /health on the machine (blocking, a few seconds at most)."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://{DEFAULT_LOCALHOST}:{port}/health", timeout=10) as resp:  # noqa: S310
            return resp.status == 200
    except Exception as exc:  # noqa: BLE001 — no answer, whatever the reason
        log.debug("The gateway didn't answer its check", port=port, error=str(exc))
        return False


class BuiltinGateway:
    """Runs the core's gateway for as long as the server runs."""

    def __init__(self, ctx: ServerContext) -> None:
        self._ctx = ctx
        self._hung = False  # the last run was ended for answering no check (Ground B, phase 12)

    def wanted(self) -> bool:
        return feature_active("devices") and self._ctx.config.gateway_builtin

    async def run(self) -> None:
        if not self.wanted():
            log.debug("No built-in gateway: Devices is off, or the workspace uses a gateway run elsewhere")
            return
        self._stop_previous()
        restarts = Restarts()
        while not self._ctx.stop_event.is_set():
            started = time.monotonic()
            code = await self._run_once()
            if self._ctx.stop_event.is_set():
                return
            # Growing waits, the settings' (Michel, Dec 3, 2026). Past the restarts allowed it is down, the owner is
            # told, and it is tried at the longest wait for ever (Ground B, phase 6: it gave up, and phones' chat
            # stayed dead until Hiro restarted). The devices channel can't reach the gateway while it is down.
            waits = RestartWaits.of(self._channel_prefs())
            delay = restarts.after_stop(time.monotonic() - started, waits)
            if restarts.down(waits):
                if not self._ctx.part_health.is_down(PART):  # said once on the way in; each try after it is DEBUG
                    log.warning(f"⚠️ Gateway keeps stopping: down after {waits.allowed} restarts in a row; trying "
                                f"every {delay:.0f} s", exit_code=code)
                else:
                    log.debug(f"Gateway still down: trying again in {delay:.0f} s", exit_code=code)
                self._ctx.part_health.down(PART, restarts=restarts.in_a_row, allowed=waits.allowed, wait_s=delay,
                                           reason=f"it keeps stopping, tried every {delay:.0f} s", exit_code=code)
            else:
                reason = "it stopped answering" if self._hung else "it stopped on its own"
                log.warning(f"⚠️ Gateway stopped ({reason}); starting it again in {delay:.0f} s (restart "
                            f"{restarts.in_a_row} of {waits.allowed})", exit_code=code)
                self._ctx.part_health.restarting(PART, restarts=restarts.in_a_row, allowed=waits.allowed,
                                                 wait_s=delay, reason=reason, exit_code=code)
            try:
                await asyncio.wait_for(self._ctx.stop_event.wait(), timeout=delay)
                return
            except TimeoutError:
                pass

    def _channel_prefs(self) -> ChannelsPreferences:
        prefs = getattr(self._ctx, "preferences", None)
        return prefs.current.channels if prefs is not None else ChannelsPreferences()

    async def _run_once(self) -> int | None:
        """Start the gateway and wait until it ends or the server stops; returns its exit code (None: stopped by us)."""
        cmd = gateway_command(self._ctx)
        try:
            out: IO[str] | None = logging_foundation.child_log("gateway")
        except RuntimeError:  # the server's logging isn't set up (a test): the gateway's own file still has its lines
            out = None
        try:
            proc, job = _start(cmd, out)
        except Exception:
            log.error("❌ Could not start the gateway", exc_info=True)
            if out is not None:
                out.close()
            return None
        write_pid(self._ctx.workspace_path, PID_FILENAME, proc.pid)
        self._ctx.part_health.running(PART)
        log.info(
            f"✅ Gateway started on ws://{DEFAULT_LOCALHOST}:{self._ctx.config.gateway_port}",
            pid=proc.pid,
            devices_reach_it_at=self._ctx.config.gateway_url,
        )
        ended = asyncio.ensure_future(asyncio.to_thread(proc.wait))
        stopping = asyncio.ensure_future(self._ctx.stop_event.wait())
        self._hung = False
        try:
            started, last_answer, steady = time.monotonic(), time.monotonic(), False
            while True:
                done, _ = await asyncio.wait({ended, stopping}, timeout=CHECK_EVERY_S,
                                             return_when=asyncio.FIRST_COMPLETED)
                if done:
                    break
                now = time.monotonic()
                if not steady and now - started >= BACK_AFTER_S:
                    steady = True
                    self._ctx.part_health.steady(PART)  # it ran a while: when it was down, it is back, the owner told
                # Are you there? (Ground B, phase 12): a gateway whose loop is stuck answers no /health, though its
                # process runs; past the setting's time it is ended, and started again as one that stopped
                if await asyncio.to_thread(_answers, self._ctx.config.gateway_port):
                    last_answer = now
                elif now - last_answer >= self._channel_prefs().silent_after_s:
                    self._hung = True
                    log.warning(f"⚠️ Gateway answers no check for {now - last_answer:.0f} s — ended, to start again",
                                pid=proc.pid)
                    break
        finally:
            stopping.cancel()
            if not ended.done():
                self._stop(proc)
            job.terminate()  # the tree first (_stop), then anything of it left in its job
            if not ended.done():
                await asyncio.wait({ended}, timeout=5)
            remove_pid(self._ctx.workspace_path, PID_FILENAME)
            if out is not None:
                out.close()
        return proc.returncode if not self._ctx.stop_event.is_set() else None

    def _stop(self, proc: subprocess.Popen[bytes]) -> None:
        log.info("🛑 Stopping the gateway", pid=proc.pid)
        kill_process(proc.pid, include_tree=True)

    def _stop_previous(self) -> None:
        """A gateway left by a server that ended without stopping it would hold the port: stop it first."""
        # Only when its number and start time still match: a number reused since (a power cut) is left alone.
        pid = read_running_pid(self._ctx.workspace_path, PID_FILENAME)
        if pid is not None:
            log.info("Stopping a gateway left by the last run", pid=pid)
            kill_process(pid, include_tree=True)
        remove_pid(self._ctx.workspace_path, PID_FILENAME)
