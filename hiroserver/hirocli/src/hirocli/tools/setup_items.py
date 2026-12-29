"""The setup tools (Onboarding, phase 3): every setup item of the core and its connected apps, and filling one — one
operation for ``hiro setup`` and the admin (cli and http; never the agent: a key or a password is no chat's).

Their names aren't ``setup``: that is the workspace's own setup (``SetupTool``, ``hiro workspaces setup``).

The apps are live connections in the running server, so their items come only through it (``execute_async``, the
server's ``/invoke``). Without the server the core's items still list and fill (``execute``), and the answer says
the apps weren't asked. A value is never sent back: an item's secret fields carry no value.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_channel_sdk.offers import FIELD_AI, SETUP_NEEDED, SetupItem, SetupSaved, check_values, refused
from hiro_commons.logging_foundation import story

from ..domain.workspace import resolve_workspace
from ..runtime import stories
from ..runtime.preferences_runtime import PreferencePathError, preferences_runtime_for
from ..services.setup.app_picks import split_values
from ..services.setup.apps import ask_apps, find_app, read_app_item, save_app_item, save_picks
from ..services.setup.core_items import Context, SetupError, fill, read_items
from .base import Tool, ToolParam
from .extension import live_extension_manager

CORE = "hiroleague"  # the core's own items, as a source
CORE_TITLE = "HiroLeague"
NOT_RUNNING = "Hiro isn't running here, so its apps weren't asked (start it: hiro start)."

_WORKSPACE = ToolParam(str, "Workspace name or id (default: the registry's default)", required=False)


def _context(workspace: str | None) -> Context:
    entry, _ = resolve_workspace(workspace)
    return Context(workspace_id=entry.id, path=Path(entry.path))


def _source(name: str, title: str, items: list[SetupItem], error: str = "") -> dict[str, Any]:
    return {"name": name, "title": title, "items": [i.model_dump() for i in items], "error": error}


@dataclass
class SetupListResult:
    # One entry per owner of items, the core first: {name, title, items: [SetupItem], error}
    sources: list[dict[str, Any]] = field(default_factory=list)
    needed_left: int = 0  # needed items not done yet, across every source
    note: str = ""


def _listed(sources: list[dict[str, Any]], note: str = "") -> SetupListResult:
    left = sum(1 for s in sources for i in s["items"] if i["level"] == SETUP_NEEDED and not i["done"])
    return SetupListResult(sources=sources, needed_left=left, note=note)


def _manager_for(runtime: Any, ctx: Context) -> Any:
    """The running ExtensionManager when it serves this workspace, else None. ``runtime`` is what the server's
    ``/invoke`` attaches (it holds the server as ``comm_manager.ctx``) or the server itself (an admin route's)."""
    return live_extension_manager(runtime, ctx.path)


class SetupListTool(Tool):
    runtime = True
    surfaces = frozenset({"cli", "http"})
    name = "setup_list"
    description = (
        "List every setup item of the core and its connected apps, each needed or optional, with whether it is done "
        "(read from what is stored), the values it takes (never a secret's) and its page"
    )
    params = {"workspace": _WORKSPACE}

    def attach_runtime(self, ctx: Any) -> None:
        # Reason: the apps are live connections in the running server (ExtensionManager).
        self._runtime = ctx

    def execute(self, workspace: str | None = None) -> SetupListResult:
        """Without the server: the core's items only."""
        ctx = _context(workspace)
        return _listed([_source(CORE, CORE_TITLE, read_items(ctx))], NOT_RUNNING)

    async def execute_async(self, workspace: str | None = None) -> SetupListResult:
        ctx = await asyncio.to_thread(_context, workspace)
        core = _source(CORE, CORE_TITLE, await asyncio.to_thread(read_items, ctx))
        manager = _manager_for(getattr(self, "_runtime", None), ctx)
        if manager is None:
            return _listed([core], NOT_RUNNING)
        prefs = preferences_runtime_for(ctx.path)
        apps = [_source(a.name, a.name, a.items, a.error) for a in await ask_apps(manager, ctx.path, prefs)]
        return _listed([core, *apps])


@dataclass
class SetupFillResult:
    source: str  # hiroleague, or the app's name
    item: str
    title: str
    saved: bool
    done: bool
    field: str = ""  # the field at fault when not saved
    fix: str = ""  # what to fix, in words
    said: str = ""  # what was set, in words ("Hiro chats with GPT-6.1 Sol"); never a secret
    next: dict[str, Any] | None = None  # what to try once it is done: {words, link}


def _check_values(values: Any) -> dict[str, str]:
    if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()):
        raise SetupError("The values are given as text, by their keys (setup_list shows each item's keys).")
    return values


