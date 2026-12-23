"""What only a channel plugin has, by name (design §5.3): its live status, its account's
pairing, its settings, the channels to install and installing one, its switch (with live
hot spawn/stop), and its declared actions. The one list of every extension, and removing
one, are the extension routes' (extensions.py).

One parameterized surface for every channel (WhatsApp today, Telegram/… next). The channel declares its config schema and
capabilities at registration (§5.1/§5.2); these routes stay channel-agnostic and
read that descriptor instead of hardcoding per-channel behavior.

Config writes and status/pairing reads go through the shared ServerContext
(``channel_status`` cache written by InfraEventHandlers, ``extension_manager`` for
live actions). All endpoints return the ``{ok, error, data}`` envelope.
"""

from __future__ import annotations

import json
from typing import Any

from hiro_commons.log import Logger

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin.features.channels.service import ChannelService
from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import _api_data, api_failure
from hirocli.domain.channel_catalog import available_channels
from hirocli.domain.channel_config import load_channel_config
from hirocli.domain.channel_descriptor import load_channel_descriptor
from hirocli.qr_rendering import render_qr_svg
from hirocli.tools.channel import (
    ChannelConfigSetTool,
    ChannelConfigShowTool,
    ChannelDisableTool,
    ChannelEnableTool,
)
from hirocli.tools.base import Tool
from hirocli.tools.extension_install import ExtensionChannelInstallTool

channels_router = APIRouter()
log = Logger.get("CHANNELS")


def _ctx(request: Request) -> Any:
    return getattr(request.app.state, "ctx", None)


def _extensions(request: Request) -> Any:
    ctx = _ctx(request)
    return getattr(ctx, "extension_manager", None) if ctx is not None else None


def _channel_tool(request: Request, tool: type[Tool]) -> Tool:
    """The core's own instance of a channel tool (its runtime attached, so a switch acts live); a fresh one when no
    core context is attached (it then only saves)."""
    registry = getattr(_ctx(request), "tool_registry", None)
    return registry.get(tool.name) if registry is not None else tool()


def _status_for(request: Request, name: str) -> dict[str, Any] | None:
    ctx = _ctx(request)
    if ctx is None:
        return None
    return dict(getattr(ctx, "channel_status", {}).get(name, {}))


def _part_of(ctx: Any, name: str) -> dict[str, Any] | None:
    health = getattr(ctx, "part_health", None)
    part = health.of(name) if health is not None else None
    return part.model_dump() if part is not None else None


# ---------------------------------------------------------------------------
# Live status / pairing / descriptor
# ---------------------------------------------------------------------------

@channels_router.get("/channels/{name}/status")
async def channel_status(name: str, request: Request) -> Any:
    ctx = _ctx(request)
    if ctx is None:
        return api_failure("Admin app has no ServerContext attached.")
    st = dict(getattr(ctx, "channel_status", {}).get(name, {}))
    cfg = await run_in_threadpool(load_channel_config, ctx.workspace_path, name)
    descriptor = await run_in_threadpool(load_channel_descriptor, ctx.workspace_path, name)
    return {
            "state": st.get("state", "unknown"),
            "account": st.get("account", ""),
            "has_qr": bool(st.get("qr")),
            "enabled": bool(cfg.enabled) if cfg is not None else False,
            "state_at": st.get("state_at"),
            # Its program, as the core keeps it going: restarting, or stopped after the core gave up (part_health)
            "part": _part_of(ctx, name),
            # Diagnostic detail for terminal states (reason/code/expire/message).
            "detail": st.get("detail", {}),
            # §5.2 — capability descriptor drives the pairing pane / action buttons.
            "capabilities": descriptor.capabilities if descriptor is not None else None,
        }


@channels_router.get("/channels/{name}/pairing")
async def channel_pairing(name: str, request: Request) -> Any:
    st = _status_for(request, name)
    if st is None:
        return api_failure("Admin app has no ServerContext attached.")
    # Render the raw pairing string to an SVG server-side (same helper the device
    # pairing dialog uses); token/oauth channels carry no code and render nothing.
    raw = st.get("qr", "")
    qr_svg = render_qr_svg(raw) if raw else ""
    return {"kind": st.get("pairing_kind", "qr"), "qr_svg": qr_svg, "qr_at": st.get("qr_at")}


@channels_router.get("/channels/{name}/descriptor")
async def channel_descriptor(name: str, request: Request) -> Any:
    ctx = _ctx(request)
    if ctx is None:
        return api_failure("Admin app has no ServerContext attached.")
    d = await run_in_threadpool(load_channel_descriptor, ctx.workspace_path, name)
    if d is None:
        # Channel never registered → no declared schema/capabilities yet.
        return {"config_schema": None, "capabilities": None, "version": ""}
    return {"config_schema": d.config_schema, "capabilities": d.capabilities, "version": d.version}


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@channels_router.get("/channels/{name}/config")
async def channel_config_show(name: str, workspace_id: WorkspaceIdDep) -> Any:
    try:
        result = await run_in_threadpool(ChannelConfigShowTool().execute, name, workspace_id)
    except ValueError as exc:
        return api_failure(str(exc))
    return {"config": result.config}


