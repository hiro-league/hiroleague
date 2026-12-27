"""People routes: the family list, its roles and admin sign-ins (the plan's Phase 6).

Thin over the people tools (tools/people.py), for the selected workspace. A refused
change comes back as ``ok: false`` with the reason for people.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
from hiro_commons.log import Logger
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.photo_decode import _decode_photo_data_url
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.admin_svelte.routes.auth import cookie_name
from hirocli.domain.admin_sign_in import session_hash
from hirocli.domain.people import PeopleError
from hirocli.domain.people_photos import photo_path
from hirocli.domain.workspace import WorkspaceError, resolve_workspace
from hirocli.admin_svelte.routes.extensions import _live_manager
from hirocli.admin.features.extensions.service import ExtensionService
from hirocli.tools.people import (
    AccessListTool,
    PeopleListTool,
    PersonAddTool,
    PersonPhotoRemoveTool,
    PersonPhotoTool,
    PersonRemoveTool,
    PersonSignInRemoveTool,
    PersonSignInTool,
    PersonUpdateTool,
    RoleAddTool,
    RoleAdminTool,
    RoleAdminViewTool,
    RoleRemoveTool,
    RoleRenameTool,
    RoleRightsTool,
    RoleSaysTool,
)

log = Logger.get("ADMIN.PEOPLE")

people_router = APIRouter()


class PersonBody(BaseModel):
    name: str
    role_ids: list[str]  # every role they hold (Permissions phase 1)
    calls_them: str = ""
    whatsapp: str = ""
    whatsapp_reminders: bool = True
    hiro_writes_first: bool | None = None  # None = not chosen: an Owner yes, anyone else no
    replies_with: str = ""  # "" = as the house's setting says


class PersonPatch(BaseModel):
    name: str | None = None
    role_ids: list[str] | None = None
    calls_them: str | None = None
    whatsapp: str | None = None
    whatsapp_reminders: bool | None = None
    hiro_writes_first: bool | None = None
    replies_with: str | None = None


class PhotoBody(BaseModel):
    data_url: str


class SignInBody(BaseModel):
    sign_in: str
    password: str
    # Ground B phase 11: "Sign them out of their other browsers and apps", ticked by default: their other admin
    # sessions and their proofs given to apps end; their phones stay
    sign_out_others: bool = True


class RoleBody(BaseModel):
    name: str


class RoleAdminBody(BaseModel):
    admin: bool


class RoleSaysBody(BaseModel):
    says: str


class RoleRightsBody(BaseModel):
    rights: list[str]


async def _call(what: str, run: Callable[[], Any]) -> Any:
    """Run a people tool in a worker thread; a refused change is ``ok: false``."""
    try:
        result = await run_in_threadpool(run)
    except (PeopleError, WorkspaceError) as exc:
        return api_failure(str(exc))
    except Exception as exc:
        log.error(f"❌ People change failed — {what}", error=str(exc), exc_info=True)
        return api_failure(f"Couldn't {what}: {exc}")
    return asdict(result)


@people_router.get("/people")
async def list_people(workspace_id: WorkspaceIdDep) -> Any:
    return await _call("read the family list", lambda: PeopleListTool().execute(workspace=workspace_id))


@people_router.post("/people")
async def add_person(body: PersonBody, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "add the person",
        lambda: PersonAddTool().execute(
            name=body.name, role_ids=body.role_ids, calls_them=body.calls_them, whatsapp=body.whatsapp,
            whatsapp_reminders=body.whatsapp_reminders, hiro_writes_first=body.hiro_writes_first,
            replies_with=body.replies_with, workspace=workspace_id,
        ),
    )


@people_router.put("/people/{person_id}")
async def update_person(person_id: str, body: PersonPatch, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "save the person",
        lambda: PersonUpdateTool().execute(
            person=person_id,
            name=body.name,
            role_ids=body.role_ids,
            calls_them=body.calls_them,
            whatsapp=body.whatsapp,
            whatsapp_reminders=body.whatsapp_reminders,
            hiro_writes_first=body.hiro_writes_first,
            replies_with=body.replies_with, workspace=workspace_id,
        ),
    )


@people_router.delete("/people/{person_id}")
async def remove_person(person_id: str, workspace_id: WorkspaceIdDep) -> Any:
    return await _call("remove the person", lambda: PersonRemoveTool().execute(person=person_id, workspace=workspace_id))


@people_router.get("/people/{person_id}/photo")
async def person_photo(person_id: str, workspace_id: WorkspaceIdDep) -> Response:
    """Their photo. Its address carries which photo it is (``?v=``), so a browser keeps each one for good."""

    def find() -> Path | None:
        return photo_path(Path(resolve_workspace(workspace_id)[0].path), person_id)

    path = await run_in_threadpool(find)
    if path is None:
        return api_failure("They have no photo.", 404)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@people_router.put("/people/{person_id}/photo")
async def set_person_photo(person_id: str, body: PhotoBody, workspace_id: WorkspaceIdDep) -> Any:
    try:
        image = _decode_photo_data_url(body.data_url)
    except ValueError as exc:
        return api_failure(str(exc))
    return await _call(
        "save the photo",
        lambda: PersonPhotoTool().execute(
            person=person_id, photo_base64=base64.b64encode(image).decode("ascii"), workspace=workspace_id
        ),
    )


@people_router.delete("/people/{person_id}/photo")
async def remove_person_photo(person_id: str, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "remove the photo", lambda: PersonPhotoRemoveTool().execute(person=person_id, workspace=workspace_id)
    )


@people_router.put("/people/{person_id}/sign-in")
async def set_sign_in(person_id: str, body: SignInBody, workspace_id: WorkspaceIdDep, request: Request) -> Any:
    # The browser that sets it stays signed in, when it is that person's own
    keep = session_hash(request.cookies.get(cookie_name(request)))
    return await _call(
        "set the sign-in",
        lambda: PersonSignInTool().execute(
            person=person_id, sign_in=body.sign_in, password=body.password, workspace=workspace_id,
            sign_out_others=body.sign_out_others, keep_session=keep,
        ),
    )


@people_router.delete("/people/{person_id}/sign-in")
async def remove_sign_in(person_id: str, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "remove the sign-in", lambda: PersonSignInRemoveTool().execute(person=person_id, workspace=workspace_id)
    )


@people_router.post("/roles")
async def add_role(body: RoleBody, workspace_id: WorkspaceIdDep) -> Any:
    return await _call("add the role", lambda: RoleAddTool().execute(name=body.name, workspace=workspace_id))


@people_router.put("/roles/{role_id}")
async def rename_role(role_id: str, body: RoleBody, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "rename the role", lambda: RoleRenameTool().execute(role_id=role_id, name=body.name, workspace=workspace_id)
    )


@people_router.put("/roles/{role_id}/admin")
async def set_role_admin(role_id: str, body: RoleAdminBody, workspace_id: WorkspaceIdDep) -> Any:
    """Every core permission for the role, or none (the Roles page grants them one by one)."""
    return await _call(
        "switch the role", lambda: RoleAdminTool().execute(role_id=role_id, admin=body.admin, workspace=workspace_id)
    )


@people_router.get("/roles/{role_id}/admin-view")
async def role_admin_view(role_id: str, workspace_id: WorkspaceIdDep) -> Any:
    """Permissions phase 2: what the role opens in the admin ("View as" on Roles)."""
    return await _call("read what the role opens", lambda: RoleAdminViewTool().execute(role_id=role_id, workspace=workspace_id))


@people_router.delete("/roles/{role_id}")
async def remove_role(role_id: str, workspace_id: WorkspaceIdDep) -> Any:
    return await _call("remove the role", lambda: RoleRemoveTool().execute(role_id=role_id, workspace=workspace_id))


# Phase 9a: what each role may do, per source (HiroLeague and each extension).


@people_router.get("/people/access")
async def list_access(request: Request, workspace_id: WorkspaceIdDep) -> Any:
    """Every source with its features and rights (each extension marked connected or not), and every role's rights."""
    result = await _call("read what each role may do", lambda: AccessListTool().execute(workspace=workspace_id))
    # Step 1d fix: _call answers the data itself or the failure response; there is no {"ok", "data"}
    # envelope to read (this route raised KeyError 'ok', an HTTP 500 on People -> Roles).
    if isinstance(result, Response):
        return result
    workspace_path = await run_in_threadpool(ExtensionService().workspace_path, workspace_id)
    manager = _live_manager(request, workspace_path)
    live = manager.snapshot() if manager is not None else {}
    for source in result["sources"]:
        source["connected"] = source["kind"] == "core" or source["extension_id"] in live
    return result


@people_router.put("/roles/{role_id}/says")
async def set_role_says(role_id: str, body: RoleSaysBody, workspace_id: WorkspaceIdDep) -> Any:
    return await _call(
        "save what the role is for", lambda: RoleSaysTool().execute(role_id=role_id, says=body.says, workspace=workspace_id)
    )


@people_router.put("/roles/{role_id}/rights/{source}")
async def set_role_rights(
    role_id: str, source: str, body: RoleRightsBody, workspace_id: WorkspaceIdDep
) -> Any:
    return await _call(
        "save the role's rights",
        lambda: RoleRightsTool().execute(role_id=role_id, source=source, rights=body.rights, workspace=workspace_id),
    )
