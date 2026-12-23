"""ServerContext — shared runtime state for all server components.

Every runtime component (ExtensionManager, CommunicationManager, AgentManager,
HTTP server, admin UI, etc.) receives a single ServerContext instead of
individual workspace_path / config / stop_event parameters.

This replaces the previous pattern of threading workspace_path through every
constructor and the ad-hoc app.state.* bag on the FastAPI instance.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from hiro_commons.log import Logger

from hirocli.domain.config import Config, resolve_log_dir
from hirocli.domain.pairing import get_device_name
from hirocli.runtime.channel_links import ChannelLinks
from hirocli.runtime.device_passes import DevicePasses
from hirocli.runtime.device_targeting import DeviceTargeting
from hirocli.runtime.part_health import PartHealth
from hirocli.runtime.running_work import RunningWork
from hirocli.runtime.state_file import StateFile
from hirocli.runtime.preference_reactor import PreferenceReactor
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime, register_live_preferences

log = Logger.get("CTX")

if TYPE_CHECKING:
    from hirocli.domain.memory import MemoryService
    from hirocli.runtime.extension_manager import ExtensionManager
    from hirocli.runtime.agent_manager import AgentManager
    from hirocli.runtime.knowledge_manager import KnowledgeManager
    from hirocli.tools.registry import ToolRegistry


class DeviceNameResolver:
    """Shared cache for device_id → friendly name lookups.

    Shared by CommunicationManager and the ExtensionManager.
    """

    def __init__(self, workspace_path: Path) -> None:
        self._workspace_path = workspace_path
        self._cache: dict[str, str | None] = {}

    def resolve(self, device_id: str) -> str:
        """Return the paired device_name if set, otherwise the raw device_id."""
        if not device_id or device_id == "server":
            return device_id or "?"
        if device_id not in self._cache:
            self._cache[device_id] = get_device_name(self._workspace_path, device_id)
        name = self._cache[device_id]
        return name if name else device_id

    def invalidate(self, device_id: str | None = None) -> None:
        """Drop cached name(s) so the next resolve() hits the DB."""
        if device_id is None:
            self._cache.clear()
        else:
            self._cache.pop(device_id, None)


@dataclass
class ServerContext:
    """Immutable-ish bag of shared state for all runtime server components.

    Constructed once at server startup by the composition root
    (server_process.py) and passed to every component.
    """

    workspace_path: Path
    workspace_name: str
    config: Config
    stop_event: asyncio.Event
    desktop_private_key: Ed25519PrivateKey
    loop: asyncio.AbstractEventLoop = field(init=False)
    log_dir: Path = field(init=False)
    device_names: DeviceNameResolver = field(init=False)
    # Permissions phase 3: the connected devices, and which get a frame about a conversation (its person's)
    device_targeting: DeviceTargeting = field(init=False)
    # Ground B phase 2: a paired device's pass is renewed while it is used
    device_passes: DevicePasses = field(init=False)
    preferences: WorkspacePreferencesRuntime = field(init=False)
    preference_reactor: PreferenceReactor = field(init=False)
    memory_service: "MemoryService | None" = field(default=None, init=False)
    knowledge_manager: "KnowledgeManager | None" = field(default=None, init=False)
    # Set by the composition root: the one extension manager. Lets admin routes list connected extensions, run the
    # test call, disconnect a removed one, and drive live channel actions (enable/disable, logout, reconnect).
    extension_manager: "ExtensionManager | None" = field(default=None, init=False)
    # Apps' LAN names: claims, mDNS publishing and the Caddy file (runtime/site_names.py).
    site_names: Any = field(default=None, init=False)
    # Set by the composition root; lets an extension's WhatsApp send to the owner
    # land in Hiro's own thread too, so Hiro knows it when the owner replies.
    agent_manager: "AgentManager | None" = field(default=None, init=False)
    # Set by the composition root: the tools, for the admin's in-process call as its signed-in person (the chat's send)
    tool_registry: "ToolRegistry | None" = field(default=None, init=False)
    # Set by the composition root: the one timer over the wake-up list (runtime/scheduler.py), which parts register with
    scheduler: Any = field(default=None, init=False)
    # Set by the composition root (Ground B, phase 10): the send lines, the only way a message reaches a person
    # (runtime/outbound_pipeline.py), and the outbox that sends again what waits (runtime/outbox.py)
    send_lines: Any = field(default=None, init=False)
    outbox: Any = field(default=None, init=False)

    # Live per-channel UI state (e.g. WhatsApp QR string + connection status),
    # written by channel event handlers and read by admin routes. Keyed by channel
    # name. Ephemeral — not persisted.
    channel_status: dict[str, dict[str, Any]] = field(default_factory=dict, init=False)
    # Each connected device's connections through the gateway: {"connections": n, "addresses": [...]}, written by the
    # gateway's device events (InfraEventHandlers) and shown on the Devices page. More than one address: a copy of the
    # device's key may be in use elsewhere (Ground B phase 2). Ephemeral.
    device_links: dict[str, dict[str, Any]] = field(default_factory=dict, init=False)
    # The parts that can stop on their own (a channel's program, the gateway, a server part) and their health, as the
    # status shows it (runtime/part_health.py).
    state_file: StateFile = field(init=False)
    part_health: PartHealth = field(init=False)
    # Each channel's connection to its outside service, and since when it is down (runtime/channel_links.py)
    channel_links: ChannelLinks = field(init=False)

    # Ground B, phase 12: the live long work running now, and whether the core is stopping (runtime/running_work.py);
    # ready once every part is launched
    running_work: RunningWork = field(init=False)
    ready: bool = field(default=False, init=False)
    # When a service's stop must be over (the loop's clock), set by its stop signal: the memory saves and the parts'
    # stop share what is left of it (Ground B, phase 12); None when nothing waits on the core
    stop_by: float | None = field(default=None, init=False)

    # Mutable restart state — set by /_restart endpoint, read by shutdown handler.
    restart_requested: bool = field(default=False, init=False)
    restart_admin: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.log_dir = resolve_log_dir(self.workspace_path, self.config)
        self.device_names = DeviceNameResolver(self.workspace_path)
        self.device_targeting = DeviceTargeting(self.workspace_path)
        self.device_passes = DevicePasses(self.workspace_path, self.config.attestation_expires_days)
        # The state file `hiro status` reads: its one writer, off the loop (runtime/state_file.py)
        self.state_file = StateFile(self.workspace_path)
        self.part_health = PartHealth(self.workspace_path, self.state_file)
        self.channel_links = ChannelLinks(self.workspace_path, self.state_file, self.part_health)
        self.running_work = RunningWork()
        self.preferences = WorkspacePreferencesRuntime(self.workspace_path)
        # Before any reaction subscribes: a save made around this copy is in it before a reaction reads it
        self.preferences.follow_saves()
        # Phase 7a: tools that write preferences in this process go through this runtime.
        register_live_preferences(self.preferences)
        self.preference_reactor = PreferenceReactor(self.workspace_path)
