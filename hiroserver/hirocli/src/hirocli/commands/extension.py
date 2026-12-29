"""Extension subcommands — thin CLI layer over the extension tools.

Extensions are programs that run on their own (HomeHiro first) and sign in on the
workspace's extension socket. Pair one with ``hiro extension add``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import typer
from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime
from rich.console import Console
from rich.table import Table

from ..domain.workspace import WorkspaceError
from ..domain.workspace_server_client import run_tool

# Tool imports happen inside each command body to keep ``commands/app.py``
# import cheap on fast paths like ``hiro start``.

log = Logger.get("CLI.EXTENSION")

_WORKSPACE_HELP = "Workspace name (default: registry default)."


def _human(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        return human_datetime(datetime.fromisoformat(iso.replace("Z", "+00:00")))
    except ValueError:
        return iso


def register(extension_app: typer.Typer, console: Console) -> None:
    """Register extension commands."""
    from . import extension_install

    extension_install.register(extension_app, console)

    def _remove_installed(name: str, *, purge: bool, yes: bool, workspace: str | None) -> bool:
        """Remove an app the core installed (by its key, or its paired record's id); False when it isn't one."""
        import sys
        from pathlib import Path

        import httpx

        from ..domain.workspace import resolve_workspace
        from ..domain.workspace_server_client import CoreUnreachable, run_tool
        from ..tools.extension import ExtensionListTool
        from ..tools.extension_install import ExtensionInstallsTool

        try:
            entry, _ = resolve_workspace(workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        workspace_path = Path(entry.path)
        # Read where the core's databases are written (run_tool): a fix (Ground B, phase 13), the command opened them
        # itself, and a person in the hiro group, who only reads them, got "attempt to write a readonly database"
        try:
            installed = {r["key"]: r for r in run_tool(ExtensionInstallsTool(), workspace=workspace).installs}
            row = installed.get(name)
            if row is None:
                paired = next((e for e in run_tool(ExtensionListTool(), workspace=workspace).extensions
                               if e["extension_id"] == name), None)
                row = installed.get(paired["name"]) if paired is not None else None
        except CoreUnreachable as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        if row is None:
            return False
        log.info("hiro extension remove: installed", key=row["key"], purge=purge)
        if purge and not yes:
            if not sys.stdin.isatty():
                console.print("[red]--purge deletes the app's data: pass --yes too, or run it in a terminal.[/red]")
                raise typer.Exit(1)
            folder = row["folder"]
            if not typer.confirm(f"Delete {row['title']}'s folder and data too ({folder})? It can't be undone.",
                                 default=False):
                console.print("Nothing was changed.")
                raise typer.Exit(1)
        try:
            extension_install.remove_installed(console, workspace_path, entry.id, row["key"], purge=purge)
        except (extension_install._Stop, RuntimeError, OSError, httpx.HTTPError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        return True

    def _remove_channel(name: str, *, purge: bool, yes: bool, workspace: str | None) -> bool:
        """Remove a channel by its name: stopped, its row and its program gone; with purge its folder (its key and
        its account's link, such as WhatsApp's) and its secrets. False when no channel has that name."""
        import sys

        import httpx

        from ..domain.workspace_server_client import CoreUnreachable, run_tool
        from ..tools.channel import ChannelListTool

        # Read through the running core (run_tool), never by opening its databases here: a fix (Ground B, phase 13),
        # a person in the hiro group, who only reads them, got "attempt to write a readonly database"
        try:
            channels = run_tool(ChannelListTool(), workspace=workspace).channels
        except (WorkspaceError, CoreUnreachable) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        if not any(c["name"] == name for c in channels):
            return False
        log.info("hiro extension remove: channel", channel=name, purge=purge)
        if purge and not yes:
            if not sys.stdin.isatty():
                console.print("[red]--purge deletes the channel's folder and its account's link: pass --yes too, or "
                              "run it in a terminal.[/red]")
                raise typer.Exit(1)
            if not typer.confirm(f"Delete {name}'s folder and secrets too? Its account must be linked again (WhatsApp: "
                                 "scan the QR code). It can't be undone.", default=False):
                console.print("Nothing was changed.")
                raise typer.Exit(1)
        try:
            ok = extension_install.channel_step(console, "extension_remove_channel", name, {"purge": purge},
                                                workspace)
        except (extension_install._Stop, RuntimeError, OSError, httpx.HTTPError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        if not ok:
            raise typer.Exit(1)
        return True

    @extension_app.command("add")
    def extension_add(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
        ttl_seconds: Optional[int] = typer.Option(
            None, "--ttl-seconds", help="Pairing code lifetime in seconds (default from config)."
        ),
    ) -> None:
        """Make a pairing code to connect an extension (such as HomeHiro)."""
        from ..tools.extension import ExtensionAddTool

        log.info("hiro extension add", ttl_seconds=ttl_seconds)
        try:
            result = run_tool(ExtensionAddTool(), workspace=workspace, ttl_seconds=ttl_seconds)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        console.print("[bold cyan]Pairing code created[/bold cyan]")
        console.print(f"  address : [bold]{result.address}[/bold]")
        console.print(f"  code    : [bold]{result.code}[/bold]")
        console.print(f"  expires : [bold]{_human(result.expires_at)}[/bold]")
        console.print("Type both into the extension's settings (HomeHiro: Settings, HiroLeague).")

    @extension_app.command("pair-again")
    def extension_pair_again(
        extension_id: str = typer.Argument(..., help="The app's extension ID (see `hiro extension list`)."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """A pairing code for one paired app that lost its key: it pairs again and keeps its rights, AI picks and
        LAN name."""
        from ..tools.extension import ExtensionPairAgainTool

        log.info("hiro extension pair-again", extension_id=extension_id)
        try:
            result = run_tool(ExtensionPairAgainTool(), extension_id=extension_id, workspace=workspace)
        except (WorkspaceError, ValueError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        console.print(f"[bold cyan]Pairing code to pair {result.pairs_again} again[/bold cyan]")
        console.print(f"  address : [bold]{result.address}[/bold]")
        console.print(f"  code    : [bold]{result.code}[/bold]")
        console.print(f"  expires : [bold]{_human(result.expires_at)}[/bold]")
        console.print(f"Type both into {result.pairs_again}'s settings. It keeps its rights, AI picks and name.")

    @extension_app.command("sign-in")
    def extension_sign_in(
        extension: str = typer.Argument(..., help="The app: its name (home, study) or its extension ID."),
        person: str = typer.Option(..., "--as", help="The account the program uses: id or name."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
        as_json: bool = typer.Option(False, "--json", help="Print the code and its address as JSON."),
    ) -> None:
        """A one-time code that signs a program in to an app, as an account that has no password and isn't an owner."""
        import json
        from dataclasses import asdict

        from ..tools.extension import ExtensionSignInTool

        log.info("hiro extension sign-in", extension=extension)
        try:
            result = run_tool(ExtensionSignInTool(), extension=extension, person=person, workspace=workspace)
        except (WorkspaceError, ValueError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
        if as_json:
            typer.echo(json.dumps(asdict(result)))
            return
        console.print(f"[bold cyan]{result.person} signs in to {result.app}[/bold cyan] with this address, once, "
                      f"within {result.seconds} seconds:")
        typer.echo(result.url)

    @extension_app.command("list")
    def extension_list(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
        as_json: bool = typer.Option(False, "--json", help="Print the extensions and the installs as JSON."),
    ) -> None:
        """List every extension: its channel plugins and its apps, and the apps the core installed."""
        import json

        from ..tools.extension import ExtensionListTool
        from ..tools.extension_install import ExtensionInstallsTool

        try:
            result = run_tool(ExtensionListTool(), workspace=workspace)
            installed = run_tool(ExtensionInstallsTool(), workspace=workspace).installs
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if as_json:
            print(json.dumps({"extensions": result.extensions, "installs": installed}, indent=2))
            return
        if installed:
            table = Table(title="Installed by the core", show_header=True)
            for column in ("Key", "Version", "Port", "State", "Running", "Data"):
                table.add_column(column, style="bold" if column == "Key" else None)
            for row in installed:
                running = {True: "yes", False: "no", None: "—"}[row["running"]]
                state = row["state"] + (f": {row['step']}" if row["state"] == "failed" else "")
                table.add_row(row["key"], row["version"], str(row["port"] or "—"), state, running, row["data"])
            console.print(table)
            for row in installed:
                if row["repair"]:
                    console.print(f"[yellow]{row['title']} runs in the core's group: give it its own with one "
                                  f"administrator step:[/yellow] {row['repair']}")
        if not result.extensions:
            console.print("[dim]No extensions yet. Pair an app with `hiro extension add`.[/dim]")
            return
        table = Table(title="Extensions", show_header=True)
        table.add_column("Name", style="bold")
        table.add_column("Kind")
        table.add_column("Version")
        table.add_column("Extension ID")
        table.add_column("Paired")
        table.add_column("Last seen")
        for ext in result.extensions:
            table.add_row(
                ext["name"] or "—",
                ext["kind"],
                ext["version"] or "—",
                ext["extension_id"],
                _human(ext["paired_at"]),
                _human(ext["last_seen"]),
            )
        console.print(table)

    @extension_app.command("remove")
    def extension_remove(
        extension_id: str = typer.Argument(
            ..., help="Extension ID to remove, an installed app's key or a channel's name (see `hiro extension list`)."
        ),
        purge: bool = typer.Option(
            False, "--purge", help="An installed app: its folder and its data go too; a channel: its folder and secrets."
        ),
        yes: bool = typer.Option(False, "--yes", help="With --purge: don't ask before deleting its data."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Remove a paired extension; it is refused until paired again. An app's LAN name, its rights and its AI picks
        go with it; its own data stays. An app the core installed loses its service and account too (one
        administrator step), and with --purge its folder and data. A channel, by its name, is stopped and its program
        uninstalled; with --purge its folder (its account's link) and secrets go too."""
        if _remove_installed(extension_id, purge=purge, yes=yes, workspace=workspace):
            return
        if _remove_channel(extension_id, purge=purge, yes=yes, workspace=workspace):
            return
        if purge:
            console.print("[red]--purge is for an app the core installed or a channel: this one keeps its own data."
                          "[/red]")
            raise typer.Exit(1)
        import httpx

        from ..domain.extensions import KIND_APP
        from ..domain.workspace_server_client import run_tool_where
        from ..tools.extension import ExtensionRemoveTool

        log.info("hiro extension remove", extension_id=extension_id)
        try:
            # The running core removes it (its one writer): it keeps preferences in memory, announces the names and
            # holds the app's connection, so it drops the app's picks and name and refuses it from its next connection
            ran = run_tool_where(ExtensionRemoveTool(), extension_id=extension_id, workspace=workspace)
            result, live = ran.result, ran.live
        except (WorkspaceError, RuntimeError, OSError, ValueError, httpx.HTTPError) as exc:
            # The workspace unknown, the server not answering, or the tool's refusal (the mandatory channel).
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        if not result.removed:
            console.print(f"[yellow]Extension not found:[/yellow] {result.extension_id}")
            return
        console.print(f"[green]Removed extension[/green] [bold]{result.name or result.extension_id}[/bold].")
        if result.site_name:
            console.print(f"Its name {result.site_name} is free again.")
        if result.rights_dropped or result.picks_dropped:
            console.print(f"Its rights in {len(result.rights_dropped)} role(s) and {len(result.picks_dropped)} AI or "
                          "voice pick(s) went with it.")
        if result.kind != KIND_APP:
            return
        if live:
            console.print("[dim]It is refused from its next connection; its own data stays where it is.[/dim]")
        else:
            console.print("[dim]Its own data stays where it is. The front door forgets its name at the core's next "
                          "start.[/dim]")

    @extension_app.command("approve")
    def extension_approve(
        extension: str = typer.Argument(..., help="The app's name or id (see `hiro extension list`)."),
        optional: Optional[list[str]] = typer.Option(
            None, "--optional", help="An optional item to approve too (permission, or permission:subject); repeat it."
        ),
        all_: bool = typer.Option(False, "--all", help="Approve every optional item too."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Approve what a paired app asks to do on its own (Permissions phase 8): every required item, and the
        optional ones named. In the running core its LAN name is claimed and the app is told at once."""
        import httpx

        from ..tools.extension import ExtensionApproveTool

        log.info("hiro extension approve", extension=extension, all=all_)
        params = {"extension": extension, "optional": optional or [], "all": all_}
        try:
            result = run_tool(ExtensionApproveTool(), **params, workspace=workspace)
        except (WorkspaceError, RuntimeError, OSError, ValueError, LookupError, httpx.HTTPError) as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        approved = [i for i in result.items if i["approved"]]
        console.print(f"[green]Approved[/green] [bold]{result.name}[/bold]: {len(approved)} item(s).")
        for item in result.items:
            mark = "[green]yes[/green]" if item["approved"] else "[yellow]no[/yellow]"
            subject = f" ({item['subject']})" if item["subject"] else ""
            console.print(f"  {mark}  {item['words']}{subject}")

    @extension_app.command("address")
    def extension_address(
        host: Optional[str] = typer.Argument(
            None,
            help="Address to listen on: 127.0.0.1 (this machine), the Docker bridge, or the LAN address. "
            "Omit to show it.",
        ),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Show or set the address extensions connect on."""
        from ..tools.extension import ExtensionAddressTool

        log.info("hiro extension address", host=host)
        try:
            result = run_tool(ExtensionAddressTool(), host=host, workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        console.print(f"  listens on : [bold]{result.host}:{result.port}[/bold]")
        console.print(f"  address    : [bold]{result.address}[/bold]")
        if result.note:
            console.print(f"[yellow]{result.note}[/yellow]")
        if result.restart_required:
            console.print("[cyan]Restart the server for the new address to take effect.[/cyan]")

    @extension_app.command("names")
    def extension_names(
        ip: Optional[str] = typer.Option(None, "--ip", help="LAN address the names point at ('' = names off)."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Show or set the LAN address this machine's names point at, and the names apps claimed (`hiro sites` lists
        every name served)."""
        from ..tools.extension import ExtensionNamesTool

        log.info("hiro extension names", ip=ip)
        try:
            result = run_tool(ExtensionNamesTool(), ip=ip, workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        console.print(f"  names point at : [bold]{result.ip or '(off)'}[/bold]")
        for n in result.names:
            extra = "  [dim](extra)[/dim]" if n["extra"] else ""
            console.print(f"  [green]{n['name']}[/green] → 127.0.0.1:{n['port']}  [dim]{n['extension_id']}[/dim]{extra}")
        if not result.names:
            console.print("  [dim]No app has claimed a name yet.[/dim]")
        if result.restart_required:
            console.print("[cyan]Restart the server for the change to take effect.[/cyan]")
