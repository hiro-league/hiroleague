"""Config and state file management for Hiro.

All files live under the resolved workspace directory.  No module-level
path constants exist — every helper accepts a workspace_path: Path argument.

Workspace layout:
  <workspace>/
    config.json              ← boot config (this module)
    preferences.json         ← single source of truth for LLM, voice, and
                               audio settings (domain/preferences.py)
    credentials/
      master_key.pem         ← Ed25519 private key (domain/crypto.py, domain/workspace_layout.py)
      credentials_index.json ← the providers' index; their keys are in the OS keyring (domain/credential_store.py)
    db/
      workspace.db           ← SQLite: characters, devices, extension_records (domain/db.py)
    data/
      data.db                ← SQLite: users, channels, messages (domain/data_store.py)
      media/<channel_id>/    ← binary content files (domain/media_store.py)
    logs/
    run/                     ← ephemeral runtime/process state (this module, domain/pairing.py,
      state.json                 hiro_commons/process.py)
      pairing_session.json
      server.pid
      channel-<name>.pid
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from hiro_commons.constants.domain import (
    DEFAULT_ATTESTATION_EXPIRY_DAYS,
    DEFAULT_PAIRING_CODE_LENGTH,
    DEFAULT_PAIRING_CODE_TTL_SECONDS,
)
from hiro_commons.constants.network import (
    DEFAULT_GATEWAY_PORT,
    DEFAULT_LOCALHOST,
    PORT_OFFSET_ADMIN,
    PORT_OFFSET_EXTENSION,
    PORT_OFFSET_HTTP,
    PORT_RANGE_START,
)
from hiro_commons.constants.storage import CONFIG_FILENAME, LOGS_DIR, RUN_DIR

from ..environment import default_workspace_log_level
from . import workspace_layout
from .site_names import DEFAULT_CORE_NAME, GATEWAY_LABEL, check_core_name, domain_of
from hiro_commons import files
from hiro_commons.log import Logger

log = Logger.get("CONFIG")


class Config(BaseModel):
    device_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    # Device chat's relay (Hiro Gate). gateway_url is the address devices are given when they pair (the QR code).
    # None given = the gateway's own LAN name, ws://gate.<core_name>.local, which the core claims and its front door
    # serves (_gateway_by_name): a phone can reach it, where the localhost address it once defaulted to served only
    # a browser on the machine itself. With gateway_builtin the core runs its own gateway beside it while Devices is
    # on, on 127.0.0.1:gateway_port, and its devices channel connects there; without it, gateway_url names a gateway
    # run elsewhere (hirogate), and the devices channel connects to that.
    gateway_url: str = ""
    gateway_builtin: bool = True
    gateway_port: int = DEFAULT_GATEWAY_PORT
    http_host: str = DEFAULT_LOCALHOST
    http_port: int = PORT_RANGE_START + PORT_OFFSET_HTTP
    admin_port: int = PORT_RANGE_START + PORT_OFFSET_ADMIN
    # Extensions (programs that connect on their own, HomeHiro first) sign in on this
    # address. 127.0.0.1 = same machine only; set the Docker bridge or LAN address to
    # reach an extension in a normal Docker network or on another machine. The socket
    # isn't encrypted: on the LAN its messages can be read (sign-in still holds).
    extension_host: str = DEFAULT_LOCALHOST
    # None = the workspace slot's extension port, derived from http_port (see
    # effective_extension_port), so existing workspaces need no re-setup.
    extension_port: int | None = None
    # The LAN address the names the core serves point at (docs/site-names-design.md), set with `hiro extension
    # names`. Empty = this machine isn't set up to announce names: claims are kept, nothing is announced. The front
    # door (Caddy) is the core's service's own (HIRO_FRONT_DOOR, set by `hiro service install`), not a setting here.
    site_names_ip: str = ""
    # The core's own name (docs/site-names-design.md): its admin is served at <core_name>.local, its gateway's
    # default name is gate.<core_name>.local, and an app's name is <label>.<core_name>.local. Asked at `hiro
    # workspaces setup` (or `hiro service install --name`) for a new workspace; a workspace set up before keeps
    # hiro. Nothing renames it yet.
    core_name: str = DEFAULT_CORE_NAME
    pairing_code_length: int = DEFAULT_PAIRING_CODE_LENGTH
    pairing_code_ttl_seconds: int = DEFAULT_PAIRING_CODE_TTL_SECONDS
    attestation_expires_days: int = DEFAULT_ATTESTATION_EXPIRY_DAYS
    log_level: str = "INFO"
    log_dir: str = ""
    module_log_levels: dict[str, str] = Field(default_factory=dict)
    # Metrics collection — disabled by default; enable via config.json or POST /metrics/configure
    metrics_enabled: bool = False
    metrics_interval: float = 2.0
    metrics_history_size: int = 1800

    @field_validator("core_name")
    @classmethod
    def _one_word(cls, value: str) -> str:
        return check_core_name(value)

    @model_validator(mode="after")
    def _gateway_by_name(self) -> "Config":
        """No address given: devices are given the gateway's LAN name under the core's own name."""
        if not self.gateway_url.strip():
            self.gateway_url = f"ws://{GATEWAY_LABEL}.{self.site_domain()}"
        return self

    def site_domain(self) -> str:
        """The core's domain: hiro.local, or <core_name>.local."""
        return domain_of(self.core_name)

    def gateway_connect_url(self) -> str:
        """Where the core's devices channel connects: its own gateway when built in, else gateway_url."""
        if self.gateway_builtin:
            return f"ws://{DEFAULT_LOCALHOST}:{self.gateway_port}"
        return self.gateway_url

    def effective_extension_port(self) -> int:
        """The extension socket's port: the configured one, else the slot's (live: 18082)."""
        if self.extension_port:
            return self.extension_port
        return self.http_port - PORT_OFFSET_HTTP + PORT_OFFSET_EXTENSION


