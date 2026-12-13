"""FastAPI HTTP server for Hiro.

Runs concurrently with the WS client inside the same asyncio event loop.
Endpoints:
  GET  /status             — server and WS connection status
  GET  /channels           — connected channel plugin names and info
  GET  /tools              — list all registered tools and their schemas
  POST /invoke             — execute a tool by name (``invoke_async``; async tools supported)
  PUT  /packages           — keep a package's wheels for an install (answers its id); the CLI's way to hand the core
                             files its account may not read (domain/packages.py)
  GET  /characters         — list character profiles (id, name, description, has_photo) for Flutter
  GET  /characters/{id}/profile — single character profile + updated_at cache hint
  GET  /characters/{id}/photo   — character image (or packaged default when no upload)
  GET  /metrics            — latest metrics snapshot (if enabled)
  GET  /metrics/history    — historical snapshots for the last N minutes
  GET  /metrics/status     — collector config and state
  POST /metrics/configure  — runtime toggle and tuning
  POST /_shutdown          — trigger graceful server shutdown
  POST /_restart           — trigger graceful restart (shutdown + respawn)

Every request carries this start's control token (``Authorization: Bearer``, ``domain/control_token.py``): what can't
read the workspace folder is refused. A tool runs here only when it is on the ``http`` surface, and no caller names a
message's writer (``tools/registry.py``'s ``port_policy``).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from hiro_commons.log import Logger
from hiro_commons.process import is_running, read_pid
from pydantic import BaseModel

from ..domain import callers, control_token
from .running_work import WAIT
from ..domain.config import load_state
from ..domain.workspace_server_client import error_name, is_expected
from ..domain.character import (
    list_public_character_summaries,
    public_character_profile,
    resolve_character_photo_file_for_http,
)
from ..constants import APP_NAME, PID_FILENAME
from ..tools.registry import ToolAsyncOnlyError, ToolExecutionError, ToolNotFoundError, ToolRefusedHere
from .asgi import ShutdownCancellationGuard

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("HTTP")


def require_control_token(request: Request) -> None:
    """Every route: the caller shows this start's control token, or is refused (an app on the machine, another
    account, a web page that reached 127.0.0.1)."""
    expected = request.app.state.control_token
    if not control_token.matches(expected or "", request.headers.get(control_token.AUTH_HEADER)):
        log.warning("⚠️ A call to the control port without its token was refused", path=request.url.path)
        raise HTTPException(
            status_code=401,
            detail="Hiro's control port needs its token: use the `hiro` command, as the account that runs Hiro.",
        )


app = FastAPI(title=APP_NAME, version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None,
              dependencies=[Depends(require_control_token)])

# Defaults — overwritten by server_process.py before the server starts.
# ctx holds the ServerContext; tool_registry, channel_info_provider, and
# metrics_collector are runtime services wired separately; control_token is this start's (None refuses every call).
app.state.ctx = None
app.state.control_token = None
app.state.tool_registry = None
app.state.channel_info_provider = None
app.state.metrics_collector = None


def _ctx(request: Request) -> ServerContext:
    """Retrieve the ServerContext from app state (convenience for endpoints)."""
    ctx = request.app.state.ctx
    assert ctx is not None, "ServerContext not initialised"
    return ctx


def request_shutdown(mode: str = WAIT, *, why: str = "asked") -> None:
    """Ask the core to stop (Ground B, phase 12): with ``wait`` the live work finishes first and new long work is
    refused meanwhile; ``now`` cuts it. A short delay first, so the answer to the ask flushes."""
    ctx = app.state.ctx
    if ctx is not None:
        ctx.loop.call_soon_threadsafe(
            lambda: ctx.loop.call_later(0.5, lambda: ctx.running_work.ask_stop(ctx.stop_event, mode, why=why)))


def request_restart(admin: bool = False, mode: str = WAIT, *, why: str = "a restart") -> None:
    """Trigger restart: graceful shutdown + respawn on exit."""
    ctx = app.state.ctx
    if ctx is not None:
        ctx.restart_requested = True
        ctx.restart_admin = admin
    request_shutdown(mode, why=why)


@app.get("/status")
async def get_status(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    state = load_state(ctx.workspace_path)
    pid = read_pid(ctx.workspace_path, PID_FILENAME)
    return JSONResponse(
        {
            "running": is_running(pid),
            "pid": pid,
            "ws_connected": state.ws_connected,
            "last_connected": state.last_connected,
            "gateway_url": state.gateway_url,
            # Each part that can stop on its own, and its health (runtime/part_health.py)
            "parts": ctx.part_health.snapshot(),
            # Ground B, phase 12: started (every part launched), stopping, and the work running now (a stop waits for
            # the live work; the jobs are listed, and run again after the start)
            "ready": ctx.ready and not ctx.running_work.stopping,
            "stopping": ctx.running_work.stopping,
            "running_now": [e.to_dict() for e in ctx.running_work.entries()],
        }
    )


@app.get("/channels")
async def get_channels(request: Request) -> JSONResponse:
    provider = request.app.state.channel_info_provider
    channels = provider() if provider else []
    return JSONResponse({"channels": channels})


@app.get("/tools")
async def get_tools(request: Request) -> JSONResponse:
    """Return the schema of every registered tool."""
    registry = request.app.state.tool_registry
    if registry is None:
        return JSONResponse({"tools": []})
    return JSONResponse({"tools": registry.schema()})


# ---------------------------------------------------------------------------
# Character profile API (Phase 6 — Flutter; same trust boundary as /status)
# ---------------------------------------------------------------------------


@app.get("/characters")
async def list_characters_public(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    items = list_public_character_summaries(ctx.workspace_path)
    return JSONResponse({"characters": items})


@app.get("/characters/{character_id}/profile")
async def get_character_profile_public(character_id: str, request: Request) -> JSONResponse:
    ctx = _ctx(request)
    try:
        profile = public_character_profile(ctx.workspace_path, character_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(profile)


@app.get("/characters/{character_id}/photo")
async def get_character_photo_public(character_id: str, request: Request) -> FileResponse:
    ctx = _ctx(request)
    try:
        path, media_type = resolve_character_photo_file_for_http(
            ctx.workspace_path,
            character_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type=media_type,
        filename=path.name,
        content_disposition_type="inline",
    )


class InvokeRequest(BaseModel):
    tool: str
    params: dict[str, Any] = {}


@app.post("/invoke")
async def invoke_tool(body: InvokeRequest, request: Request) -> JSONResponse:
    """Execute a tool by name.

    Request body::

        { "tool": "device_add", "params": { "ttl_seconds": 120 } }

    Response on success::

        { "tool": "device_add", "result": { ... } }

    The result is the tool's return dataclass serialised to a dict.
    """
    registry = request.app.state.tool_registry
    if registry is None:
        raise HTTPException(status_code=503, detail="Tool registry not initialised")

    try:
        # Ground B phase 11: past the token check (require_control_token), the caller is the owner at this machine
        with callers.acting(callers.OWNER_AT_THIS_MACHINE):
            invoke_result = await registry.invoke_async(body.tool, body.params)
    except ToolNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ToolRefusedHere as exc:
        log.warning("⚠️ A tool was refused on the control port", tool=body.tool, reason=exc.reason)
        raise HTTPException(status_code=403, detail=exc.words) from exc
    except ToolAsyncOnlyError as exc:
        # Defensive: invoke_async accepts both sync + async tools, so this should
        # not normally reach here. Raised if a future code path bypasses the
        # async dispatcher — surface as 400 instead of an opaque 500.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ToolExecutionError as exc:
        if is_expected(exc.cause):
            # The tool's "no" in words (a person unknown, a role in use): the caller raises it again in its class
            # and prints it (workspace_server_client.run_tool), as when the tool runs in the hiro command itself.
            log.warning("⚠️ A tool refused a call on the control port", tool=body.tool, error=str(exc.cause),
                        error_type=error_name(exc.cause))
            return JSONResponse({"detail": str(exc.cause), "error": error_name(exc.cause)}, status_code=422)
        log.error("Tool execution error", tool=body.tool, error=str(exc.cause), exc_info=True)
        # A bug: its traceback is in the log, the caller gets words (house rule 1.5.4)
        raise HTTPException(status_code=500, detail=f"{body.tool} failed: something went wrong in Hiro.") from exc

    result = invoke_result.result
    if hasattr(result, "__dataclass_fields__"):
        result_dict = dataclasses.asdict(result)
    else:
        result_dict = result

    return JSONResponse({"tool": invoke_result.tool_name, "result": result_dict})


@app.put("/packages")
async def put_package(request: Request, file: str, package: str = "") -> JSONResponse:
    """Keep one wheel of a package for ``hiro extension install`` (the body is the wheel, ``file`` its name): the
    app's wheel first, answered with the package's id, then each of its libraries with ``package`` that id."""
    from ..domain.installs import list_installs
    from ..domain.packages import MAX_PACKAGE_BYTES, PackageRefused, keep_package, prune_packages

    ctx = request.app.state.ctx
    if ctx is None:
        raise HTTPException(status_code=503, detail="Server not initialized")
    size = int(request.headers.get("content-length") or 0)
    if size > MAX_PACKAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"A wheel is at most {MAX_PACKAGE_BYTES // 2**20} MB.")
    body = await request.body()
    if not package:
        named = {i.package for i in await asyncio.to_thread(list_installs, ctx.workspace_path) if i.package}
        await asyncio.to_thread(prune_packages, ctx.workspace_path, named)
    try:
        package_id = await asyncio.to_thread(keep_package, ctx.workspace_path, file, [body], into=package)
    except PackageRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log.info(f"📦 A wheel was handed to the core — {file}", package=package_id[:12], size_kb=len(body) // 1024)
    return JSONResponse({"package": package_id})


class _StopBody(BaseModel):
    # wait: the live work finishes first; now: it is cut (Ground B, phase 12)
    mode: Literal["wait", "now"] = WAIT


class _RestartBody(_StopBody):
    admin: bool = False


def _stopping(ctx: ServerContext, status: str, mode: str) -> JSONResponse:
    """The answer to a stop: what it waits for (or cuts), at once."""
    return JSONResponse({"status": status, "mode": mode, "running_now": [e.to_dict() for e in ctx.running_work.live()]})


@app.post("/_shutdown")
async def shutdown_server(request: Request, body: _StopBody | None = None) -> JSONResponse:
    ctx = request.app.state.ctx
    if ctx is None:
        raise HTTPException(status_code=503, detail="Server not initialized")
    mode = body.mode if body is not None else WAIT
    request_shutdown(mode, why="asked on the control port")
    return _stopping(ctx, "shutting_down", mode)


@app.post("/_restart")
async def restart_server(body: _RestartBody, request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    if ctx is None:
        raise HTTPException(status_code=503, detail="Server not initialized")
    request_restart(admin=body.admin, mode=body.mode)
    return _stopping(ctx, "restarting", body.mode)


# ---------------------------------------------------------------------------
# Metrics endpoints
# ---------------------------------------------------------------------------


@app.get("/metrics")
async def get_metrics(request: Request) -> JSONResponse:
    collector = request.app.state.metrics_collector
    if collector is None or not collector.enabled:
        raise HTTPException(status_code=404, detail="Metrics collection is disabled")
    snapshot = collector.latest
    if snapshot is None:
        raise HTTPException(status_code=503, detail="No metrics collected yet")
    return JSONResponse(snapshot.model_dump())


@app.get("/metrics/history")
async def get_metrics_history(request: Request, minutes: int = 10) -> JSONResponse:
    collector = request.app.state.metrics_collector
    if collector is None or not collector.enabled:
        raise HTTPException(status_code=404, detail="Metrics collection is disabled")
    cutoff = time.time() - (minutes * 60)
    snapshots = [s.model_dump() for s in collector.history if s.timestamp >= cutoff]
    return JSONResponse({"snapshots": snapshots, "count": len(snapshots)})


@app.get("/metrics/status")
async def get_metrics_status(request: Request) -> JSONResponse:
    collector = request.app.state.metrics_collector
    if collector is None:
        return JSONResponse({"enabled": False, "detail": "Collector not initialised"})
    return JSONResponse(collector.status())


class _MetricsConfigureBody(BaseModel):
    enabled: bool | None = None
    interval: float | None = None
    history_size: int | None = None


@app.post("/metrics/configure")
async def configure_metrics(body: _MetricsConfigureBody, request: Request) -> JSONResponse:
    collector = request.app.state.metrics_collector
    if collector is None:
        raise HTTPException(status_code=503, detail="Collector not initialised")
    result = collector.configure(
        enabled=body.enabled,
        interval=body.interval,
        history_size=body.history_size,
    )
    return JSONResponse(result)


# ---------------------------------------------------------------------------
# Server lifecycle
# ---------------------------------------------------------------------------


class CoreServer(uvicorn.Server):
    """uvicorn's server, without its own signal handlers. A fix (Ground B, phase 12): uvicorn took SIGTERM and Ctrl+C
    while it served and closed the port at once, so a stop that waits for running work had no port to show it on, or
    to be told "now". The core's handlers decide a stop (runtime/server_process.py)."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


async def run_http_server(ctx: ServerContext) -> None:
    """Start uvicorn and shut it down when stop_event is set."""
    uv_config = uvicorn.Config(
        app=ShutdownCancellationGuard(app, ctx.stop_event),
        host=ctx.config.http_host,
        port=ctx.config.http_port,
        log_level="warning",
        loop="none",
    )
    server = CoreServer(uv_config)

    serve_task = asyncio.create_task(server.serve())
    stop_task = asyncio.create_task(ctx.stop_event.wait())

    done, pending = await asyncio.wait(
        [serve_task, stop_task],
        return_when=asyncio.FIRST_COMPLETED,
    )

    if stop_task in done:
        server.should_exit = True
        await serve_task

    for task in pending:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    log.info("HTTP server stopped")
