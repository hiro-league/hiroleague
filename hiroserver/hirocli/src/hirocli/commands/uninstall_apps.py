"""The apps' part of `hiro uninstall` (tools/teardown.py): each app the core installed is removed as
`hiro extension remove` does it, its administrator step first (one sudo or Windows prompt), then the core forgets it.
Its data is kept, or deleted with --purge."""

from __future__ import annotations

from pathlib import Path

import httpx
from hiro_commons.log import Logger
from rich.console import Console

from ..domain.workspace import WorkspaceError
from ..tools.teardown import AppNotRemoved, AppRemover, AppTeardown
from .extension_install import _Stop, remove_installed

log = Logger.get("CLI.UNINSTALL")


def app_remover(console: Console) -> AppRemover:
    """What `hiro uninstall` hands the teardown to remove one app, in this terminal."""

    def remove(workspace_path: Path, workspace_id: str, app: AppTeardown) -> None:
        console.print(f"Removing [bold]{app.title}[/bold] ({app.key})…")
        try:
            remove_installed(console, workspace_path, workspace_id, app.key, purge=app.purge)
        except _Stop as exc:  # declined, or the administrator step failed: its words
            raise AppNotRemoved(str(exc)) from exc
        except (WorkspaceError, RuntimeError, OSError, httpx.HTTPError) as exc:
            log.error(f"❌ An app's removal didn't finish — {app.key}", exc_info=True)
            raise AppNotRemoved(("something went wrong; `hiro extension remove "
                                 f"{app.key}{' --purge' if app.purge else ''}` tries again")) from exc

    return remove