def _outcome_title(title: str, saved: SetupSaved) -> str:
    if saved.saved:
        return f"{title}: saved" + ("" if saved.done else ", not done yet")
    return f"{title}: not saved, {saved.field or 'its values'}"


class SetupFillTool(Tool):
    runtime = True
    surfaces = frozenset({"cli", "http"})
    name = "setup_fill"
    description = (
        "Fill one setup item of the core or of a connected app with its values: each is checked, and saved only when "
        "every check passes; else the field at fault and what to fix. Never answers a value back"
    )
    params = {
        "item": ToolParam(str, "The item's id (setup_list)"),
        "values": ToolParam(dict, "The item's values by key, as text"),
        "app": ToolParam(str, "The app the item is in (its name, e.g. home); empty = the core's", required=False),
        "workspace": _WORKSPACE,
    }

    def attach_runtime(self, ctx: Any) -> None:
        self._runtime = ctx

    def execute(self, item: str, values: dict, app: str | None = None,
                workspace: str | None = None) -> SetupFillResult:
        """Without the server: the core's items only."""
        if (app or "").strip() and app.strip().lower() != CORE:
            raise SetupError(f"Hiro isn't running here, so {app}'s items can't be set: start it (hiro start).")
        return self.fill_core(_context(workspace), item, _check_values(values))

    async def execute_async(self, item: str, values: dict, app: str | None = None,
                            workspace: str | None = None) -> SetupFillResult:
        values = _check_values(values)
        ctx = await asyncio.to_thread(_context, workspace)
        if not (app or "").strip() or app.strip().lower() == CORE:
            return await asyncio.to_thread(self.fill_core, ctx, item, values)
        manager = _manager_for(getattr(self, "_runtime", None), ctx)
        found = find_app(manager, app) if manager is not None else None
        if found is None:
            raise SetupError(f"{app} isn't connected to Hiro now, so its items can't be set (hiro extension list).")
        extension_id, name = found
        with stories.started(stories.SETUP, "setup.fill", title=f"{name}: {item}", area="SETUP", item=item,
                             source=name):
            saved, title = await self._fill_app(manager, ctx.path, extension_id, name, item, values)
            story.retitle(_outcome_title(f"{name} {title}", saved))
        return SetupFillResult(source=name, item=item, title=title, saved=saved.saved, done=saved.done,
                               field=saved.field, fix=saved.fix, said=saved.said)

    @staticmethod
    async def _fill_app(manager: Any, workspace_path: Path, extension_id: str, name: str, item_id: str,
                        values: dict[str, str]) -> tuple[SetupSaved, str]:
        """An app's item: the SDK's rules over all of it, then the app checks and saves its own fields
        (``extension.setup_save``), and only then the core keeps its AI picks (app_picks). Answers the outcome and the
        item's title."""
        prefs = preferences_runtime_for(workspace_path)
        try:
            read = await read_app_item(manager, workspace_path, prefs, extension_id, name, item_id)
        except ValueError as exc:
            raise SetupError(str(exc)) from exc
        if read is None:
            raise SetupError(f"{name} has no setup item {item_id!r} (setup_list shows its items).")
        if (wrong := check_values(read.fields, values)) is not None:
            return wrong, read.title
        own, picks = split_values(read, values)
        if any(not (f.kind == FIELD_AI and f.use) for f in read.fields):
            try:
                saved = await save_app_item(manager, extension_id, name, item_id, own)
            except ValueError as exc:
                raise SetupError(str(exc)) from exc
            if not saved.saved or not picks:
                return saved, read.title
        try:
            await asyncio.to_thread(save_picks, workspace_path, prefs, name, picks)
        except (ValueError, PreferencePathError) as exc:
            # The profile or the pick the preferences refused: said on the pick's field, nothing else undone.
            key = next((f.key for f in read.fields if f.use in picks), "")
            return refused(key, str(exc).splitlines()[-1]), read.title
        after = await read_app_item(manager, workspace_path, prefs, extension_id, name, item_id)
        return SetupSaved(saved=True, done=bool(after and after.done)), read.title

    @staticmethod
    def fill_core(ctx: Context, item: str, values: dict[str, str]) -> SetupFillResult:
        """One of the core's items, filled in its own story (the admin's setup link makes the owner with it)."""
        with stories.started(stories.SETUP, "setup.fill", title=item, area="SETUP", item=item, source=CORE):
            read, saved = fill(ctx, item, values)
            story.retitle(_outcome_title(read.title, saved))
        nxt = read.next.model_dump() if read.next is not None and saved.done else None
        return SetupFillResult(source=CORE, item=item, title=read.title, saved=saved.saved, done=saved.done,
                               field=saved.field, fix=saved.fix, said=saved.said, next=nxt)


