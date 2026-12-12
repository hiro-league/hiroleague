"""Workspace operations for the admin API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hiro_commons.process import is_running, read_pid

from hirocli.constants import PID_FILENAME
from hirocli.domain.config import workspace_log_dir
from hirocli.domain.workspace import WorkspaceError, resolve_workspace
from hirocli.tools.jobs import running_now
from hirocli.tools.server import RestartTool, SetupTool, StartTool, StatusTool, StopTool
from hirocli.tools.workspace import (
    WorkspaceCreateTool,
    WorkspaceGetPublicKeyTool,
    WorkspaceListTool,
    WorkspaceRegenerateKeyTool,
    WorkspaceRemoveTool,
    WorkspaceUpdateTool,
)

from hirocli.admin.shared.result import Result
from hirocli.admin.shared.stderr_log import stderr_log_info
from hiro_commons.log import Logger

log = Logger.get("ADMIN.WORKSPACES")

_MSG_STOP_HOSTING = (
    "Cannot stop the workspace running this Admin UI. "
    "Start another workspace's Admin UI to do this."
)
_MSG_REMOVE_HOSTING = (
    "Cannot remove the workspace running this Admin UI. "
    "Start another workspace's Admin UI to do this."
)


def _is_hosting(ws_id: str, hosting_workspace_id: str | None) -> bool:
    return bool(hosting_workspace_id and ws_id == hosting_workspace_id)


class WorkspaceService:
    """Facade over tools with explicit hosting-workspace safety checks."""

    def list_rows(self, hosting_workspace_id: str | None) -> Result[list[dict[str, Any]]]:
        try:
            ws_result = WorkspaceListTool().execute()
        except Exception as exc:
            log.warning("⚠️ Workspaces list failed — HiroAdmin · workspaces", error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        status_by_id: dict[str, Any] = {}
        try:
            status_by_id = {ws.id: ws for ws in StatusTool().execute().workspaces}
        except Exception as exc:
            log.warning("Could not read the servers' status — the workspace list shows no connection details", error=str(exc), exc_info=True)
            status_by_id = {}
        rows: list[dict[str, Any]] = []
        for ws in ws_result.workspaces:
            ws_path = Path(ws["path"])
            status = status_by_id.get(ws["id"])
            try:
                pid = read_pid(ws_path, PID_FILENAME)
                running = is_running(pid)
            except Exception as exc:
                log.debug("Could not read the workspace's PID file — shown as not running", workspace_id=ws["id"], error=str(exc))
                pid = None
                running = False
            rows.append(
                {
                    **ws,
                    "running": running,
                    "pid": pid,
                    "ws_connected": bool(getattr(status, "ws_connected", False)),
                    "last_connected": getattr(status, "last_connected", None),
                    "is_current": ws["id"] == hosting_workspace_id,
                    # stderr.log now lives under <workspace>/logs/, not the workspace root.
                    **stderr_log_info(workspace_log_dir(ws_path)),
                }
            )
        return Result.success(rows)

    def create(self, name: str, path: str | None) -> Result[str]:
        if not name.strip():
            return Result.failure("Name is required.")
        try:
            WorkspaceCreateTool().execute(name=name.strip(), path=path)
        except Exception as exc:
            log.warning("⚠️ Workspace create failed — HiroAdmin · workspaces", name=name, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(f"Workspace '{name.strip()}' created.")

    def remove(self, workspace_id: str, purge: bool, hosting_workspace_id: str | None) -> Result[str]:
        if _is_hosting(workspace_id, hosting_workspace_id):
            return Result.failure(_MSG_REMOVE_HOSTING)
        try:
            r = WorkspaceRemoveTool().execute(workspace=workspace_id, purge=purge)
        except Exception as exc:
            log.warning("⚠️ Workspace remove failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(f"Workspace '{r.name}' removed.")

    def update(
        self,
        workspace_id: str,
        *,
        name: str | None,
        gateway_url: str | None,
        set_default: bool,
        previous_display_name: str,
    ) -> Result[str]:
        if name is None and gateway_url is None and not set_default:
            return Result.failure("Nothing to update.")
        try:
            result = WorkspaceUpdateTool().execute(
                workspace=workspace_id,
                name=name,
                set_default=set_default,
                gateway_url=gateway_url,
            )
        except (WorkspaceError, ValueError) as exc:
            return Result.failure(str(exc))
        except Exception as exc:
            log.warning("⚠️ Workspace update failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        msgs: list[str] = []
        if result.renamed:
            msgs.append(f"renamed to '{result.name}'")
        if result.default_changed:
            msgs.append("set as default")
        if result.gateway_updated:
            msgs.append("gateway updated")
        label = previous_display_name
        return Result.success(
            f"Workspace '{label}' updated: {', '.join(msgs) or 'no changes'}."
        )

    def start(self, workspace_id: str) -> Result[tuple[str, bool, int | None]]:
        """Returns (workspace_name, already_running, pid)."""
        try:
            result = StartTool().execute(workspace=workspace_id)
        except Exception as exc:
            log.warning("⚠️ Workspace start failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success((result.workspace, result.already_running, result.pid))

    def stop(self, workspace_id: str, hosting_workspace_id: str | None) -> Result[str]:
        if _is_hosting(workspace_id, hosting_workspace_id):
            return Result.failure(_MSG_STOP_HOSTING)
        try:
            result = StopTool().execute(workspace=workspace_id)
        except Exception as exc:
            log.warning("⚠️ Workspace stop failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(f"'{result.workspace}' stopped.")

    def running_now(self, workspace_id: str, running_work: Any = None) -> list[dict[str, Any]]:
        """The live work running in the workspace's core now (tools/jobs.py's running_now)."""
        entry, _ = resolve_workspace(workspace_id, machine=True)
        return running_now(Path(entry.path), running_work)

    def restart(self, workspace_id: str, *, admin: bool, mode: str = "wait") -> Result[None]:
        try:
            RestartTool().execute(workspace=workspace_id, admin=admin, mode=mode)
        except Exception as exc:
            log.warning("⚠️ Workspace restart failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(None)

    def setup(
        self,
        workspace_id: str,
        *,
        gateway_url: str,
        http_port: int | None,
        start_server: bool,
    ) -> Result[Any]:
        if not gateway_url.strip():
            return Result.failure("Gateway WebSocket URL is required.")
        try:
            return Result.success(
                SetupTool().execute(
                    gateway_url=gateway_url.strip(),
                    workspace=workspace_id,
                    http_port=http_port,
                    start_server=start_server,
                )
            )
        except Exception as exc:
            log.warning("⚠️ Workspace setup failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def get_public_key(self, workspace_id: str) -> Result[str]:
        try:
            r = WorkspaceGetPublicKeyTool().execute(workspace=workspace_id)
        except (WorkspaceError, ValueError) as exc:
            return Result.failure(str(exc))
        except Exception as exc:
            log.warning("⚠️ Workspace public key read failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(r.public_key_b64)

    def regenerate_key(self, workspace_id: str) -> Result[str]:
        try:
            r = WorkspaceRegenerateKeyTool().execute(workspace=workspace_id)
        except (WorkspaceError, ValueError) as exc:
            return Result.failure(str(exc))
        except Exception as exc:
            log.warning("⚠️ Workspace key regenerate failed — HiroAdmin · workspaces", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(r.public_key_b64)

    def open_folder(self, folder_path: str) -> Result[None]:
        import os
        import platform
        import subprocess

        trimmed = folder_path.strip()
        if not trimmed:
            return Result.failure("Folder path not available.")
        try:
            # Resolve + normalize so Explorer on Windows gets a real directory path
            # (forward slashes like D:/foo often open Documents instead).
            resolved = Path(trimmed).expanduser().resolve()
        except OSError as exc:
            return Result.failure(f"Folder not found: {trimmed} ({exc})")
        if not resolved.is_dir():
            return Result.failure(f"Folder not found: {trimmed}")
        try:
            system = platform.system()
            if system == "Windows":
                os.startfile(resolved)  # noqa: S606
            elif system == "Darwin":
                subprocess.Popen(["open", str(resolved)], start_new_session=True)  # noqa: S603
            else:
                subprocess.Popen(["xdg-open", str(resolved)], start_new_session=True)  # noqa: S603
        except Exception as exc:
            log.warning("⚠️ Open folder failed — HiroAdmin · workspaces", folder=str(resolved), error=str(exc), exc_info=True)
            return Result.failure(f"Could not open folder: {exc}")
        return Result.success(None)