class ConfigSetRequest(BaseModel):
    key: str
    value: Any | None = None  # None ⇒ unset the key


@channels_router.post("/channels/{name}/config")
async def channel_config_set(
    name: str, body: ConfigSetRequest, request: Request, workspace_id: WorkspaceIdDep
) -> Any:
    # The Tool takes a string and JSON-parses it; serialize non-string values so
    # lists/bools round-trip (a plain string is passed through as-is).
    if body.value is None:
        raw: str | None = None
    elif isinstance(body.value, str):
        raw = body.value
    else:
        raw = json.dumps(body.value)
    try:
        result = await run_in_threadpool(
            ChannelConfigSetTool().execute, name, body.key, raw, workspace_id
        )
    except (ValueError, RuntimeError) as exc:
        # ValueError: schema-validation failures (unknown key / wrong type, §5.1) or a
        # secret write on a non-registry workspace. RuntimeError: keyring unavailable (§5.6).
        return api_failure(str(exc))
    # Live-apply: re-push the saved config to the running plugin (secrets resolved) so
    # changes like the allow-list take effect immediately, no restart. No-op if the
    # channel isn't running; failure here must not fail the save.
    applied = False
    cm = _extensions(request)
    if cm is not None:
        try:
            await cm.push_config(name)
            applied = True
        except Exception as exc:
            log.warning(
                "⚠️ Saved config but could not live-apply to the running channel",
                channel=name,
                error=str(exc),
            )
    return {"config": result.config, "applied": applied}


# ---------------------------------------------------------------------------
# Install / lifecycle / actions
# ---------------------------------------------------------------------------

@channels_router.get("/channels/available")
async def list_available_channels(workspace_id: WorkspaceIdDep) -> Any:
    # Catalog channels the UI can install without prior CLI setup, minus any already
    # configured (so the "Install a channel" picker never offers a duplicate).
    listing = await run_in_threadpool(ChannelService().list_channels, workspace_id)
    if not listing.ok:
        return _api_data(listing)
    configured = {str(row.get("name", "")) for row in (listing.data or [])}
    channels = [
        {"name": c.name, "label": c.label, "description": c.description, "package": c.package}
        for c in available_channels(configured)
    ]
    return {"channels": channels}


@channels_router.post("/channels/{name}/install")
async def channel_install(name: str, workspace_id: WorkspaceIdDep) -> Any:
    # The one install of a channel, `hiro extension install <name>`'s (extension_install_channel): its program as a
    # uv tool of its package (this checkout's folder in a source tree), then its row, switched off.
    result = await run_in_threadpool(ExtensionChannelInstallTool().execute, name, "", workspace_id)
    if result.refused:
        return api_failure(result.words, 409 if result.refused == "installed" else 400)
    return {"package": result.package, "name": name, "enabled": False}


@channels_router.post("/channels/{name}/enable")
async def enable_channel(
    name: str, request: Request, workspace_id: WorkspaceIdDep
) -> Any:
    # The tool persists enabled=True (survives restart) and hot-spawns the plugin live (§5.5), as the CLI's does
    try:
        await _channel_tool(request, ChannelEnableTool).execute_async(name, workspace_id)
    except (ValueError, RuntimeError) as exc:
        return api_failure(str(exc))
    return {"enabled": True}


@channels_router.post("/channels/{name}/disable")
async def disable_channel(
    name: str, request: Request, workspace_id: WorkspaceIdDep
) -> Any:
    # The tool persists enabled=False and stops the running plugin live, as the CLI's does
    try:
        await _channel_tool(request, ChannelDisableTool).execute_async(name, workspace_id)
    except (ValueError, RuntimeError) as exc:
        return api_failure(str(exc))
    return {"enabled": False}


@channels_router.post("/channels/{name}/action/{action}")
async def channel_action(name: str, action: str, request: Request) -> Any:
    # Generic admin action (§5.2/§5.4): forwarded to the plugin as a channel.<action>
    # event (e.g. logout, reconnect). Rejected if the channel declares an action set
    # that doesn't include it.
    cm = _extensions(request)
    if cm is None:
        return api_failure("The extension manager isn't available (is the server running?).")
    ctx = _ctx(request)
    if ctx is not None:
        d = await run_in_threadpool(load_channel_descriptor, ctx.workspace_path, name)
        declared = (d.capabilities or {}).get("actions") if d is not None and d.capabilities else None
        if declared is not None and action not in declared:
            return api_failure(f"Channel '{name}' does not support action '{action}'.")
    if action == "logout" and ctx is not None:
        ctx.channel_links.gone(name)  # unlinked on purpose: no outage to show or tell
    await cm.send_event_to_channel(name, f"channel.{action}", {})
    return {"requested": True, "action": action}
