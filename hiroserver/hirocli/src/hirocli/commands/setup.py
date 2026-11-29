"""``hiro setup``: every setup item of the core and its apps, and filling a needed one (Onboarding, phase 3).

A thin layer over the setup tools (tools/setup_items.py), the same ones the admin uses, so both list the same items.
While Hiro runs, both go through it (its ``/invoke``), so the apps are asked too; without it, the core's items only.

A value is given as ``--set key=value``, or asked for; a secret (a key, a password) is always asked for, hidden, and
never taken from the command line, where the shell's history would keep it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional

import typer
from hiro_channel_sdk.offers import FIELD_SECRET, PICKED_KINDS, SETUP_NEEDED
from hiro_commons.log import Logger
from hiro_commons.process import is_running, read_pid
from rich.console import Console
from rich.table import Table

from ..constants import PID_FILENAME
from ..domain.workspace import WorkspaceError, resolve_workspace

log = Logger.get("CLI.SETUP")

_WORKSPACE_HELP = "Workspace name or id (default: registry default)."
CORE = "hiroleague"


def _workspace(console: Console, workspace: str | None) -> tuple[str, Path]:
    try:
        entry, _ = resolve_workspace(workspace)
    except WorkspaceError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    return entry.id, Path(entry.path)


def _running(path: Path) -> bool:
    return is_running(read_pid(path, PID_FILENAME))


def _call(console: Console, path: Path, tool: str, params: dict[str, Any]) -> dict[str, Any]:
    """The setup tool, through the running Hiro when it runs (so its apps answer too), else here."""
    from dataclasses import asdict

    from ..domain.workspace_server_client import post_invoke_sync
    from ..services.setup.core_items import SetupError
    from ..tools.setup_items import SetupFillTool, SetupListTool

    try:
        if _running(path):
            return post_invoke_sync(path, tool, params)
        local = SetupListTool() if tool == "setup_list" else SetupFillTool()
        return asdict(local.execute(**params))
    except (SetupError, WorkspaceError, RuntimeError) as exc:  # their words are for people
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc


def _mark(item: dict[str, Any]) -> str:
    return "[green]done[/green]" if item["done"] else ("[yellow]needed[/yellow]" if item["level"] == SETUP_NEEDED
                                                        else "[dim]not yet[/dim]")


def _print_list(console: Console, listed: dict[str, Any]) -> None:
    for source in listed["sources"]:
        if source["error"]:
            console.print(f"[bold]{source['title']}[/bold]: [red]{source['error']}[/red]")
            continue
        if not source["items"]:
            continue
        table = Table(title=source["title"], show_header=True, title_justify="left")
        table.add_column("Item", style="bold")
        table.add_column("For")
        table.add_column("State")
        table.add_column("Set with")
        table.add_column("ID", style="dim")
        for item in source["items"]:
            app = "" if source["name"] == CORE else f" --app {source['name']}"
            how = f"hiro setup fill {item['id']}{app}" if item["fields"] else f"its page: {item['link']['path']}"
            table.add_row(item["title"], item["group"], _mark(item), how, item["id"])
        console.print(table)
    if listed["note"]:
        console.print(f"[dim]{listed['note']}[/dim]")
    left = listed["needed_left"]
    console.print("[green]Every needed item is done.[/green]" if not left
                  else f"[yellow]{left} needed item{'s' if left != 1 else ''} left.[/yellow]")


def _find(console: Console, listed: dict[str, Any], item_id: str, app: str) -> dict[str, Any]:
    wanted = (app or CORE).lower()
    for source in listed["sources"]:
        if source["name"].lower() != wanted:
            continue
        for item in source["items"]:
            if item["id"] == item_id:
                return item
        console.print(f"[red]{source['title']} has no setup item {item_id!r} (hiro setup lists them).[/red]")
        raise typer.Exit(1)
    console.print(f"[red]{app} isn't connected to Hiro now (hiro setup lists what is).[/red]")
    raise typer.Exit(1)


def _given(console: Console, pairs: list[str], fields: dict[str, dict[str, Any]]) -> dict[str, str]:
    values: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            console.print(f"[red]--set takes key=value, not {pair!r}.[/red]")
            raise typer.Exit(1)
        if fields.get(key, {}).get("kind") == FIELD_SECRET:
            console.print(f"[red]{fields[key]['label']} is a secret: it is asked for, hidden, never typed on the "
                          "command line.[/red]")
            raise typer.Exit(1)
        values[key.strip()] = value
    return values


def _ask(console: Console, f: dict[str, Any]) -> str:
    """One value, asked in the terminal: a secret hidden, a choice by its options."""
    if not sys.stdin.isatty():
        console.print(f"[red]{f['label']} is asked for in a terminal; run this in one, or give it with --set "
                      f"{f['key']}=… (a secret can't be).[/red]")
        raise typer.Exit(1)
    if f["kind"] in PICKED_KINDS:
        for o in f["options"]:
            console.print(f"  [bold]{o['value']}[/bold]  {o['label']}")
    optional = "" if f["required"] else " (Enter: none)"
    return typer.prompt(f"{f['label']}{optional}", default="" if not f["required"] else None,
                        hide_input=f["kind"] == FIELD_SECRET, show_default=False)


def register(setup_app: typer.Typer, console: Console) -> None:
    """Register ``hiro setup``."""

    @setup_app.callback(invoke_without_command=True)
    def setup_list(
        ctx: typer.Context,
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """List every setup item of the core and its apps, needed or optional, and whether it is done."""
        if ctx.invoked_subcommand is not None:
            return
        wid, path = _workspace(console, workspace)
        _print_list(console, _call(console, path, "setup_list", {"workspace": wid}))

    @setup_app.command("fill")
    def setup_fill(
        item: str = typer.Argument(..., help="The item's id (hiro setup lists them)."),
        app: str = typer.Option("", "--app", help="The app it is in (its name, e.g. home); none = the core's."),
        set_: list[str] = typer.Option([], "--set", help="A value as key=value (repeat); the rest is asked."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Fill one setup item: each value is checked, and saved only when every check passes."""
        wid, path = _workspace(console, workspace)
        found = _find(console, _call(console, path, "setup_list", {"workspace": wid}), item, app)
        if not found["fields"]:
            console.print(f"{found['title']} is set on its page in the admin: {found['link']['path']}")
            raise typer.Exit(1)
        fields = {f["key"]: f for f in found["fields"]}
        values = _given(console, set_, fields)
        for f in found["fields"]:
            if f["key"] not in values:
                values[f["key"]] = _ask(console, f)
        log.info("hiro setup fill", item=item, app=app or CORE)  # never the values
        out = _call(console, path, "setup_fill", {"item": item, "values": values, "app": app, "workspace": wid})
        if not out["saved"]:
            label = fields.get(out["field"], {}).get("label", out["field"])
            console.print(f"[red]Not saved.[/red] {label}: {out['fix']}")
            raise typer.Exit(1)
        console.print(f"[green]{out['title']}: saved.[/green]" + ("" if out["done"] else " It isn't done yet."))
        if out.get("next"):
            console.print(f"Next: {out['next']['words']} ({out['next']['link']['path']} in the admin)")
