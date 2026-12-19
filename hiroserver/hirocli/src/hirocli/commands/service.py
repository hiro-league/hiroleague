"""`hiro service`: run the Hiro server as a system service (install, uninstall, status, start, stop).

Linux: a systemd system service (root). Windows: a Windows service under WinSW (an administrator). Mac: a LaunchDaemon
(root). On each, from a normal terminal the command runs itself again with the rights it needs: one UAC prompt on
Windows, sudo's password question on Linux and Mac. With no terminal to ask in, Linux and Mac say the sudo command.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import typer
from hiro_commons.log import Logger
from hiro_commons.systemd_service import NeedsRootError, ServiceError
from hiro_commons.timestamps import human_datetime
from rich.console import Console

from ..admin_address import lan_url

log = Logger.get("CLI.SERVICE")

# The elevated run writes its outcome here: its own window closes when it ends, and this terminal shows it.
_REPORT_HELP = "Where an elevated run writes its outcome (used by the command itself)."


def _announce_service_admin(console: Console, port: int, lan: str | None, *, open_browser: bool,
                            setup_link: str | None = None) -> None:
    """The install's end (its last step saw the admin answer). While nobody is the owner: the one setup link, which
    makes its opener the owner (Onboarding, phase 4); else the "Hiro is running" panel. The first install also opens
    it in a browser (once: a start at boot never does)."""
    from rich.panel import Panel

    from ..admin_address import local_url, open_admin, print_ready_panel

    if setup_link:
        console.print(Panel(f"Open this link to set Hiro up:\n\n[bold cyan]{setup_link}[/bold cyan]\n\n"
                            "[dim]It makes whoever opens it the owner, once. A new one: hiro setup link[/dim]",
                            title="[green]Hiro is running[/green]", border_style="green", expand=False))
    else:
        print_ready_panel(console, port, lan)
    if open_browser:
        open_admin(setup_link or local_url(port))


def _look_for_keys(console: Console) -> list[Any]:
    """The install's one scan (Onboarding, phase 4), once the install is done and only while nobody is the owner: with
    the person's yes, the AI providers' keys in this terminal's environment, the only place their keys are (Hiro runs
    as a service, which never sees them). Nothing is used now: setup offers them to pick, and drops the rest."""
    from ..services.setup.providers import found_in

    if not sys.stdin.isatty():
        return []  # no one to ask: setup takes keys on its page
    if os.environ.get("SUDO_USER"):
        # Fix: typed through sudo, the install asked and could find nothing: sudo clears the terminal's variables.
        # Run without sudo, it raises itself for the install (_run) and looks here, as the person, once it's done.
        return []
    if not typer.confirm("Look for AI provider keys in this terminal? Nothing is used now: you pick them in setup, "
                         "and the rest are dropped", default=True):
        return []
    found = found_in(os.environ)
    if found:
        from ..domain.model_catalog import get_model_catalog

        name = lambda pid: getattr(get_model_catalog().get_provider(pid), "display_name", pid)  # noqa: E731
        console.print(f"  Found: {', '.join(f'{name(k.provider_id)} ({k.env})' for k in found)}. They wait for setup.")
    else:
        console.print("  No AI keys in this terminal. Setup asks for one.")
    return found


def _hand_keys(console: Console, found: list[Any], setup_link: str, admin_port: int) -> None:
    """Hand the keys found to the running Hiro, held for setup to pick: the setup link's code is the install's proof
    (only while nobody is the owner). Sent in a body to this machine's admin, never as an argument or in an address."""
    if not found:
        return
    import httpx

    code = setup_link.split("#", 1)[1] if "#" in setup_link else ""
    body = {"code": code, "keys": [{"provider_id": k.provider_id, "env": k.env, "key": k.key} for k in found]}
    try:
        answer = httpx.post(f"http://127.0.0.1:{admin_port}/api/auth/welcome/keys", json=body, timeout=15.0)
    except httpx.HTTPError as exc:  # setup still works: it asks for a key
        log.warning("⚠️ The keys found couldn't be handed to Hiro — HiroServer · service", error=type(exc).__name__)
        console.print("  [yellow]The keys found couldn't be handed to Hiro: setup will ask for one.[/yellow]")
        return
    if answer.status_code != 200:
        log.warning("⚠️ Hiro didn't take the keys found — HiroServer · service", status=answer.status_code)
        console.print("  [yellow]Hiro didn't take the keys found: setup will ask for one.[/yellow]")


