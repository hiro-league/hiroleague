"""Each connected app's setup items, asked live (``extension.setup``), and filling one (``extension.setup_save``): the
one way the setup tools and the admin's Extensions page ask the apps. Never kept: an item's state is the app's.

An app from before ``extension.setup`` answers ``method_not_found``: it has nothing to set. An app that is away, slow
or answers something unreadable is said in words, and the others still answer.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.constants import METHOD_EXTENSION_SETUP, METHOD_EXTENSION_SETUP_SAVE
from hiro_channel_sdk.offers import FIELD_AI, SetupItem, SetupSaved
from hiro_commons.log import Logger
from pydantic import ValidationError

from ...domain.credential_store import CredentialStore
from ...domain.extensions import get_paired_extension
from ...domain.workspace import workspace_id_for_path
from ..ai_ask import extension_use_map, profile_rows
from ..plans import ops as plans_ops
from .app_picks import NEW, new_profile, signed_in_tools, with_picks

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


async def ask_apps(manager: Any, workspace_path: Path, prefs: Any) -> list[AppItems]:
    """Every connected app's items, asked at once, each AI pick of a use filled from the core (app_picks). `prefs` is
    the workspace's live preferences (``preferences_runtime_for``), handed in by the caller."""
    apps = connected_apps(manager)
    answers = list(await asyncio.gather(*(_ask(manager, eid, name) for eid, name in apps.items())))
    return await asyncio.to_thread(_with_core_picks, answers, workspace_path, prefs)


def _has_picks(app: AppItems) -> bool:
    return any(f.kind == FIELD_AI and f.use for i in app.items for f in i.fields)


def _with_core_picks(apps: list[AppItems], workspace_path: Path, runtime: Any) -> list[AppItems]:
    """Each app's use fields with the core's options and picks; only an app that has some costs a read."""
    if not any(_has_picks(a) for a in apps):
        return apps
    prefs = runtime.current
    wid = workspace_id_for_path(workspace_path)
    profiles = profile_rows(workspace_path, prefs, CredentialStore(workspace_path, wid) if wid is not None else None)
    tools = signed_in_tools(plans_ops.all_status(workspace_path)["tools"])
    for app in apps:
        if not _has_picks(app):
            continue
        paired = get_paired_extension(workspace_path, app.extension_id)
        uses = {u["id"]: u for u in (paired.declared_uses() if paired else [])}
        picks = extension_use_map(prefs, app.name)
        app.items = [with_picks(i, uses, profiles, tools, picks) for i in app.items]
    return apps


async def read_app_item(manager: Any, workspace_path: Path, prefs: Any, extension_id: str, name: str,
                        item_id: str) -> SetupItem | None:
    """One of an app's items as the owner sees it now (asked again, so a save checks what is true); None when the app
    has no such item. Raises ValueError in words when the app can't answer."""
    answer = await _ask(manager, extension_id, name)
    if answer.error:
        raise ValueError(f"{name} didn't list its items: {answer.error}")
    [answer] = await asyncio.to_thread(_with_core_picks, [answer], workspace_path, prefs)
    return next((i for i in answer.items if i.id == item_id), None)


def save_picks(workspace_path: Path, runtime: Any, name: str, picks: dict[str, str]) -> None:
    """Keep an app's AI picks in the core's ai.uses (``<app>:<use>``; "" clears one), through the live preferences
    (`runtime`). A signed-in plan tool picked before it had a profile gets one first (app_picks.new_profile)."""
    if not picks:
        return
    edits: dict[str, Any] = {}
    for use, value in picks.items():
        if value.startswith(NEW):
            tool = next((t for t in signed_in_tools(plans_ops.all_status(workspace_path)["tools"])
                         if t.id == value[len(NEW):]), None)
            if tool is None:
                raise ValueError(f"{value[len(NEW):]} isn't signed in any more: sign it in again.")
            pid, fields = new_profile(tool)
            if pid not in runtime.current.ai.profiles:
                edits[f"ai.profiles.{pid}"] = fields
            value = pid
        edits[f"ai.uses.{name}:{use}"] = value or None
    runtime.update_many(edits)
    log.info(f"✅ AI picked for {name} — " + ", ".join(f"{u}: {v or 'none'}" for u, v in picks.items()))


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
