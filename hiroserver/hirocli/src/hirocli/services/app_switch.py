"""An app's switch: the owner turns it off without removing it, and it stays off until they turn it on.

Off, its service is stopped and the app's record keeps it (``extension_records.enabled``, the column a channel's switch
is kept in). It keeps its rights, its picks and its names: no list of apps offers it, and its names answer with a page
that says it is off. The core switches the apps it installed, with the right its install gave it over that one service;
an app that runs another way has no switch.

The system starts every installed app when the machine starts, whatever the core keeps (starting at boot is an
administrator's setting on every system). So the core stops the ones that are off: as it starts, and when one signs in
(``keep_off``).
"""

from __future__ import annotations

from pathlib import Path

from hiro_commons.log import Logger

from .. import app_system
from ..domain import installs
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.extensions import PairedExtension, app_named, is_off, set_app_enabled

log = Logger.get("EXTENSIONS")


def switch(workspace_path: Path, row: installs.Install, on: bool) -> None:
    """Turn an installed app on or off; ServiceError when its service didn't start or stop (the switch then stays as
    it was). An app that hasn't paired yet has no record to keep it in: its service alone starts or stops."""
    ext = app_named(workspace_path, row.key)
    if not on:
        app_system.stop(row.service)
        _keep(workspace_path, ext, False)
        return
    # Kept before it starts: one that signs in while it is still kept as off is stopped (keep_off)
    before = ext is None or ext.enabled
    _keep(workspace_path, ext, True)
    try:
        app_system.start(row.service)
    except app_system.ServiceError:
        _keep(workspace_path, ext, before)
        raise


def _keep(workspace_path: Path, ext: PairedExtension | None, enabled: bool) -> None:
    if ext is None or not set_app_enabled(workspace_path, ext.extension_id, enabled):
        return
    # Its names answer with the page that says it is off, or go to the app again (runtime/site_names.py)
    get_domain_event_bus().publish(DomainEvent(
        type=DomainEventType.SITES_CHANGED, workspace_path=workspace_path,
        payload={"name": ext.name, "change": "switched on" if enabled else "switched off"}))


def keep_off(workspace_path: Path, key: str = "") -> list[str]:
    """Stop the installed apps that are switched off and run all the same (``key``: that one alone): the keys stopped.
    One that upgrades is left alone: it runs for its health check, and the upgrade stops it. One that can't be stopped
    is logged, and the others go on."""
    stopped = []
    for row in installs.list_installs(workspace_path):
        if (key and row.key != key) or row.state == installs.UPGRADING or not is_off(workspace_path, row.key):
            continue
        try:
            running = app_system.is_running(row.service)
            if running is not None:  # known to the system: one that crashes at start isn't "running", yet starts again
                app_system.stop(row.service)
            if running:
                stopped.append(row.key)
                log.info(f"⏹️ App stopped: it is switched off — {row.title}", key=row.key)
        except app_system.ServiceError as exc:
            log.warning(f"⚠️ An app that is switched off still runs — {row.title}: it couldn't be stopped", key=row.key,
                        error=str(exc))
    return stopped