_MARKS = {"done": "[green]✅[/green]", "failed": "[red]❌[/red]", "not_run": "[dim]·[/dim] ", "skipped": "[dim]–[/dim] "}


class _StepPrinter:
    """Each install step's line as it ends (install_steps.StepState, as a dict), and a spinner while one waits. In
    the elevated run it also writes each step to ``<report>.steps``, which the terminal that asked prints as it comes:
    on Windows the elevated window closes when it ends, and through sudo the run's own lines are kept out."""

    def __init__(self, console: Console, report: str | None = None) -> None:
        self.console = console
        self._steps_file = Path(f"{report}.steps") if report else None
        self._status: Any = None

    def wait(self, step: Any) -> None:
        if self._status is None:
            self._status = self.console.status(f"Waiting for {step.title.lower()}…")
            self._status.start()

    def step(self, state: Any) -> None:
        item = asdict(state) if not isinstance(state, dict) else state
        if self._steps_file is not None:
            try:
                with self._steps_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item) + "\n")
            except OSError:
                log.warning("⚠️ Could not pass an install step to the terminal that asked — HiroServer · service",
                            path=str(self._steps_file), exc_info=True)
        self.show(item)

    def show(self, item: dict[str, Any]) -> None:
        if self._status is not None:
            self._status.stop()
            self._status = None
        head = f"  {_MARKS.get(item['state'], '?')} {item['number']}. {item['title']}"
        if item["state"] == "not_run":
            self.console.print(f"{head}  [dim]· {item.get('detail') or 'not run'}[/dim]")
            return
        if item.get("already"):
            self.console.print(f"{head}  [dim]· done already[/dim]")
            return
        took = f"  [dim]({item['elapsed_ms'] / 1000:.1f} s)[/dim]" if item.get("elapsed_ms") is not None else ""
        colour = "red" if item["state"] == "failed" else "dim"
        self.console.print(f"{head}  [{colour}]· {item['detail']}[/{colour}]{took}")
        if item["state"] == "failed" and item.get("fix"):
            self.console.print(f"       [bold]What to do:[/bold] {item['fix']}")


def _print_installed(console: Console, result: dict[str, Any], core_name: str | None) -> None:
    """What the service step registered, and the person's next steps."""
    console.print(
        f"\n[green]✅ HiroLeague service installed and started:[/green] [bold]{result['service']}[/bold] "
        f"(runs as [bold]{result['user']}[/bold], starts at boot, restarts if it fails)."
    )
    console.print(f"  Runs:    {result['exec_start']}")
    console.print(f"  Service: {result['definition_path']}")
    if result.get("data_dir"):
        console.print(f"  Data:    {result['data_dir']}")
    if result.get("moved_from"):
        console.print(f"  Moved:   {result['moved_from']} → {result['data_dir']} [dim](copied and checked; the old "
                      f"folder is kept as {result['kept_folder']} until you delete it)[/dim]")
    for app in result.get("apps_not_set") or []:
        console.print(f"  [yellow]An app isn't set up for the core's account:[/yellow] {app} "
                      "[dim](hiro extension repair <key> sets it up again)[/dim]")
    if result.get("admins"):
        console.print(f"  Group:   {', '.join(result['admins'])} [dim](read Hiro's data and run its commands through "
                      f"the hiro group, from your next sign-in)[/dim]")
    if result.get("sudo_lines"):
        console.print(f"  Sudo:    {result['sudo_lines']} [dim](start and stop the service, deploy, and "
                      "`sudo -u hiro hiro ...` with no password)[/dim]")
    for hand in result.get("by_hand") or []:
        file = hand["file"]
        if not hand["kept"]:
            console.print(f"  [yellow]Lines written by hand for the core:[/yellow] {file} [dim](its lines are in "
                          f"{result.get('sudo_lines')} now: remove them with sudo visudo -f {file})[/dim]")
            continue
        # A fix: a file with lines of its own (aicam-backup's tar) was named for removal whole
        console.print(f"  [yellow]Lines written by hand for the core:[/yellow] {file} [dim](these are in "
                      f"{result.get('sudo_lines')} now and can go, with sudo visudo -f {file}; its other lines stay)"
                      "[/dim]")
        for line in hand["covered"]:
            console.print(f"    [dim]can go:[/dim] {line}")
        for line in hand["kept"]:
            console.print(f"    [dim]stays: [/dim] {line}")
    if core_name:
        console.print(f"  Name:    {core_name.strip().lower()} [dim](a new workspace's: its admin at "
                      f"{core_name.strip().lower()}.local; a workspace that exists keeps its own)[/dim]")
    if result["secrets_file_created"]:
        console.print(f"  Secrets: {result['secrets_file']} [dim](new; only the service and administrators can read it)[/dim]")
    else:
        console.print(f"  Secrets: {result['secrets_file']} [dim](kept as it was)[/dim]")
    if result.get("front_door"):
        console.print(f"  Front door: {result['front_door']} [dim](Caddy on port 80, runs as "
                      f"{result['front_door_account']}; the core loads every name into it)[/dim]")
    if result.get("cpp_runtime"):
        console.print(f"  C++ runtime: {result['cpp_runtime']}")
    if result.get("front_door_names"):
        console.print(f"  Names:      {result['front_door_names']}")
    if result.get("face_libraries"):
        console.print(f"  Face:       {result['face_libraries']}")
    for rule in result.get("firewall") or []:
        console.print(f"  Firewall:   {rule}")
    console.print(f"  Logs: [cyan]{result['logs']}[/cyan]")


