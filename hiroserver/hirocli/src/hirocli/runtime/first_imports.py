"""The libraries a start needs, loaded before the core's event loop runs.

A fix: the start's later steps (the admin's pages, the tools, the knowledge stack's libraries) imported what they need
on the loop. On a fresh install, or just after an upgrade, nothing is compiled yet: those imports compiled about 900
modules and loaded their native libraries there, and held the loop 2 s on a fast machine, 6 to 21 s on a slow one, with
the sites, the admin and every other part waiting behind them.

Before the loop, and not in a thread beside it: a native library's load can keep Python's lock (the Mac, Linux) or
Windows' loader lock, which every new thread waits for, so the loop stood still behind an import in a thread too.

A library the start comes to need is added here; ``tests/test_first_imports.py`` runs a whole start and names what is
still imported on the loop.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable

from hiro_commons.log import Logger

from hirocli.runtime.loop_sentinel import sd_notify

log = Logger.get("SERVER.IMPORTS")

# The admin's own (``admin/run.py``); a start without the admin doesn't load them
_ADMIN = ("hirocli.admin_svelte.api", "hirocli.admin_svelte.static_server", "hirocli.admin.context",
          "hirocli.admin.stories", "hirogateway.config", "hirogateway.instance")
# What ``_main`` and the parts it launches import when they run
_PARTS = (
    "hirocli.runtime.agent_manager",
    "hirocli.runtime.ai_traces",
    "hirocli.runtime.builtin_gateway",
    "hirocli.runtime.delivery",
    "hirocli.runtime.log_keeping",
    "hirocli.runtime.missed_messages",
    "hirocli.runtime.part_notices",
    "hirocli.runtime.scheduler",
    "hirocli.runtime.site_names",
    "hirocli.services.ai_ask.background",
    "hirocli.services.app_upgrade",
    "hirocli.services.initiation.wakes",
    "hirocli.services.memory.extraction_jobs",
    "hirocli.services.memory.memory_saves",
    "hirocli.services.reminders.keeper",
    "langgraph.checkpoint.sqlite.aio",
    # uvicorn picks these by name when a server starts (the control port, the admin)
    "uvicorn.lifespan.on",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
)


def _tools() -> None:
    from hirocli.tools import all_tools

    all_tools()


def _pictures() -> None:
    """Pillow loads its formats at the first picture saved: the default chat's thumbnail, made at the first start."""
    from PIL import Image

    Image.init()


def _keyring() -> None:
    """The keyring loads its backends when one is first asked for (the credential store)."""
    import keyring

    keyring.get_keyring()


def _zeroconf() -> None:
    """How Windows and the Mac announce the LAN names (Linux has avahi)."""
    if not sys.platform.startswith("linux"):
        importlib.import_module("zeroconf.asyncio")


def load(*, admin: bool) -> None:
    """Load them all. One that fails is said and left: the part that needs it fails as it did, with its own words,
    and the rest of the core starts. systemd hears from a slow start after each (its watchdog counts from the start)."""
    steps: list[tuple[str, Callable[[], object]]] = [
        (name, lambda name=name: importlib.import_module(name)) for name in (*_PARTS, *(_ADMIN if admin else ()))
    ]
    steps += [("the tools", _tools), ("Pillow's formats", _pictures), ("the keyring's backends", _keyring),
              ("zeroconf", _zeroconf)]
    for name, step in steps:
        try:
            step()
        except Exception:  # noqa: BLE001 — logged; the part that needs it says its own failure when it starts
            log.warning(f"⚠️ Couldn't be loaded before the start: {name}", exc_info=True)
        sd_notify("WATCHDOG=1")