def core_ports(config: Config) -> set[int]:
    """The core's own ports, which no app takes (an install) or points a name at (a site-name claim)."""
    return {config.http_port, config.admin_port, config.effective_extension_port(), config.gateway_port}


class PartState(BaseModel):
    """One part of the running core that can stop on its own (a channel's program, the gateway, a server part), as the
    status shows it (runtime/part_health.py)."""

    state: str  # running | restarting | down (past its restarts allowed, still tried) | stopped (a server part ended with an error)
    since: str  # ISO 8601, when it took this state
    reason: str = ""  # why it is restarting or stopped, in words
    restarts: int = 0  # restarts in a row so far
    restarts_allowed: int = 0
    next_at: Optional[str] = None  # ISO 8601, when it is started again (restarting)
    exit_code: Optional[int] = None


class ChannelLink(BaseModel):
    """A channel's connection to its outside service, once it has connected (runtime/channel_links.py). Times are ISO
    8601."""

    seen_at: str  # last known connected
    down_since: Optional[str] = None  # when it dropped; None while it is connected
    why: str = ""  # why it is down and what helps, in words
    told: bool = False  # the owner was told it is down
    last_from: str = ""  # its last long outage, for the notice of the messages missed during it
    last_until: str = ""


class State(BaseModel):
    ws_connected: bool = False
    last_connected: Optional[str] = None  # ISO 8601
    gateway_url: Optional[str] = None
    # The parts of the running core, by name, while it runs (cleared at its start and its end): `hiro status` reads
    # them here, the admin from the server itself.
    parts: dict[str, PartState] = Field(default_factory=dict)
    # Ground B, phase 12: why the core last ended when it ended itself (STUCK_LOOP: its main loop answered nothing past
    # its limit), and how many times in a row it ended for a stuck loop (each waits twice as long; a clean stop resets)
    last_end: str = ""
    stuck_in_a_row: int = 0
    # Each channel's connection, kept across restarts: an outage goes on while the core is off
    links: dict[str, ChannelLink] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def workspace_config_file(workspace_path: Path) -> Path:
    return workspace_path / CONFIG_FILENAME