def _follow_steps(path: Path, printer: _StepPrinter, done: threading.Event) -> None:
    """The terminal that asked prints the elevated run's steps as they come, until that run ends."""
    seen = 0
    while True:
        finished = done.wait(0.3)
        try:
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        except OSError:
            lines = []
        for line in lines[seen:]:
            try:
                printer.show(json.loads(line))
            except (ValueError, KeyError):
                log.warning("⚠️ An install step from the elevated run couldn't be read — HiroServer · service", line=line)
        seen = len(lines)
        if finished:
            return


def _print_needs_root(console: Console, exc: NeedsRootError) -> None:
    console.print(f"[yellow]{exc.action} needs root.[/yellow]")
    console.print(f"{exc.why} Run:")
    console.print(f"  [bold cyan]{exc.command}[/bold cyan]")


def _write_report(path: str | None, payload: dict[str, Any]) -> None:
    if not path:
        return
    try:
        Path(path).write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        log.warning("⚠️ Could not write the elevated run's outcome — HiroServer · service", path=path, exc_info=True)


def _run(console: Console, action: str, report: str | None, call, argv: list[str],
         printer: _StepPrinter | None = None) -> Any:
    """Run one service operation; without the rights it needs, run it again elevated: one UAC prompt on Windows,
    sudo's password question on Linux and Mac (with no terminal to ask in, the sudo command is said instead).

    Returns the operation's result as a dict (the elevated run's comes back through its report file).
    """
    try:
        result = asdict(call())
    except NeedsRootError as exc:
        # Fix: Linux and Mac told the person to type the command again through sudo, and sudo clears their
        # terminal's variables, so the install's key scan found nothing there. As on Windows, the command raises
        # itself, after it has looked.
        if report is None and _sudo_can_ask():
            return _elevate(console, exc, argv, printer)
        _print_needs_root(console, exc)
        raise typer.Exit(1) from exc
    except ServiceError as exc:
        from hiro_commons.winsw_service import NeedsAdminError

        if isinstance(exc, NeedsAdminError) and report is None:
            return _elevate(console, exc, argv, printer)
        _write_report(report, {"ok": False, "error": str(exc)})
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    except Exception as exc:
        if report is None:
            raise  # a normal run: the CLI's own net logs it with its traceback
        # The elevated run's window closes when it ends: whatever went wrong must reach the terminal that asked.
        log.error("❌ The elevated service command failed — HiroServer · service", action=action, exc_info=True)
        _write_report(report, {"ok": False, "error": f"Something went wrong ({type(exc).__name__}); see the CLI's log."})
        raise typer.Exit(1) from exc
    _write_report(report, {"ok": True, "result": result})
    return result


