"""`hiro https`: https on the names this machine serves. Thin layer over tools/https.py: each command asks the running
core, which drives the front door and says whether it worked."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Optional

import typer
from hiro_commons.log import Logger
from rich.console import Console

from ..domain.workspace import WorkspaceError

log = Logger.get("CLI.HTTPS")

_WORKSPACE_HELP = "Workspace name (default: registry default)."


@contextmanager
def _in_words(console: Console) -> Iterator[None]:
    """What https refuses, and a core that doesn't run or answer, said in words."""
    from ..tools.https import HttpsError

    try:
        yield
    except (WorkspaceError, HttpsError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc


def _show(console: Console, result: Any) -> None:
    if result.on:
        console.print(f"Https is [green]on[/green]: [bold]{result.address}[/bold]")
    elif result.expires:
        console.print(f"Https is [yellow]off[/yellow]: {result.address} goes on to http. The certificate is kept.")
    else:
        console.print("Https is [yellow]off[/yellow]. There is no certificate.")
    if result.expires:
        ends = datetime.fromisoformat(result.expires).astimezone()  # the day here, as the page shows it
        console.print(f"Certificate: expires {ends:%b} {ends.day}, {ends.year}")
        console.print(f"Fingerprint: {result.fingerprint}")


def register(https_app: typer.Typer, console: Console) -> None:
    """Register `hiro https` commands."""

    @https_app.command("status")
    def https_status(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Whether https is on, its address, and Hiro's certificate."""
        from ..domain.workspace_server_client import run_tool
        from ..tools.https import HttpsStatusTool

        with _in_words(console):
            result = run_tool(HttpsStatusTool(), workspace=workspace)
        _show(console, result)
        if result.problem:
            console.print(f"[yellow]{result.problem}[/yellow]")

    def change(on: bool, workspace: str | None) -> None:
        from ..domain.workspace_server_client import run_tool
        from ..tools.https import HttpsSetTool

        log.info("hiro https on" if on else "hiro https off")
        with _in_words(console):
            result = run_tool(HttpsSetTool(), on=on, workspace=workspace)
        if result.on is not on:
            console.print(f"[red]{result.problem}[/red]")
            raise typer.Exit(1)
        _show(console, result)
        if result.problem:
            console.print(f"[yellow]{result.problem}[/yellow]")
            if on:  # on, and not answering: not what was asked for
                raise typer.Exit(1)
        elif on:
            console.print(f"Set up each device once: open {result.address.replace('https://', 'http://', 1)}"
                          "/set-up-device on it.")

    @https_app.command("on")
    def https_on(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Open every name at https too, with a certificate Hiro makes itself. Http goes on as it is."""
        change(True, workspace)

    @https_app.command("off")
    def https_off(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Send https links on to http. The certificate is kept, so devices stay set up."""
        change(False, workspace)

    @https_app.command("remove")
    def https_remove(
        yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask first."),
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help=_WORKSPACE_HELP),
    ) -> None:
        """Close https and delete Hiro's certificate: every device must be set up again to use https later."""
        from ..domain.workspace_server_client import run_tool
        from ..tools.https import HttpsRemoveTool

        if not yes and not typer.confirm("Every device has to be set up again to use https later. Remove the "
                                         "certificate?"):
            raise typer.Exit(1)
        log.info("hiro https remove")
        with _in_words(console):
            result = run_tool(HttpsRemoveTool(), workspace=workspace)
        if result.expires or result.problem:
            console.print(f"[red]{result.problem or 'The certificate was not removed.'}[/red]")
            raise typer.Exit(1)
        console.print("[green]The certificate is removed[/green] and https is closed. Take it off each device by hand.")