# --- the welcome wizard (Onboarding, phase 4): the setup link, the AI providers, the model for each thing -------------


@dataclass
class SetupLinkResult:
    url: str  # http://<core name>.local/welcome#<code>: it makes its opener the owner, once


class SetupLinkTool(Tool):
    surfaces = frozenset({"cli"})
    name = "setup_link"
    description = (
        "Make a new setup link (it replaces any other): opening it makes its opener the owner, once. Only while "
        "nobody is the owner"
    )
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> SetupLinkResult:
        from ..domain.config import load_config
        from ..services.setup.link import make_link

        ctx = _context(workspace)
        config = load_config(ctx.path)
        return SetupLinkResult(url=make_link(ctx.path, config.admin_port, config.site_domain(), front_door=None))


@dataclass
class SetupFoundResult:
    # The providers whose key the install found and the core holds: {provider_id, name, env} (never a key)
    found: list[dict[str, Any]] = field(default_factory=list)
    # The providers already kept, in order (a wizard opened again shows them)
    kept: list[str] = field(default_factory=list)


class SetupFoundTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_found"
    description = (
        "The AI providers whose key the install found in its terminal (with the person's yes) and the core holds for "
        "setup to pick, and where each was found (never the key); and the providers already kept"
    )
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> SetupFoundResult:
        from dataclasses import asdict

        from ..services.setup import providers

        ctx = _context(workspace)
        return SetupFoundResult(found=[asdict(f) for f in providers.found(ctx)], kept=providers.configured(ctx))


@dataclass
class SetupWhatsNewResult:
    version: str  # the core's version now
    # The releases the owner hasn't seen the notes of, newest first: {version, when, changes: [{kind, items}]}
    notes: list[dict[str, Any]] = field(default_factory=list)


class SetupWhatsNewTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_whats_new"
    description = (
        "What's new in the core since the owner last saw it: the Core part of each release's notes, newest first. "
        "Asked first on a workspace, nothing is new"
    )
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> SetupWhatsNewResult:
        from dataclasses import asdict

        from .. import __version__
        from ..domain import whats_new

        ctx = _context(workspace)
        return SetupWhatsNewResult(version=__version__, notes=[asdict(r) for r in whats_new.unseen(ctx.path)])


class SetupWhatsNewSeenTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_whats_new_seen"
    description = "The owner saw what's new in the core up to this version: it shows no more"
    params = {"version": ToolParam(str, "The core's version whose notes were seen"), "workspace": _WORKSPACE}

    def execute(self, version: str, workspace: str | None = None) -> dict[str, str]:
        from ..domain import whats_new

        whats_new.mark_seen(_context(workspace).path, version)
        return {"version": version}