def _sudo_can_ask() -> bool:
    """Linux and Mac: sudo is here, and this terminal can answer its password question."""
    return sys.platform != "win32" and sys.stdin.isatty() and shutil.which("sudo") is not None


def _through_sudo(args: list[str]) -> int:
    """Run this program again as root: sudo asks for the password in this terminal. The run's own lines stay out of
    it (what it did comes back in its report, as on Windows); sudo's own words (stderr) show."""
    return subprocess.run(["sudo", *args], check=False, stdout=subprocess.DEVNULL).returncode  # noqa: S603, S607


def _elevate(console: Console, exc, argv: list[str], printer: _StepPrinter | None = None) -> dict[str, Any]:
    """Run the command again with the rights it needs (Windows' prompt, or sudo for a NeedsRootError), and return
    what it did from its report."""
    from hiro_commons.winsw_service import ElevationRefused, run_elevated

    from ..linux_service import hiro_executable
    from .extension_install import work_folder

    sudo = isinstance(exc, NeedsRootError)
    if sudo:
        console.print(f"[yellow]{exc.action} needs root:[/yellow] sudo asks for your password.")
    else:
        console.print(f"[yellow]{exc.action} needs an administrator:[/yellow] Windows will ask (one prompt).")
    work = work_folder()  # where an elevated run's report can be written and read back, on each system
    report_path = str(work / "report.json")
    steps = Path(f"{report_path}.steps")
    ended = threading.Event()
    follower = None
    if printer is not None:  # the elevated run's steps, printed here as they come
        follower = threading.Thread(target=_follow_steps, args=(steps, printer, ended), name="install-steps",
                                    daemon=True)
        follower.start()
    try:
        # Made here, as this person: the elevated run writes into them, and this terminal can always read them back.
        Path(report_path).touch()
        steps.touch()
        try:
            args = [hiro_executable(), "service", *argv, "--report", report_path]
            code = _through_sudo(args) if sudo else run_elevated(args)
        finally:
            ended.set()
            if follower is not None:
                follower.join(timeout=5)
        try:
            payload = json.loads(Path(report_path).read_text(encoding="utf-8") or "{}")
        except (OSError, ValueError):
            payload = {}
    except ElevationRefused as refused:
        console.print(f"[yellow]{refused}[/yellow]")
        console.print(f"To run it yourself, from an administrator terminal:\n  [bold cyan]{exc.command}[/bold cyan]")
        raise typer.Exit(1) from refused
    except ServiceError as failed:
        console.print(f"[red]{failed}[/red]")
        raise typer.Exit(1) from failed
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if payload.get("ok"):
        return payload["result"]
    if sudo and not payload:  # a wrong password, or this account may not use sudo: sudo said why above
        console.print(f"[yellow]The run through sudo ended with exit code {code} and said nothing.[/yellow]")
        console.print(f"To run it yourself:\n  [bold cyan]{exc.command}[/bold cyan]")
        raise typer.Exit(1)
    console.print(f"[red]{payload.get('error') or f'The elevated run ended with exit code {code} and said nothing.'}[/red]")
    raise typer.Exit(1)


def _argv(action: str, **options: str | None) -> list[str]:
    out = [action]
    for flag, value in options.items():
        if value:
            out += [f"--{flag.replace('_', '-')}", value]
    return out


