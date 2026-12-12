"""FastAPI dependencies for the Svelte admin API."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from hiro_commons.log import Logger

from hirocli.admin_svelte.workspace_ctx import _hosting_workspace_id
from hirocli.domain.talkers import is_owner

log = Logger.get("ADMIN.RULES")


def _own_workspace_id() -> str | None:
    """The workspace every admin route acts on: its own core's (Ground B, phase 12). A request names none: the
    admin's workspace picker wrote another workspace's data from this core's process."""
    return _hosting_workspace_id()


WorkspaceIdDep = Annotated[str | None, Depends(_own_workspace_id)]


def owner_for_another(request: Request, workspace_id: str) -> None:
    """Starting, stopping or changing another workspace's core is an action on the machine: the owner's alone (a
    person's roles are this workspace's)."""
    if workspace_id == _hosting_workspace_id():
        return
    person = getattr(request.state, "admin_person", None)
    if person is not None and not is_owner(person):
        log.warning(f"⚠️ Another workspace refused — {person.name}", workspace_id=workspace_id)
        raise HTTPException(status_code=403, detail="Only an owner acts on another workspace.")