@dataclass
class SetupProvidersResult:
    saved: bool
    refused: dict[str, str] = field(default_factory=dict)  # what is wrong, by provider (nothing kept then)
    kept: list[str] = field(default_factory=list)


class SetupProvidersTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_providers"
    description = (
        "Keep the AI providers picked: those whose key the install found, and those added with their key or address. "
        "Each is checked with its provider first; one that fails keeps nothing, and says why. The keys found and not "
        "picked are deleted once the picks are kept"
    )
    params = {
        "found": ToolParam(list, "The providers whose key the install found, to keep (their ids)", required=False),
        "added": ToolParam(list, "The providers added: {provider_id, api_key, account_id, base_url}", required=False),
        "workspace": _WORKSPACE,
    }

    def execute(self, found: list | None = None, added: list | None = None,
                workspace: str | None = None) -> SetupProvidersResult:
        from ..services.setup import providers

        ctx = _context(workspace)
        picks = [providers.Added(**{k: str(v or "") for k, v in a.items()
                                    if k in ("provider_id", "api_key", "account_id", "base_url")})
                 for a in (added or []) if isinstance(a, dict) and a.get("provider_id")]
        names = ", ".join([*[a.provider_id for a in picks], *[str(f) for f in found or []]]) or "none"
        with stories.started(stories.SETUP, "setup.fill", title=f"AI providers: {names}", area="SETUP",
                             item="providers", source=CORE):
            saved = providers.save(ctx, [str(f) for f in found or []], picks)
            story.retitle(f"AI providers: {'saved' if saved.saved else 'not saved'}")
        return SetupProvidersResult(saved=saved.saved, refused=saved.refused, kept=saved.kept)


@dataclass
class SetupModelsResult:
    chat: str | None = None
    memory: str | None = None
    listen: str | None = None
    memory_locked: bool = False  # memory keeps what it learns with its model already
    voice: str | None = None  # the voice Hiro speaks with; None = off
    voices: list[dict[str, str]] = field(default_factory=list)  # those to pick from: value, label, provider_id


class SetupModelsTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_models"
    description = (
        "The model for each thing Hiro does, as the welcome wizard shows it: the one picked when its provider is still "
        "kept, else the first kept provider's recommended one, else none"
    )
    params = {"workspace": _WORKSPACE}

    def execute(self, workspace: str | None = None) -> SetupModelsResult:
        from dataclasses import asdict

        from ..services.setup import models

        return SetupModelsResult(**asdict(models.suggested(_context(workspace))))


@dataclass
class SetupModelsSaveResult:
    said: str  # what was set, in words


class SetupModelsSaveTool(Tool):
    surfaces = frozenset({"http"})
    name = "setup_models_save"
    description = (
        "Save the model for each thing Hiro does: chat (needed), memory, listening and its voice (empty: off for now). Each must "
        "be a kept provider's; memory that has its model keeps it"
    )
    params = {
        "chat": ToolParam(str, "The model Hiro chats with"),
        "memory": ToolParam(str, "The model memory keeps what Hiro learns with (empty: memory off for now)",
                            required=False),
        "listen": ToolParam(str, "The model Hiro listens with (empty: off for now)", required=False),
        "voice": ToolParam(str, "The voice Hiro speaks with, as setup_models lists them (empty: off for now)",
                           required=False),
        "workspace": _WORKSPACE,
    }

    def execute(self, chat: str, memory: str | None = None, listen: str | None = None,
                voice: str | None = None, workspace: str | None = None) -> SetupModelsSaveResult:
        from ..services.setup import models

        ctx = _context(workspace)
        with stories.started(stories.SETUP, "setup.fill", title="AI models", area="SETUP", item="models",
                             source=CORE):
            try:
                said = models.save(ctx, chat, memory or None, listen or None, voice or None)
            except models.ModelsError:
                story.retitle("AI models: not saved")
                raise
            story.retitle("AI models: saved")
        return SetupModelsSaveResult(said=said)
