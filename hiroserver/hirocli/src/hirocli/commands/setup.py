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


def _ask(console: Console, f: dict[str, Any], options: list[dict[str, Any]]) -> str:
    """One value, asked in the terminal: a secret hidden; a choice by number, among the options that apply, Enter taking
    the recommended one (marked, so nothing is picked unseen)."""
    if not sys.stdin.isatty():
        console.print(f"[red]{f['label']} is asked for in a terminal; run this in one, or give it with --set "
                      f"{f['key']}=… (a secret can't be).[/red]")
        raise typer.Exit(1)
    if f["kind"] not in PICKED_KINDS:
        optional = "" if f["required"] else " (Enter: none)"
        hint = f" ({f['placeholder']})" if f.get("placeholder") and f["kind"] != FIELD_SECRET else ""
        # A secret being set (a password) is typed twice, as the admin's form asks it
        return typer.prompt(f"{f['label']}{hint}{optional}", default="" if not f["required"] else None,
                            hide_input=f["kind"] == FIELD_SECRET, confirmation_prompt=bool(f.get("confirm")),
                            show_default=False)
    console.print(f"[bold]{f['label']}[/bold]")
    best = 0
    for n, o in enumerate(options, 1):
        mark = "  [green](recommended)[/green]" if o.get("recommended") else ""
        best = best or (n if o.get("recommended") else 0)
        console.print(f"  {n}. {o['label']}{mark}")
    while True:
        answer = typer.prompt("Pick a number" + (f" (Enter: {best})" if best else ""),
                              default=str(best) if best else None, show_default=False).strip()
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]["value"]
        console.print(f"[yellow]A number from 1 to {len(options)}.[/yellow]")


def _options_now(f: dict[str, Any], values: dict[str, str]) -> list[dict[str, Any]]:
    """The field's options that apply to the values given so far (offers.options_for, on the listed form)."""
    if not f.get("depends_on"):
        return f["options"]
    other = values.get(f["depends_on"], "")
    return [o for o in f["options"] if o.get("when", "") in ("", other)]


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
            if f["key"] in values:
                continue
            options = _options_now(f, values)
            if f["kind"] in PICKED_KINDS and not options:
                continue  # nothing to pick for what was given (a provider with no listening model)
            values[f["key"]] = _ask(console, f, options)
        log.info("hiro setup fill", item=item, app=app or CORE)  # never the values
        out = _call(console, path, "setup_fill", {"item": item, "values": values, "app": app, "workspace": wid})
        if not out["saved"]:
            label = fields.get(out["field"], {}).get("label", out["field"])
            console.print(f"[red]Not saved.[/red] {label}: {out['fix']}")
            raise typer.Exit(1)
        console.print(f"[green]{out['title']}: saved.[/green]" + ("" if out["done"] else " It isn't done yet."))
        if out.get("said"):
            console.print(out["said"])
        if out.get("next"):
            console.print(f"Next: {out['next']['words']} ({out['next']['link']['path']} in the admin)")

    @setup_app.command("link")
    def setup_link(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """A new setup link (it replaces any other): opening it makes you the owner, once. Only while nobody is."""
        from ..domain.setup_link import SetupLinkError
        from ..tools.setup_items import SetupLinkTool

        wid, _path = _workspace(console, workspace)
        log.info("hiro setup link")  # never the link: its code makes an owner
        try:
            url = SetupLinkTool().execute(workspace=wid).url
        except (SetupLinkError, PermissionError) as exc:
            words = str(exc) if isinstance(exc, SetupLinkError) else (
                "This terminal can't write Hiro's data: run it as the account that runs Hiro (or an administrator).")
            console.print(f"[red]{words}[/red]")
            raise typer.Exit(1) from exc
        console.print(f"Open this link to set Hiro up:\n\n  [bold cyan]{url}[/bold cyan]\n\n"
                      "[dim]It makes whoever opens it the owner, once. Any link made before it no longer works.[/dim]")
