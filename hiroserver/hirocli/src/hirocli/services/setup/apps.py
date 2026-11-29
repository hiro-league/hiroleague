"""Each connected app's setup items, asked live (``extension.setup``), and filling one (``extension.setup_save``): the
one way the setup tools and the admin's Extensions page ask the apps. Never kept: an item's state is the app's.

An app from before ``extension.setup`` answers ``method_not_found``: it has nothing to set. An app that is away, slow
or answers something unreadable is said in words, and the others still answer.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.constants import METHOD_EXTENSION_SETUP, METHOD_EXTENSION_SETUP_SAVE
from hiro_channel_sdk.offers import SetupItem, SetupSaved
from hiro_commons.log import Logger
from pydantic import ValidationError

log = Logger.get("SETUP.APPS")

SETUP_TIMEOUT_S = 5.0  # someone is waiting with the page or the terminal open
# A save may check the app's system (Home Assistant answers its token) before it answers.
SAVE_TIMEOUT_S = 30.0


@dataclass
class AppItems:
    """One app's answer: its items, or what went wrong in words."""

    extension_id: str
    name: str
    items: list[SetupItem] = field(default_factory=list)
    error: str = ""


def connected_apps(manager: Any) -> dict[str, str]:
    """The apps connected now: {extension id: its name}."""
    return {eid: str(s.get("name") or eid) for eid, s in manager.snapshot().items()}


async def _ask(manager: Any, extension_id: str, name: str) -> AppItems:
    try:
        answer = await manager.request(extension_id, METHOD_EXTENSION_SETUP, {}, timeout=SETUP_TIMEOUT_S)
    except ExtensionRequestError as exc:
        if exc.code == "method_not_found":
            return AppItems(extension_id, name)  # from before setup items: nothing to set
        log.warning(f"⚠️ Setup items not read — {name}", code=exc.code, error=exc.message)
        return AppItems(extension_id, name, error=exc.message)  # shown beside the app's name
    except TimeoutError:
        log.warning(f"⚠️ Setup items not read — {name} · timeout", timeout_s=SETUP_TIMEOUT_S)
        return AppItems(extension_id, name, error="It didn't answer in time.")
    try:
        items = [SetupItem.model_validate(raw) for raw in (answer or {}).get("items") or []]
    except ValidationError as exc:
        log.warning(f"⚠️ Setup items unreadable — {name}", error=str(exc))
        return AppItems(extension_id, name, error="Its setup items can't be read: it may need an update.")
    return AppItems(extension_id, name, items)


async def ask_apps(manager: Any) -> list[AppItems]:
    """Every connected app's items, asked at once."""
    apps = connected_apps(manager)
    return list(await asyncio.gather(*(_ask(manager, eid, name) for eid, name in apps.items())))


def find_app(manager: Any, app: str) -> tuple[str, str] | None:
    """A connected app by its name (``home``) or extension id: (extension id, name), or None."""
    wanted = app.strip().lower()
    return next(((eid, name) for eid, name in connected_apps(manager).items()
                 if wanted in (eid.lower(), name.lower())), None)


async def save_app_item(manager: Any, extension_id: str, name: str, item_id: str,
                        values: dict[str, str]) -> SetupSaved:
    """Fill one of an app's items: the app checks and saves (``extension.setup_save``). Its refusal of a value is an
    answer (saved false); its refusal of the ask itself, or no answer, is a ValueError in words."""
    try:
        answer = await manager.request(extension_id, METHOD_EXTENSION_SETUP_SAVE, {"id": item_id, "values": values},
                                       timeout=SAVE_TIMEOUT_S)
    except ExtensionRequestError as exc:
        if exc.code == "method_not_found":
            raise ValueError(f"{name} can't be set up from here yet: it needs an update.") from exc
        raise ValueError(f"{name} didn't save it: {exc.message}") from exc
    except TimeoutError as exc:
        raise ValueError(f"{name} didn't answer in time; it may have saved it. List the items again to see.") from exc
    try:
        return SetupSaved.model_validate(answer)
    except ValidationError as exc:
        raise ValueError(f"{name}'s answer can't be read: it may need an update.") from exc