def register(service_app: typer.Typer, console: Console) -> None:
    """Register `hiro service` subcommands."""

    @service_app.command("install")
    def install(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W",
            help="Workspace to run (default: the service's default workspace, created on first start).",
        ),
        home: Optional[str] = typer.Option(
            None, "--home", help="Windows: the folder for the program and its Python (default: %ProgramData%\\HiroLeague).",
        ),
        data_dir: Optional[str] = typer.Option(
            None, "--data-dir", help="Windows: the folder for the workspace, on an NTFS disk (default: <home>\\data).",
        ),
        source: Optional[str] = typer.Option(
            None, "--from",
            help="Windows: what to install for the service, a package or a checkout's path "
                 "(default: this version of hiroleague).",
        ),
        core_name: Optional[str] = typer.Option(
            None, "--name",
            help="The core's name, for the service's new workspace: its admin at <name>.local and its apps at "
                 "<app>.<name>.local (default: hiro). A workspace that exists keeps its own.",
        ),
        report: Optional[str] = typer.Option(None, "--report", hidden=True, help=_REPORT_HELP),
    ) -> None:
        """Install the Hiro server as a system service: starts at boot, restarts on failure."""
        log.info("hiro service install", workspace=workspace, home=home, data_dir=data_dir, source=source,
                 core_name=core_name)
        from ..domain.site_names import SiteNameError, check_core_name
        from ..tools.service import ServiceInstallTool, install_walk

        if core_name:
            try:
                check_core_name(core_name)
            except SiteNameError as exc:  # said before anything is installed or an admin is asked
                console.print(f"[red]{exc}[/red]")
                raise typer.Exit(1) from exc
        if sys.platform == "win32" and not report:
            from .. import cpp_runtime

            if cpp_runtime.missing():  # said before anything runs, and before Windows asks for an administrator
                console.print("[yellow]Microsoft's Visual C++ runtime isn't on this PC, and the core's graph database "
                              "needs it:[/yellow] the install brings it from Microsoft (its signed installer, no window).")
        console.print("[bold]Installing Hiro League[/bold], step by step:")
        printer = _StepPrinter(console, report)
        outcome = _run(
            console, "install", report,
            lambda: install_walk(
                ServiceInstallTool(), workspace, on_step=printer.step, on_wait=printer.wait,
                home=home, data_dir=data_dir, source=source, core_name=core_name,
            ),
            _argv("install", home=home, data_dir=data_dir, **{"from": source}, workspace=workspace,
                  name=core_name),
            printer,
        )
        if not outcome["finished"]:
            stopped = next(s for s in outcome["steps"] if s["state"] == "failed")
            console.print(f"\n[red]The install stopped at step {stopped['number']}, {stopped['title'].lower()}.[/red] "
                          "Do what it says, then run the same command again: the steps done stay done, and it goes "
                          "on from this one.")
            raise typer.Exit(1)
        result = outcome["installed"]
        if result is not None:
            _print_installed(console, result, core_name)
        port = outcome.get("admin_port")
        lan = lan_url(outcome.get("site_domain") or "", front_door=not workspace)
        console.print("\n  State: [cyan]hiro service status[/cyan] · Steps: [cyan]hiro service steps[/cyan]")
        if port is not None:
            setup_link = outcome.get("setup_link")
            if setup_link and not report:
                # Fix: the install asked for keys first and said "They wait for setup", then dropped them when Hiro had
                # its owner already (a workspace kept from an earlier install, this PC, Dec 7, 2026). The keys are
                # handed over with the setup link's code, so they're looked for only once there is one.
                _hand_keys(console, _look_for_keys(console), setup_link, port)
            _announce_service_admin(console, port, lan,
                                    open_browser=bool(result and result.get("first_install")) and report is None,
                                    setup_link=outcome.get("setup_link"))

    @service_app.command("steps")
    def steps(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace whose service to check (default: the default service).",
        ),
    ) -> None:
        """Show each of the install's steps, done or not, with what to do."""
        from ..tools.service import InstallStepsTool

        try:
            result = InstallStepsTool().execute(workspace=workspace)
        except ServiceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        printer = _StepPrinter(console)
        for state in result.steps:
            printer.show(asdict(state))
        if result.needs_rights:  # said once, rather than a false failure on every step it couldn't read
            console.print(f"\n[yellow]The rest can't be checked from here: the service's workspace is its own.[/yellow] "
                          f"{result.needs_rights}")
            raise typer.Exit(1)
        if any(s.state == "failed" for s in result.steps):
            raise typer.Exit(1)

    @service_app.command("uninstall")
    def uninstall(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace whose service to remove (default: the default service).",
        ),
        report: Optional[str] = typer.Option(None, "--report", hidden=True, help=_REPORT_HELP),
    ) -> None:
        """Stop and remove the service. Keeps the workspace, the program and the secrets file."""
        log.info("hiro service uninstall", workspace=workspace)
        from ..tools.service import ServiceUninstallTool

        result = _run(
            console, "uninstall", report,
            lambda: ServiceUninstallTool().execute(workspace=workspace),
            _argv("uninstall", workspace=workspace),
        )
        if result["removed"]:
            console.print(f"[green]Service removed:[/green] {result['service']} is stopped and no longer starts at boot.")
        else:
            console.print(f"[yellow]{result['service']} is not installed; nothing to remove.[/yellow]")
        if result.get("front_door_removed"):
            console.print("The front door (Caddy) was removed too: nothing on this machine answers on port 80 now.")
        if result.get("https_on_devices"):
            from ..tools.teardown import HTTPS_ON_DEVICES

            console.print(f"{HTTPS_ON_DEVICES[0].upper()}{HTTPS_ON_DEVICES[1:]}.")
        console.print("[dim]Your workspace (data, settings) was not touched.[/dim]")
        for folder in result.get("kept") or []:
            console.print(f"Kept: {folder}")
        if result["secrets_file"]:
            console.print(
                f"The secrets file was kept: {result['secrets_file']}. Delete it if you no longer need it: "
                f"[cyan]{result['delete_secrets']}[/cyan]"
            )

    @service_app.command("status")
    def status(
        workspace: Optional[str] = typer.Option(
            None, "--workspace", "-W", help="Workspace whose service to show (default: the default service).",
        ),
    ) -> None:
        """Show whether the service is installed, running, and started at boot."""
        from ..tools.service import ServiceStatusTool

        try:
            result = ServiceStatusTool().execute(workspace=workspace)
        except ServiceError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if not result.installed:
            console.print(f"[yellow]{result.service} is not installed.[/yellow] Install it with:")
            console.print(f"  [cyan]{result.install_command}[/cyan]")
            raise typer.Exit(1)

        colour = "green" if result.running else ("red" if result.state.lower() == "failed" else "yellow")
        state = f"[{colour}]{result.state}[/{colour}]"
        if result.detail:
            state += f" ({result.detail})"
        if result.active_since_iso and result.running:
            state += f" since {human_datetime(datetime.fromisoformat(result.active_since_iso))}"
        console.print(f"[bold]{result.service}[/bold]: {state}")
        if result.main_pid:
            console.print(f"  PID:      {result.main_pid}")
        console.print(f"  Runs as:  {result.user or '[red]root (not supported)[/red]'}")
        boot = "yes" if result.at_boot else f"no ({result.boot_detail})"
        console.print(f"  At boot:  {boot}")
        if result.restarts is not None:
            console.print(f"  Restarts: {result.restarts} since it was last started by hand")
        if result.definition_path:
            console.print(f"  Service:  {result.definition_path}")
        console.print(f"  Secrets:  {result.secrets_file or '[red]missing: the service cannot start without it[/red]'}")
        if result.logs:
            console.print(f"  Logs:     [cyan]{result.logs}[/cyan]")
        if not result.running:
            raise typer.Exit(3)  # like `systemctl status`: non-zero when not running

    for action, verb in (("start", "Start"), ("stop", "Stop")):
        _register_control(service_app, console, action, verb)


def _register_control(service_app: typer.Typer, console: Console, action: str, verb: str) -> None:
    @service_app.command(action, help=f"{verb} the installed service (root or an administrator).")
    def control(
        workspace: Optional[str] = typer.Option(None, "--workspace", "-W", help="Workspace whose service (default: the default one)."),
        report: Optional[str] = typer.Option(None, "--report", hidden=True, help=_REPORT_HELP),
    ) -> None:
        log.info(f"hiro service {action}", workspace=workspace)
        from ..tools.service import ServiceStartTool, ServiceStopTool

        tool = ServiceStartTool if action == "start" else ServiceStopTool
        result = _run(console, action, report, lambda: tool().execute(workspace=workspace), _argv(action, workspace=workspace))
        pid = f" (PID {result['main_pid']})" if result.get("main_pid") else ""
        console.print(f"[green]{result['service']} {result['action']}:[/green] {result['state']}{pid}")
