"""The grid's pictures between the core and the apps (hiro_channel_sdk.pictures): the core asks an app for its picture
when the app declares one it doesn't keep, and any app asks the core for another's (``sites.picture``)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import METHOD_EXTENSION_PICTURE, METHOD_SITES_PICTURE
from hiro_channel_sdk.extension import ExtensionRequestError
from hiro_channel_sdk.pictures import AppPicture, PictureError
from hiro_commons.log import Logger

from ..domain import app_pictures
from ..domain.extension_keys import CORE_KEY
from ..domain.extensions import app_named
from .request_handler import EXTENSIONS_ONLY, RequestContext, RequestRefused

if TYPE_CHECKING:
    from .extension_manager import ExtensionManager

log = Logger.get("EXTENSIONS.PICTURES")


async def refresh(manager: ExtensionManager, workspace_path: Path, extension_id: str, info: dict[str, Any]) -> None:
    """Keep the picture a connected app declares: asked only when its hash isn't the one kept. One that can't be had
    leaves the picture before it; the app works all the same."""
    declared, name = str(info.get("picture") or ""), str(info.get("name") or "")
    kept = (await asyncio.to_thread(app_pictures.hashes, workspace_path)).get(extension_id, "")
    if declared == kept:
        return
    if not declared:
        await asyncio.to_thread(app_pictures.keep, workspace_path, extension_id, None)
        return
    try:
        picture = AppPicture.from_wire(await manager.request(extension_id, METHOD_EXTENSION_PICTURE))
    except (ExtensionRequestError, PictureError) as exc:
        log.warning(f"⚠️ An app's picture couldn't be read — {name}", error=str(exc), extension_id=extension_id)
        return
    await asyncio.to_thread(app_pictures.keep, workspace_path, extension_id, picture)
    log.info(f"✅ App picture kept — {name} · {len(picture.data) // 1024} KB", extension_id=extension_id)


def picture_named(workspace_path: Path, extension: str) -> AppPicture | None:
    """An app's picture by its name ("home"), or the core's; None when it has none."""
    if extension == CORE_KEY:
        return app_pictures.core_picture()
    app = app_named(workspace_path, extension)
    return app_pictures.read(workspace_path, app.extension_id) if app is not None else None


async def handle_sites_picture(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    picture = await asyncio.to_thread(picture_named, Path(ctx.server_ctx.workspace_path), str(params.get("extension") or ""))
    if picture is None:
        raise RequestRefused("not_found", "That app has no picture.")
    return picture.wire()


PICTURE_REQUEST_HANDLERS: tuple[tuple[str, Any, frozenset[str]], ...] = (
    (METHOD_SITES_PICTURE, handle_sites_picture, EXTENSIONS_ONLY),
)
