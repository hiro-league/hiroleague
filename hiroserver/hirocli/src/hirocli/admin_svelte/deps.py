"""FastAPI dependencies for the Svelte admin API."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from hiro_commons.log import Logger

from hirocli.admin_svelte.workspace_ctx import _hosting_workspace_id, _selected_workspace_id
from hirocli.domain.talkers import is_owner

log = Logger.get("ADMIN.RULES")

# Canonical header name for OpenAPI; HTTP is case-insensitive (admin SPA sends ``x-hiro-workspace``).
HIRO_WORKSPACE_HEADER = "X-Hiro-Workspace"


def _resolved_workspace_id(
    request: Request,
    x_hiro_workspace: str | None = Header(default=None, alias=HIRO_WORKSPACE_HEADER),
) -> str | None:
    """Resolved workspace id: header value if set, else hosting workspace. Only an owner names another workspace
    (Ground B): a person's roles are the hosting workspace's, so they held over any workspace a request named."""
    selected = _selected_workspace_id(x_hiro_workspace)
    hosting = _hosting_workspace_id()
    person = getattr(request.state, "admin_person", None)
    if selected != hosting and person is not None and not is_owner(person):
        log.warning(f"⚠️ Another workspace refused — {person.name}", workspace_id=selected)
        raise HTTPException(status_code=403, detail="Only an owner works on another workspace.")
    return selected


SelectedWorkspaceIdDep = Annotated[str | None, Depends(_resolved_workspace_id)]