def workspace_run_dir(workspace_path: Path) -> Path:
    """Directory for ephemeral runtime/process state (pids, session, connection state)."""
    return workspace_path / RUN_DIR


def workspace_state_file(workspace_path: Path) -> Path:
    # state.json now lives under <workspace>/run/ with the other ephemeral runtime state.
    return workspace_run_dir(workspace_path) / "state.json"


def workspace_log_dir(workspace_path: Path) -> Path:
    return workspace_path / LOGS_DIR


def master_key_path(workspace_path: Path) -> Path:
    return workspace_layout.master_key_path(workspace_path)


def resolve_log_dir(workspace_path: Path, config: Config) -> Path:
    """Return the effective log directory, falling back to <workspace>/logs/."""
    if config.log_dir:
        return Path(config.log_dir)
    return workspace_log_dir(workspace_path)


# ---------------------------------------------------------------------------
# Config I/O
# ---------------------------------------------------------------------------

def load_config(workspace_path: Path) -> Config:
    # Reading creates nothing (a fix, Ground B): the admin's workspace list and `hiro status` recreated a workspace's
    # folder that hiro-work had set aside. save_config makes the folder.
    cfg_file = workspace_config_file(workspace_path)
    if cfg_file.exists():
        try:
            return Config.model_validate_json(cfg_file.read_text(encoding="utf-8"))
        except ValueError as exc:  # pydantic's ValidationError, for bad JSON too: shown with the file's name
            raise files.BrokenFileError(cfg_file, str(exc).splitlines()[0]) from exc
    # New workspace: prefer DEBUG outside production HIRO_ENV (see environment.default_workspace_log_level).
    return Config(log_level=default_workspace_log_level())


def save_config(workspace_path: Path, config: Config) -> None:
    """Saved safely: a new file swapped in, the previous one kept (``hiro_commons.files``)."""
    files.write_text(workspace_config_file(workspace_path), config.model_dump_json(indent=2))


# ---------------------------------------------------------------------------
# State I/O
# ---------------------------------------------------------------------------

def load_state(workspace_path: Path) -> State:
    # Reading creates nothing, as load_config; save_state makes the folder.
    state_file = workspace_state_file(workspace_path)
    if state_file.exists():
        try:
            return State.model_validate_json(state_file.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Could not read the workspace state file — starting from an empty state", path=str(state_file), error=str(exc), exc_info=True)
    return State()


def save_state(workspace_path: Path, state: State) -> None:
    # Swapped in whole: `hiro status` reads it while the server writes its parts' health (no previous copy: it is
    # the running server's state, not a setting).
    files.write_text(workspace_state_file(workspace_path), state.model_dump_json(indent=2), keep_previous=False)


# One change to the state file: the running core's goes through its one writer (runtime/state_file.py)
StateChange = Callable[[State], None]


def change_state(workspace_path: Path, changes: Iterable[StateChange]) -> None:
    """Changes to the state file, read once and written once (blocking)."""
    state = load_state(workspace_path)
    for change in changes:
        change(state)
    save_state(workspace_path, state)


def gateway_connected(gateway_url: str) -> StateChange:
    """The gateway is connected, now."""
    at = datetime.now(timezone.utc).isoformat()

    def change(state: State) -> None:
        state.ws_connected = True
        state.last_connected = at
        state.gateway_url = gateway_url

    return change


def gateway_disconnected(state: State) -> None:
    """The gateway is no longer connected."""
    state.ws_connected = False


def parts_are(parts: dict[str, PartState]) -> StateChange:
    """The running core's parts, as the status shows them ({} when the server starts and when it ends)."""
    kept = dict(parts)

    def change(state: State) -> None:
        state.parts = dict(kept)

    return change


def links_are(links: dict[str, ChannelLink]) -> StateChange:
    """Each channel's connection, as it is now."""
    kept = {name: link.model_copy() for name, link in links.items()}

    def change(state: State) -> None:
        state.links = dict(kept)

    return change


def mark_disconnected(workspace_path: Path) -> None:
    change_state(workspace_path, [gateway_disconnected])
