"""Root CLI command registrations."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from hiro_commons.log import Logger
from rich.console import Console
from rich.table import Table

from ..domain.workspace import WorkspaceError

# Tool imports happen inside each command body so loading ``commands/root.py``
# (which always happens via ``commands/app.py``) stays cheap. The actual
# ``hiro start`` work still goes through StartTool — the import just moves to
# AFTER the first log line, so the user sees feedback immediately.

log = Logger.get("CLI.SERVER")

def _stop_mode(console: Console, workspace: str | None, *, wait: bool, now: bool) -> str:
    """How a stop goes on past the server's running work (Ground B, phase 12): --now cuts it, --wait lets it finish;
    with neither, a person at the terminal is shown what runs and asked, and anything else waits."""
    import sys

    from ..domain.workspace import resolve_workspace
    from ..runtime.running_work import NOW, WAIT, describe
    from ..tools.server_control import live_work

    if now and wait:
        raise typer.BadParameter("Choose --wait or --now, not both.")
    if now:
        return NOW
    if wait or not sys.stdin.isatty():
        return WAIT
    entry, _ = resolve_workspace(workspace)
    running = live_work(Path(entry.path))
    if not running:
        return WAIT
    console.print("[bold]Running now in the server:[/bold]")
    for e in running:
        console.print(f"  • {describe(e)}")
    answer = typer.prompt("Wait for it to finish, or stop it now? [wait/now]", default="wait")
    return NOW if answer.strip().lower().startswith("n") else WAIT


def _tell_waiting(console: Console, running: list[dict]) -> None:
    """While a stop waits: what still runs."""
    from ..runtime.running_work import describe

    console.print("[dim]Waiting for: " + "; ".join(describe(e) for e in running)
                  + " (Ctrl+C leaves it stopping; `hiro stop --now` cuts it)[/dim]")


def register(app: typer.Typer, console: Console) -> None:
    """Register root-level commands on the provided app."""

    @app.command()
    def start(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace to start (default: registry default).",
        ),
        foreground: bool = typer.Option(
            False, "--foreground", "-f",
            help=(
                "Run the server in the foreground with live log output. "
                "Press Ctrl+C to stop."
            ),
        ),
        admin: bool = typer.Option(
            True, "--admin/--no-admin",
            help="Serve the admin UI on its dedicated port (localhost only). On by default; use --no-admin for headless runs.",
        ),
        metrics: bool = typer.Option(
            False, "--metrics",
            help="Enable system metrics collection for this run (not persisted).",
        ),
    ) -> None:
        """Start the Hiro server (background by default, foreground with -f)."""
        log.info("hiro start", foreground=foreground, admin=admin, metrics=metrics)

        from ..tools.server import StartTool

        try:
            result = StartTool().execute(workspace=workspace, foreground=foreground, admin=admin, metrics=metrics)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if result.already_running:
            if foreground:
                # A foreground start that does nothing must fail: under systemd (`hiro service`)
                # a clean exit here would leave the service "stopped" with no error to see.
                console.print(
                    f"[red]Server already running (PID {result.pid}); not starting a second one.[/red] "
                    "Stop it first with [bold]hiro stop[/bold]."
                )
                raise typer.Exit(1)
            console.print(f"[yellow]Server already running (PID {result.pid}).[/yellow]")
            # Foreground restarts never reach here; only re-advertise the dashboard
            # for a background server whose admin UI is actually bound.
            from ..tools.server_control import admin_ui_ready

            if result.admin_port and not foreground and admin_ui_ready(result.admin_port):
                _print_admin_ready_panel(console, result.admin_port)
        else:
            # Zero-config first run: `start` auto-provisioned a fresh workspace
            # with a minimal setup. Tell the user what happened and, since no
            # provider keys were imported, nudge them to add one so the
            # assistant can actually respond.
            if result.provisioned:
                console.print(
                    f"[cyan]Auto-provisioned fresh workspace '[bold]{result.workspace}[/bold]' "
                    f"(minimal setup — no provider keys).[/cyan]"
                )
            console.print(
                f"[green]Server started[/green] (PID {result.pid}). "
                f"HTTP: http://{result.http_host}:{result.http_port}/status"
            )
            if result.provisioned and result.providers_configured == 0:
                console.print(
                    "[yellow]No providers configured[/yellow] — run "
                    "[bold]hiro provider add <provider>[/bold] to enable the assistant."
                )
            # Background mode: wait for the admin UI to bind its port before printing a clickable URL, so we never
            # advertise a dead link; on timeout a clear error instead. A foreground run prints the same panel itself,
            # above its logs, once its admin answers (runtime/server_process.py, _announce_admin).
            if result.admin_port and not foreground:
                _announce_admin_ui(console, result.admin_port)
                _hint_owner_sign_in(console, result.workspace)

    @app.command()
    def stop(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace to stop (default: registry default).",
        ),
        wait: bool = typer.Option(
            False, "--wait",
            help="With work running in the server (Hiro's answers, the apps' AI asks): let it finish first, without asking.",
        ),
        now: bool = typer.Option(
            False, "--now",
            help="With work running in the server: cut it and stop now.",
        ),
    ) -> None:
        """Stop the running Hiro server: work running in it finishes first, or is cut with --now."""
        log.info("hiro stop", wait=wait, now=now)

        from ..tools.server import StopTool

        try:
            mode = _stop_mode(console, workspace, wait=wait, now=now)
            result = StopTool().execute(workspace=workspace, mode=mode, on_wait=lambda running: _tell_waiting(console, running))
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if result.was_running:
            console.print(f"[green]Server stopped[/green] (was PID {result.pid}).")
        else:
            console.print("[yellow]Server is not running.[/yellow]")

    @app.command()
    def restart(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace to restart (default: registry default).",
        ),
        foreground: bool = typer.Option(
            False, "--foreground", "-f",
            help=(
                "Run the restarted server in the foreground with live log output. "
                "Press Ctrl+C to stop."
            ),
        ),
        admin: bool = typer.Option(
            True, "--admin/--no-admin",
            help="Serve the admin UI on its dedicated port (localhost only). On by default; use --no-admin for headless runs.",
        ),
        metrics: bool = typer.Option(
            False, "--metrics",
            help="Enable system metrics collection for this run (not persisted).",
        ),
        wait: bool = typer.Option(
            False, "--wait",
            help="With work running in the server (Hiro's answers, the apps' AI asks): let it finish first, without asking.",
        ),
        now: bool = typer.Option(
            False, "--now",
            help="With work running in the server: cut it and stop now.",
        ),
    ) -> None:
        """Gracefully restart the Hiro server (stop + start): work running in it finishes first, or is cut with --now."""
        log.info("hiro restart", foreground=foreground, admin=admin, metrics=metrics, wait=wait, now=now)

        from ..tools.server import RestartTool

        try:
            mode = _stop_mode(console, workspace, wait=wait, now=now)
            result = RestartTool().execute(
                workspace=workspace, foreground=foreground, admin=admin, metrics=metrics, mode=mode,
                on_wait=lambda running: _tell_waiting(console, running),
            )
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if result.was_running:
            console.print(
                f"[green]Server restarted[/green] "
                f"(was PID {result.pid}, now PID {result.new_pid})."
            )
        else:
            console.print(
                f"[green]Server started[/green] (was not running, PID {result.new_pid})."
            )
        console.print(
            f"  HTTP: http://{result.http_host}:{result.http_port}/status"
        )
        # Background mode only: wait for the admin UI to rebind before advertising
        # a clickable URL (an in-process restart returns new_pid=None from the HTTP
        # surface, not from this CLI path).
        if result.admin_port and not foreground:
            _announce_admin_ui(console, result.admin_port)

    @app.command()
    def status(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace to query (omit to show all workspaces).",
        ),
    ) -> None:
        """Show server and WebSocket connection status."""
        from ..tools.server import StatusTool

        try:
            result = StatusTool().execute(workspace=workspace)
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if not result.workspaces:
            console.print("[dim]No workspaces configured.[/dim]")
            return

        for ws in result.workspaces:
            _print_workspace_status_entry(console, ws)
            if len(result.workspaces) > 1:
                console.print()

    @app.command()
    def upgrade(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace whose server should be stopped before upgrading "
                 "(default: registry default).",
        ),
        dry_run: bool = typer.Option(
            False, "--dry-run",
            help="Print the recommended upgrade command without running it.",
        ),
        yes: bool = typer.Option(
            False, "--yes", "-y",
            help="Skip the confirmation prompt and run the upgrade immediately.",
        ),
        no_stop: bool = typer.Option(
            False, "--no-stop",
            help="Do not stop the running server before upgrading. Not "
                 "recommended on Windows — locked venv files can fail the upgrade.",
        ),
        no_restart: bool = typer.Option(
            False, "--no-restart",
            help="Do not start the server again after a successful upgrade.",
        ),
        wait: bool = typer.Option(
            False, "--wait",
            help="With work running in the server (Hiro's answers, the apps' AI asks): let it finish first, without asking.",
        ),
        now: bool = typer.Option(
            False, "--now",
            help="With work running in the server: cut it and stop now.",
        ),
    ) -> None:
        """Upgrade Hiro League to the latest version on PyPI.

        Detects how Hiro is installed (uv tool / pipx / pip / editable) and
        runs the right upgrade command. For uv-tool installs it uses
        ``uv tool upgrade --reinstall`` to escape uv's pinned-receipt cache —
        that is safe because Python wheels have no install/uninstall hooks
        and your workspace data lives outside the tool venv.
        """
        log.info("hiro upgrade", dry_run=dry_run, no_stop=no_stop, no_restart=no_restart)

        from ..tools.server import UpgradeTool

        # Step 1: detect what we'd do (no side effects yet) so we can show the
        # plan to the user before asking for confirmation.
        plan = UpgradeTool().execute(
            workspace=workspace,
            dry_run=True,
            stop_server=not no_stop,
            restart_server=not no_restart,
        )

        console.print(f"[bold cyan]hiro upgrade[/bold cyan] — {plan.explanation}")
        console.print(f"  Installed version: [cyan]{plan.installed_version}[/cyan]")
        console.print(f"  Install method:    [cyan]{plan.install_method}[/cyan]")
        if plan.upgrade_command:
            console.print(
                f"  Upgrade command:   [yellow]{' '.join(plan.upgrade_command)}[/yellow]"
            )
        else:
            console.print(
                "  [yellow]No automatic upgrade path for this install method.[/yellow]\n"
                "  For editable workspace installs, pull the repo and run "
                "`uv sync` from `hiroserver/`."
            )
            raise typer.Exit(1)

        if plan.server_was_running:
            console.print(
                f"  Server status:     [green]running[/green] "
                f"(workspace: {plan.server_workspace}, PID {plan.server_pid})"
            )
            if not no_stop:
                console.print(
                    "  [dim]The server will be stopped before upgrade and "
                    "restarted afterwards.[/dim]"
                )
        else:
            console.print("  Server status:     [dim]not running[/dim]")

        if dry_run:
            console.print("\n[dim]--dry-run: nothing was executed.[/dim]")
            return

        if not yes:
            if not typer.confirm("\nProceed with upgrade?", default=True):
                console.print("[yellow]Aborted.[/yellow]")
                raise typer.Exit(1)

        # Step 2: actually execute.
        try:
            mode = _stop_mode(console, workspace, wait=wait, now=now) if plan.server_was_running and not no_stop else "wait"
            result = UpgradeTool().execute(
                workspace=workspace,
                dry_run=False,
                stop_server=not no_stop,
                restart_server=not no_restart,
                mode=mode,
                on_wait=lambda running: _tell_waiting(console, running),
            )
        except WorkspaceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if result.exit_code == 0:
            console.print("\n[green]Upgrade complete.[/green]")
            if result.server_restarted:
                console.print(
                    f"[green]Server restarted[/green] (workspace: {result.server_workspace})."
                )
            elif result.server_was_running and not no_restart:
                console.print(
                    "[yellow]Server was stopped but not restarted automatically.[/yellow] "
                    "Run [cyan]hiro start[/cyan] to bring it back up."
                )
        else:
            console.print(
                f"\n[red]Upgrade failed[/red] "
                f"(exit code {result.exit_code}). "
                "See output above for details."
            )
            if result.server_was_running and not result.server_restarted:
                console.print(
                    "[yellow]The server was stopped before upgrade. "
                    "Start it manually with [cyan]hiro start[/cyan].[/yellow]"
                )
            raise typer.Exit(result.exit_code or 1)

    @app.command()
    def uninstall(
        purge: bool = typer.Option(
            False, "--purge",
            help="Also delete every workspace's folder, every installed app's data and every gateway's files.",
        ),
        yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before going on."),
    ) -> None:
        """Remove every app the core installed (its data kept, unless --purge), then take every workspace and gateway
        down (services, servers; folders with --purge), then say how to remove the package."""
        console.print("[bold cyan]hiro uninstall[/bold cyan]")
        log.info("hiro uninstall", purge=purge)

        from ..tools import teardown
        from .teardown_view import confirm_plan, print_outcome
        from .uninstall_apps import app_remover

        plan = teardown.plan_uninstall(purge=purge)
        if not plan.workspaces and not plan.gateways:
            console.print("No workspace or gateway to take down.")
        else:
            confirm_plan(console, plan, yes=yes)
            if not print_outcome(console, teardown.carry_out(plan, remove_app=app_remover(console))):
                console.print("[yellow]Some were left: do what each line says, then run hiro uninstall again, "
                              "before removing the package.[/yellow]")
                raise typer.Exit(1)

        # End users install the `hiroleague` umbrella package; workspace devs
        # use `uv tool install --editable hirocli` directly. Show both flows so
        # the message works regardless of how the user installed it.
        console.print(
            "\n[bold]To fully remove Hiro League, run one of:[/bold]\n"
            "  [cyan]pip uninstall hiroleague[/cyan]                  (end user, pip install)\n"
            "  [cyan]uv tool uninstall hirocli[/cyan]                  (workspace dev, uv tool)\n"
            "  [cyan]uv tool uninstall hiro-channel-devices hirogate[/cyan]  (workspace dev, also remove plugin/gateway)\n"
        )


def _hint_owner_sign_in(console: Console, workspace: str | None) -> None:
    """Phase 6: the admin asks for a sign-in; say how to set the first one when there is none."""
    try:
        from ..domain.people import anyone_signs_in
        from ..domain.workspace import resolve_workspace

        entry, _ = resolve_workspace(workspace)
        if anyone_signs_in(Path(entry.path)):
            return
    except Exception as exc:  # a hint only: never fail `hiro start` over it
        log.warning("Couldn't check the admin sign-in", error=str(exc))
        return
    console.print(
        "[yellow]Nobody can sign in to the admin yet.[/yellow] Set the owner's sign-in with "
        f"[bold]hiro people owner{f' --workspace {workspace}' if workspace else ''}[/bold]."
    )


def _print_admin_ready_panel(console: Console, admin_port: int) -> None:
    """Render the friendly, clickable admin-dashboard panel."""
    from ..admin_address import print_ready_panel

    print_ready_panel(console, admin_port)


def _announce_admin_ui(console: Console, admin_port: int) -> None:
    """Wait for the admin UI to bind (background start), then advertise its URL.

    On timeout, surface a clear error and log it rather than printing a dead
    link — the server itself is already up; only the admin UI failed to bind.
    """
    from ..tools.server_control import wait_for_admin_ui

    if wait_for_admin_ui(admin_port):
        _print_admin_ready_panel(console, admin_port)
    else:
        log.error(
            "❌ Admin UI did not bind — HiroServer · admin UI",
            admin_port=admin_port,
        )
        console.print(
            f"[yellow]Admin UI did not become ready on port {admin_port} in time. "
            f"The server is running; check logs/stderr.log for the admin UI error.[/yellow]"
        )


def _print_workspace_status_entry(
    console: Console,
    ws: object,
) -> None:
    from ..tools.server import WorkspaceStatusEntry
    assert isinstance(ws, WorkspaceStatusEntry)

    title = f"hiro status — {ws.name}"
    if ws.is_default:
        title += " [cyan](default)[/cyan]"

    table = Table(title=title, show_header=False, box=None, padding=(0, 2))
    table.add_column("Key", style="bold")
    table.add_column("Value")

    table.add_row("ID", f"[dim]{ws.id}[/dim]")
    table.add_row("Server running", "[green]yes[/green]" if ws.server_running else "[red]no[/red]")
    table.add_row("PID", str(ws.pid) if ws.pid else "—")
    table.add_row(
        "WS connected",
        "[green]yes[/green]" if ws.ws_connected else "[red]no[/red]",
    )
    table.add_row("Last connected", ws.last_connected or "—")
    table.add_row("Gateway URL", ws.gateway_url or "—")
    table.add_row("Device ID", ws.device_id)
    table.add_row(
        "HTTP API",
        f"http://{ws.http_host}:{ws.http_port}/status" if ws.server_running else "—",
    )
    # Only advertise the dashboard when it is actually accepting connections —
    # the server may be running with --no-admin.
    from ..tools.server_control import admin_ui_ready

    admin_url = "—"
    if ws.server_running and admin_ui_ready(ws.admin_port):
        admin_url = f"http://localhost:{ws.admin_port}"
    table.add_row("Admin UI", admin_url)
    if ws.server_running:
        from ..runtime.part_health import part_words

        # Each part that can stop on its own: a channel's program, the gateway, a server part that ended
        for name, part in sorted(ws.parts.items()):
            ok = part.get("state") == "running"
            table.add_row(f"Part: {name}", f"[green]{part_words(part)}[/green]" if ok else f"[red]{part_words(part)}[/red]")

    console.print(table)
