"""The core's install, step by step: each milestone checked, then shown done, or failed with what to do (Onboarding,
phase 2: "The install shows its steps").

Six steps, always in this order: the service registered, Hiro started, the front door up, the core's name announced,
the gateway started, the admin answering. One registry serves both places that show them:

- **The install** (`hiro service install`) walks them (``walk``): it starts at the first step not done, runs that
  step's action when it has one, waits for its check, and stops at the first step that fails, with the line that says
  why and what to do. A stop leaves a marker in the Hiro home (``<home>/install/<service>.stopped.json``): the next
  run goes on from that step (or from an earlier one that broke since), never installing again, even when the person
  fixed the cause meanwhile and every check now passes. A run with no marker that finds all six done installs again,
  as asked (``hiro service install`` again is how a service is changed); a finished run removes the marker.
- **The admin's Setup steps panel** lists each step's state now (``check_all``, through ``InstallStepsTool``).

A check reads only what is there (the service manager's answer, a port, the core's name on the network), so it gives
the same answer wherever it runs; a step's state is never kept, only where the last install stopped. The checks are
pure rules over what ``Probes`` saw, so a test gives them what a machine would say.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_commons.constants.storage import CONFIG_FILENAME
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import story
from hiro_commons.systemd_service import ServiceError

from .core_move import runs_as_person
from .domain.site_names import DEFAULT_CORE_NAME, domain_of
from .runtime import stories  # noqa: F401 — importing it declares the core's stories, core.install among them
from .tools.service_models import ServiceInstallResult, ServiceStatusResult

log = Logger.get("CLI.INSTALL")

# The steps' ids, as the admin and the tests name them
SERVICE, STARTED, FRONT_DOOR, NAME, GATEWAY, ADMIN = "service", "started", "front_door", "name", "gateway", "admin"

DONE, FAILED, NOT_RUN, SKIPPED = "done", "failed", "not_run", "skipped"

_POLL_S = 1.0
_PROBE_TIMEOUT_S = 2.0
# Caddy's page for a name nobody serves (domain/front_door.py's _UNKNOWN_PAGE): port 80 answers, not for this name
_UNKNOWN_NAME_PAGE = "No app answers to this name"


# ---------------------------------------------------------------------------
# What the checks read
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WorkspaceFacts:
    """The service's workspace, from its config.json once its first start made it."""

    admin_port: int
    site_domain: str  # the core's name on the LAN (hiro.local)
    gateway_port: int
    gateway_wanted: bool  # the core runs its own gateway (Devices on, gateway_builtin)
    http_port: int = 0  # the control port: the server opens it once its start is done (0: not known)
    path: Path | None = None  # the workspace's folder (its logs take the install's own lines)


@dataclass(frozen=True)
class Facts:
    """What the checks need to know about this install, from wherever they run."""

    service: str  # the service's name: hiro, hiro-<workspace>
    # The service manager's answer now; None: this core runs from a terminal, not as a service
    status: Callable[[], ServiceStatusResult] | None
    front_door: bool  # this install sets the machine's front door up (the default service only)
    workspace: Callable[[], WorkspaceFacts | None]  # None until the service's first start made its workspace
    system: str = sys.platform


class Probes:
    """What a check sees on this machine: a port, a page, a name. A test hands in its own."""

    def tcp(self, port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=_PROBE_TIMEOUT_S):
                return True
        except OSError:
            return False

    def http(self, port: int, host: str | None = None) -> tuple[int, str, str] | None:
        """(status, who answered, the body's start) of GET / on this machine's ``port``; None when nothing answers.

        Who answered is the Server header and, after it, the Via header of a page passed on.
        Fix: a page the front door passes on carries the program's own Server header (uvicorn) and names Caddy in Via
        only, so a working front door was taken for another program on port 80 (a fresh Ubuntu, Nov 30)."""
        import httpx

        headers = {"Host": host} if host else {}
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/", headers=headers, timeout=_PROBE_TIMEOUT_S, follow_redirects=False)
        except httpx.HTTPError:
            return None
        who = ", ".join(part for part in (r.headers.get("server", ""), r.headers.get("via", "")) if part)
        return r.status_code, who, r.text[:2000]

    def resolve(self, name: str) -> list[str]:
        """The IPv4 addresses ``name`` answers at on this network ([] when it doesn't). Linux asks avahi, which the
        front door's setup installs: the system's own resolver reads .local names only with nss-mdns."""
        if sys.platform.startswith("linux"):
            try:
                out = subprocess.run(  # noqa: S603 — a fixed program, the core's own name
                    ["avahi-resolve-host-name", "-4", name], capture_output=True, text=True, timeout=10,  # noqa: S607
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                out = None
            if out is not None and out.returncode == 0:
                return [part for line in out.stdout.splitlines() for part in line.split()[1:2]]
        try:
            found = socket.getaddrinfo(name, None, socket.AF_INET)
        except OSError:
            return []
        return sorted({str(info[4][0]) for info in found})

    def own_addresses(self) -> set[str]:
        from .runtime import lan_address

        mine = {"127.0.0.1"}
        if found := lan_address.find():
            mine.add(found)
        try:
            mine |= {str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
        except OSError:
            pass  # the machine's own name doesn't resolve: its LAN address above is the one that matters
        return mine


# ---------------------------------------------------------------------------
# The steps and their checks (pure rules over what was seen)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Seen:
    """One check's answer: done, or not with what was seen and what to do."""

    done: bool
    detail: str  # what was seen, in words
    fix: str = ""  # what to do when not done
    skipped: bool = False  # not part of this install (a named workspace has no front door; Devices off: no gateway)
    unchecked: bool = False  # this process may not read the service's workspace: not known, rather than failed


def _status(facts: Facts) -> ServiceStatusResult | Seen:
    if facts.status is None:
        return Seen(False, "Hiro runs from a terminal here, not as a service.",
                    "Install it as a service, from an administrator terminal (sudo on Linux and macOS): hiro service install")
    try:
        return facts.status()
    except ServiceError as exc:  # its words say what the system answered
        return Seen(False, f"The service manager couldn't be asked: {exc}",
                    "Run the install again from an administrator terminal (sudo on Linux and macOS).")


def _log_hint(status: ServiceStatusResult) -> str:
    return f"its log says why: {status.logs}" if status.logs else "its log says why."


class Unreadable(Exception):
    """The service's workspace is there but this process may not read it (not an administrator, not root)."""


def _ws(facts: Facts) -> WorkspaceFacts | Seen:
    """The service's workspace, or the check's answer when there is none to read."""
    try:
        ws = facts.workspace()
    except Unreadable as exc:
        return Seen(False, str(exc), NEEDS_RIGHTS, unchecked=True)
    if ws is None:
        return Seen(False, "Hiro's workspace isn't made yet.", "The step before says what to do.")
    return ws


def check_service(facts: Facts, probes: Probes) -> Seen:
    seen = _status(facts)
    if isinstance(seen, Seen):
        return seen
    if not seen.installed:
        return Seen(False, f"The service {seen.service} isn't registered.",
                    f"Run the install from an administrator terminal (sudo on Linux and macOS): {seen.install_command}")
    if seen.at_boot is False:
        return Seen(False, f"{seen.service} is registered but doesn't start at boot ({seen.boot_detail}).",
                    f"Run the install again: {seen.install_command}")
    # A fix: on Simone the move never started. A core that runs as a person is moved by the service step's action
    # (core_move), and the walk runs that action only when this step isn't done: a registered service passed here, the
    # next check looked for the workspace where the core's own account keeps it, found none and stopped the install.
    if facts.system != "win32" and runs_as_person(seen.user):
        return Seen(False, f"{seen.service} runs as {seen.user}, a person's account, not as its own.",
                    f"Run the install again, which moves it under its own account: {seen.install_command}")
    return Seen(True, f"{seen.service} is registered with {_MANAGERS.get(seen.manager, seen.manager)} and starts at boot.")


_MANAGERS = {"systemd": "systemd", "winsw": "Windows", "launchd": "launchd"}


def check_started(facts: Facts, probes: Probes) -> Seen:
    if facts.status is None:
        return Seen(True, "Hiro runs from a terminal.")
    seen = _status(facts)
    if isinstance(seen, Seen):
        return seen
    if not seen.installed:
        return Seen(False, f"{seen.service} isn't registered, so it can't start.", "The step before says what to do.")
    if not seen.running:
        state = seen.state + (f", {seen.detail}" if seen.detail else "")
        return Seen(False, f"{seen.service} is registered but not running ({state}).",
                    f"Start it: hiro service start. If it stops again, {_log_hint(seen)}")
    ws = _ws(facts)
    if isinstance(ws, Seen):
        if "isn't made yet" not in ws.detail:
            return ws
        return Seen(False, "Hiro runs, but its workspace isn't made yet.",
                    f"A first start makes it within a minute. If it doesn't, {_log_hint(seen)}")
    # A fix (the lab, Windows 11, Dec 9, 2026): its process and its workspace counted as started, yet a slow PC's first
    # start was still loading a minute later, and the front door's wait ran out before Hiro loaded its names. The server
    # opens its control port once its start is done: any answer (it asks for its token) says the server is up.
    if ws.http_port and probes.http(ws.http_port) is None:
        return Seen(False, f"Hiro runs, but its server doesn't answer on port {ws.http_port} yet.",
                    f"A first start on a slow PC takes a few minutes. If it never answers, {_log_hint(seen)}")
    return Seen(True, "Hiro runs, and its server answers.")


def _skip_without_door(facts: Facts) -> Seen | None:
    if facts.front_door:
        return None
    if facts.status is None:
        return Seen(True, "Hiro runs from a terminal: the front door comes with the service.", skipped=True)
    return Seen(True, "This service is a named workspace's: the default service runs the machine's front door.",
                skipped=True)


def check_front_door(facts: Facts, probes: Probes) -> Seen:
    if (skip := _skip_without_door(facts)) is not None:
        return skip
    ws = _ws(facts)
    if isinstance(ws, Seen):
        return ws
    answer = probes.http(80, ws.site_domain)
    door = _DOOR_SERVICE.get(facts.system, "the hiro-caddy service")
    if answer is None:
        return Seen(False, "Nothing answers on port 80.",
                    f"The front door (Caddy) starts serving once Hiro loads its names into it. Check {door}, then run "
                    "the install again.")
    status, server, body = answer
    if "caddy" not in server.lower():
        return Seen(False, f"Another program answers on port 80 ({server or 'it gives no name'}).",
                    "Stop that program or move it off port 80, then run the install again: the front door needs it.")
    if status == 404 and _UNKNOWN_NAME_PAGE in body:
        return Seen(False, f"The front door answers, but doesn't serve {ws.site_domain} yet.",
                    "Hiro loads its names into the front door when it starts. Its log's 'Site names' lines say why it "
                    "couldn't; then run the install again.")
    return Seen(True, f"The front door serves {ws.site_domain} on port 80.")


_DOOR_SERVICE = {
    "linux": "its service: systemctl status hiro-caddy",
    "win32": "its service: Get-Service hiro-caddy (in PowerShell)",
    "darwin": "its service: sudo launchctl print system/com.hiroleague.caddy",
}


def check_name(facts: Facts, probes: Probes) -> Seen:
    if (skip := _skip_without_door(facts)) is not None:
        return skip
    ws = _ws(facts)
    if isinstance(ws, Seen):
        return ws
    found = probes.resolve(ws.site_domain)
    if not found:
        return Seen(False, f"{ws.site_domain} doesn't answer on this network.", _NAME_FIX.get(facts.system, _NAME_FIX["linux"]))
    mine = probes.own_addresses()
    if not set(found) & mine:
        return Seen(False, f"{ws.site_domain} answers from another device ({', '.join(found)}).",
                    "Another device on the network uses that name. Install with another name for the core: "
                    "hiro service install --name <another name>")
    return Seen(True, f"{ws.site_domain} answers at {', '.join(sorted(set(found) & mine))}.")


_NAME_FIX = {
    "linux": "avahi announces it: check systemctl status avahi-daemon, and that Hiro's log says 'Site name announced'.",
    "win32": "Hiro answers for it on UDP 5353: check that the firewall rule 'Hiro League names (the core, UDP 5353)' "
             "is on, and that no other program holds the name.",
    "darwin": "Hiro answers for it through Bonjour: check that Hiro's log says 'Site name announced'.",
}


def check_gateway(facts: Facts, probes: Probes) -> Seen:
    ws = _ws(facts)
    if isinstance(ws, Seen):
        return ws
    if not ws.gateway_wanted:
        return Seen(True, "No gateway of the core's own: Devices is off, or the workspace uses a gateway run elsewhere.",
                    skipped=True)
    if not probes.tcp(ws.gateway_port):
        return Seen(False, f"The gateway doesn't answer on port {ws.gateway_port}.",
                    "Hiro starts it with the server and again whenever it stops: its log's 'Gateway' lines say why it "
                    "can't, often another program on that port.")
    return Seen(True, f"The gateway answers on port {ws.gateway_port}.")


def check_admin(facts: Facts, probes: Probes) -> Seen:
    ws = _ws(facts)
    if isinstance(ws, Seen):
        return ws
    answer = probes.http(ws.admin_port)
    if answer is None or answer[0] >= 500:
        said = "nothing answers" if answer is None else f"it answers {answer[0]}"
        return Seen(False, f"The admin doesn't answer on port {ws.admin_port} ({said}).",
                    "Hiro opens the admin as it starts: its log says why it can't, often another program on that port.")
    return Seen(True, f"The admin answers at http://localhost:{ws.admin_port}.")


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    check: Callable[[Facts, Probes], Seen]
    wait_s: float  # how long the install waits for its check once it is reached
    stopped_at: str  # the story's title when the install stops here ("Install stopped at the front door")


STEPS: tuple[Step, ...] = (
    Step(SERVICE, "Service registered", check_service, 5.0, "the service"),
    # Until the server answers: a slow PC's first start loaded for well over a minute (the lab's Windows 11)
    Step(STARTED, "Hiro started", check_started, 240.0, "Hiro's start"),
    Step(FRONT_DOOR, "Front door up", check_front_door, 60.0, "the front door"),
    Step(NAME, "Name announced", check_name, 45.0, "the name"),
    Step(GATEWAY, "Gateway started", check_gateway, 45.0, "the gateway"),
    Step(ADMIN, "Admin answers", check_admin, 60.0, "the admin"),
)


# ---------------------------------------------------------------------------
# The list (the admin's panel) and the walk (the install)
# ---------------------------------------------------------------------------


@dataclass
class StepState:
    """One step as the terminal and the admin show it."""

    id: str
    number: int
    title: str
    state: str  # done | failed | not_run | skipped
    detail: str = ""
    fix: str = ""
    already: bool = False  # the walk found it done before doing anything (a second run)
    elapsed_ms: float | None = None


def _state(number: int, step: Step, seen: Seen, **extra: Any) -> StepState:
    state = SKIPPED if seen.skipped else (DONE if seen.done else FAILED)
    return StepState(id=step.id, number=number, title=step.title, state=state, detail=seen.detail,
                     fix="" if seen.done else seen.fix, **extra)


def check_all(facts: Facts, probes: Probes | None = None) -> list[StepState]:
    """Every step's state now, each checked on its own (the admin's panel: what is wrong now, wherever it is). A step
    this process can't read (the service's own workspace, from a terminal without the rights) is not run, not failed:
    `hiro service steps` says once what to do, instead of a false failure on every step."""
    probes = probes or Probes()
    states = []
    for n, step in enumerate(STEPS, 1):
        seen = _safe_check(step, facts, probes)
        if seen.unchecked:
            states.append(StepState(id=step.id, number=n, title=step.title, state=NOT_RUN, detail=NOT_CHECKED))
        else:
            states.append(_state(n, step, seen))
    return states


def _safe_check(step: Step, facts: Facts, probes: Probes) -> Seen:
    try:
        return step.check(facts, probes)
    except Exception:  # noqa: BLE001 — a check that breaks is a bug: logged with its traceback, the step shown failed
        log.error(f"❌ Install step — {step.title}: its check broke", step=step.id, exc_info=True)
        return Seen(False, "Its check broke: something went wrong.", "Hiro's command log has the details.")


@dataclass
class WalkOutcome:
    steps: list[StepState]
    finished: bool  # all six done (or skipped)
    installed: Any = None  # what the service step's action answered, when it ran (ServiceInstallResult)
    stopped_at: str | None = None  # the step's id where it stopped
    admin_port: int | None = None  # where the admin answers, once every step is done
    site_domain: str | None = None
    workspace_path: str | None = None  # the service's workspace, once every step is done (the setup link's)
    setup_link: str | None = None  # the link that makes its opener the owner (tools/service.py), while there is none



def walk(
    facts: Facts,
    actions: Mapping[str, Callable[[], Any]],
    *,
    probes: Probes | None = None,
    on_step: Callable[[StepState], None] = lambda _s: None,
    on_wait: Callable[[Step], None] = lambda _s: None,
    waits: Mapping[str, float] | None = None,
    poll_s: float = _POLL_S,
    marker: Path | None = None,
    logs: Callable[[], bool] | None = None,
) -> WalkOutcome:
    """The install, step by step: from the first step not done, each one's action (when it has one) and then its check,
    waited for; it stops at the first that fails. ``actions`` maps a step's id to what does it (the service step: the
    system's install; Hiro started: the service's start). An action's ServiceError fails its step with its words; any
    other error is a bug, logged with its traceback, the step failed. NeedsRootError and NeedsAdminError go up: the
    command asks for the rights and runs again.

    ``logs`` moves this run's lines into the service's own logs once its workspace is there (ServiceLogs), True once
    they go there: the story is named from then, so the admin's Stories tab lists it. A fresh machine's first steps
    come before the workspace: their lines stay where the command logs (nowhere yet, on a machine with no workspace),
    and a run that stops before Hiro made its workspace is named there too."""
    probes = probes or Probes()
    first_look = [_safe_check(step, facts, probes) for step in STEPS]
    broken = next((i for i, seen in enumerate(first_look) if not seen.done), None)
    stopped = _read_marker(marker)
    again = broken is None and stopped is None
    start = min(i for i in (broken, stopped, 0 if again else None) if i is not None)
    outcome = WalkOutcome(steps=[], finished=False)
    title = "Install"
    moved = bool(logs and logs())
    named = moved
    with story.begin("install.run", area="CLI.INSTALL") as run:
        if named:
            story.named("core.install", title)  # declared in runtime/stories.py (CORE_INSTALL)
        if again:
            log.info("Install — every step was done already: installing again, as asked")
        elif start:
            log.info(f"Install — going on from step {start + 1}, {STEPS[start].title}: the steps before are done",
                     step=STEPS[start].id)
        for i, step in enumerate(STEPS):
            number = i + 1
            if i < start:
                state = _state(number, step, first_look[i], already=True)
                outcome.steps.append(state)
                on_step(state)
                continue
            started = time.perf_counter()
            with story.step("install.step", area="CLI.INSTALL", line=False, step=step.id):
                seen = _do(step, actions, outcome, facts, probes, on_wait, (waits or {}).get(step.id, step.wait_s),
                           poll_s)
                elapsed = round((time.perf_counter() - started) * 1000, 1)
                state = _state(number, step, seen, elapsed_ms=elapsed)
                if not moved and logs:  # once Hiro has made its workspace, the step's own line goes there too
                    moved = logs()
                _say(state, step)
            outcome.steps.append(state)
            on_step(state)
            if moved and not named:  # named on the run's step, not this step's: the story goes on in Hiro's logs
                named = True
                story.named("core.install", title)
            if state.state == FAILED:
                outcome.stopped_at = step.id
                _write_marker(marker, step.id)
                title = f"Install stopped at {step.stopped_at}"
                for j, rest in enumerate(STEPS[i + 1:], number + 1):
                    left = StepState(id=rest.id, number=j, title=rest.title, state=NOT_RUN)
                    outcome.steps.append(left)
                    on_step(left)
                break
        else:
            outcome.finished = True
            title = f"Installed: {sum(1 for s in outcome.steps if s.state == DONE)} steps"
            ws = _ws(facts)
            if isinstance(ws, WorkspaceFacts):
                outcome.admin_port, outcome.site_domain = ws.admin_port, ws.site_domain
                outcome.workspace_path = str(ws.path) if ws.path is not None else None
            _write_marker(marker, None)
        if not named:  # it never reached the service's logs (stopped before Hiro made them): named where it logs
            story.named("core.install", title)
        story.retitle(title)
        run.set(finished=outcome.finished, stopped_at=outcome.stopped_at or "")
    return outcome


def _do(step: Step, actions: Mapping[str, Callable[[], Any]], outcome: WalkOutcome, facts: Facts, probes: Probes,
        on_wait: Callable[[Step], None], wait_s: float, poll_s: float) -> Seen:
    """One step: its action when it has one and its check doesn't pass yet, then its check until it passes or its
    time is up."""
    from hiro_commons.systemd_service import NeedsRootError
    from hiro_commons.winsw_service import NeedsAdminError

    seen = _safe_check(step, facts, probes)
    action = actions.get(step.id)
    if action is not None and (not seen.done or step.id == SERVICE):
        try:
            done = action()
        except (NeedsRootError, NeedsAdminError):
            raise  # the command asks for the rights, then runs again
        except ServiceError as exc:  # expected: its words say what failed
            return Seen(False, str(exc), "Fix what it says, then run the same command again: it goes on from this step.")
        except Exception:  # noqa: BLE001 — a bug: logged with its traceback, the step shown failed, nothing lost
            log.error(f"❌ Install step — {step.title}: its action broke", step=step.id, exc_info=True)
            return Seen(False, "Something went wrong.", "Hiro's command log has the details; run the same command again.")
        if step.id == SERVICE:
            outcome.installed = done
    deadline = time.monotonic() + wait_s
    while True:
        seen = _safe_check(step, facts, probes)
        if seen.done or time.monotonic() >= deadline:
            return seen
        on_wait(step)
        time.sleep(poll_s)


def marker_path(home: Path, service: str) -> Path:
    """Where an install that stopped says so, for the next run: in the Hiro home, beside the programs it installs."""
    return home / "install" / f"{service}.stopped.json"


def _read_marker(marker: Path | None) -> int | None:
    """The step the last install stopped at (its index), or None."""
    if marker is None:
        return None
    try:
        step_id = json.loads(marker.read_text(encoding="utf-8")).get("step")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError):
        log.warning("⚠️ Install — where the last install stopped can't be read: it starts from the first step not "
                    "done", path=str(marker), exc_info=True)
        return None
    return next((i for i, s in enumerate(STEPS) if s.id == step_id), None)


def _write_marker(marker: Path | None, step_id: str | None) -> None:
    """Keep where this install stopped (None: it finished, so the marker goes)."""
    if marker is None:
        return
    try:
        if step_id is None:
            marker.unlink(missing_ok=True)
            return
        marker.parent.mkdir(parents=True, exist_ok=True)
        tmp = marker.with_name(f".{marker.name}.tmp")
        tmp.write_text(json.dumps({"step": step_id}), encoding="utf-8")
        tmp.replace(marker)
    except OSError:
        # Without it the next run starts from the first step not done, which is this one unless it was fixed meanwhile
        log.warning("⚠️ Install — where it stopped couldn't be kept for the next run", path=str(marker),
                    exc_info=True)


def _say(state: StepState, step: Step) -> None:
    """The step's line: INFO when done, one WARNING with its fix when it failed (an expected stop: logs.md)."""
    if state.state == FAILED:
        log.warning(f"⚠️ Install stopped — {state.number}. {step.title}: {state.detail}", step=step.id,
                    detail=state.detail, fix=state.fix, elapsed_ms=state.elapsed_ms)
    else:
        log.info(f"✅ Install step {'skipped' if state.state == SKIPPED else 'done'} — {state.number}. {step.title}",
                 step=step.id, detail=state.detail, elapsed_ms=state.elapsed_ms)


# ---------------------------------------------------------------------------
# Where the facts come from
# ---------------------------------------------------------------------------


def workspace_facts(workspace_path: Path) -> WorkspaceFacts | None:
    """A workspace's facts from its config.json; None when it isn't there yet. Unreadable when this process may not
    read it."""
    from .domain.features import feature_active

    try:
        cfg = json.loads((workspace_path / CONFIG_FILENAME).read_text(encoding="utf-8"))
        return WorkspaceFacts(
            admin_port=int(cfg["admin_port"]),
            site_domain=domain_of(cfg.get("core_name") or DEFAULT_CORE_NAME),
            gateway_port=int(cfg.get("gateway_port") or _default_port("gateway_port")),
            gateway_wanted=feature_active("devices") and bool(cfg.get("gateway_builtin", True)),
            http_port=int(cfg.get("http_port") or _default_port("http_port")),
            path=workspace_path,
        )
    except PermissionError as exc:
        raise Unreadable(_UNREADABLE) from exc
    except (OSError, ValueError, KeyError, TypeError):
        return None  # not made yet (or half written by the first start): the check waits, then says so


def _default_port(name: str) -> int:
    from .domain.config import Config

    return int(Config.model_fields[name].default)


def service_workspace_path(data_dir: Path, workspace: str | None) -> Path | None:
    """The service's workspace (by name or id, else its registry's default) in its data folder's registry."""
    from .domain.workspace import entry_in, registry_in

    try:
        registry = registry_in(data_dir)
    except PermissionError as exc:
        raise Unreadable(_UNREADABLE) from exc
    entry = entry_in(registry, workspace) if registry is not None else None  # None: the first start hasn't made it
    return Path(entry.path) if entry is not None and entry.path else None


_UNREADABLE = "Hiro's workspace can't be read from this terminal: it is the service's own."
NEEDS_RIGHTS = "Run it from an administrator terminal (sudo on Linux and macOS)."
NOT_CHECKED = "not checked from this terminal"


def data_dir_of(status: ServiceStatusResult | ServiceInstallResult) -> Path | None:
    """Where the service's own registry lives: the data folder it names (HIRO_DATA_DIR) on every system. A fix (Ground
    B, phase 13): Linux and the Mac took the service account's home, a person's own folder until the core had its own
    account."""
    return Path(status.data_dir) if status.data_dir else None


@dataclass
class _Cached:
    """The service's status, asked once per poll at most (each check reads it)."""

    ask: Callable[[], ServiceStatusResult]
    at: float = 0.0
    last: ServiceStatusResult | None = None
    ttl_s: float = 0.5

    def __call__(self) -> ServiceStatusResult:
        if self.last is None or time.monotonic() - self.at > self.ttl_s:
            self.last = self.ask()
            self.at = time.monotonic()
        return self.last


INSTALL_LOG = "install"  # the install's own daily file in the service's logs: install-<day>.jsonl


def _give_to_owner(folder: Path, workspace: Path) -> None:
    """As root (Linux and Mac): the service's logs folder, and what is in it, belong to the account that owns the
    workspace.

    Fix: the install, as root, made the folder before the service did, so the service's account couldn't make its own
    log file there and the service never started (a fresh Ubuntu, Nov 30)."""
    import os

    if getattr(os, "geteuid", lambda: None)() != 0:
        return
    owner = workspace.stat()
    for path in (folder, *folder.iterdir()):
        os.chown(path, owner.st_uid, owner.st_gid)


@dataclass
class ServiceLogs:
    """The walk's ``logs``: moves this process's lines into the service's own logs once its workspace is there, so the
    install's story is kept where the admin reads it. Its own file, not the CLI's: on Linux and macOS the install runs
    as root, and a root-owned cli-<day>.jsonl in the service user's folder would refuse that user's own commands."""

    facts: Facts
    start: Callable[..., Any] | None = None  # Logger.start (a test hands in its own: the foundation is process-wide)
    moved: bool = False
    gave_up: bool = False

    def __call__(self) -> bool:
        if self.moved or self.gave_up:
            return self.moved
        try:
            ws = self.facts.workspace()
        except Unreadable:
            return False
        if ws is None or ws.path is None:
            return False  # not made yet: asked again after the next step
        from hiro_commons.log import Logger

        from .domain.config import load_config, resolve_log_dir

        try:
            folder = resolve_log_dir(ws.path, load_config(ws.path))
            folder.mkdir(parents=True, exist_ok=True)
            # Today's file made here, so it is given too: the log opens it only at its first line, as root. A fix
            # (Ground B, phase 13): a root-owned install-<day>.jsonl stayed in the core's account's data.
            from datetime import datetime

            from hiro_commons.logging_foundation.daily import file_name

            (folder / file_name(INSTALL_LOG, datetime.now().astimezone().date())).touch()
            _give_to_owner(folder, ws.path)  # before the first line: the service is starting and opens its own file
            # Off the terminal from here. Fix: each step was said twice there, as its log line and as its step line.
            (self.start or Logger.start)(folder, name=INSTALL_LOG, service="cli", console=False)
            _give_to_owner(folder, ws.path)  # what starting made there (crash.log)
        except (OSError, ValueError):
            # The install goes on, its lines where the command logs; asked once, not after every step
            self.gave_up = True
            log.warning("⚠️ Install — its lines can't go into Hiro's own logs: they stay in this command's",
                        path=str(ws.path), exc_info=True)
            return False
        self.moved = True
        return True


def facts_for_install(workspace: str | None, status: Callable[[], ServiceStatusResult], service: str) -> Facts:
    """The facts where the install runs (an administrator's or root's terminal): the service manager, and the service's
    own workspace in its data folder once its first start made it."""
    cached = _Cached(status)

    def ws() -> WorkspaceFacts | None:  # closes over the cached status and the workspace asked for
        try:
            st = cached()
        except ServiceError:
            return None
        if not st.installed:
            return None
        data_dir = data_dir_of(st)
        path = service_workspace_path(data_dir, workspace) if data_dir is not None else None
        return workspace_facts(path) if path is not None else None

    return Facts(service=service, status=cached, front_door=not workspace, workspace=ws)


def facts_in_server(workspace_path: Path, workspace_name: str, config: Any) -> Facts:
    """The facts inside the running server (the admin's panel): how it was started (a service, or a terminal), its
    own config, and the service manager's answer about its service."""
    import os

    from .constants import ENV_SERVICE_MANAGER
    from .domain.features import feature_active
    from .domain.front_door import ENV_FRONT_DOOR

    manager = os.environ.get(ENV_SERVICE_MANAGER, "")
    as_service = manager in ("systemd", "winsw", "launchd")
    # Only the default service gets the machine's front door (HIRO_FRONT_DOOR); a named workspace's service is
    # hiro-<the workspace it was installed for>, by its name.
    door = bool(os.environ.get(ENV_FRONT_DOOR, "").strip())
    service_for = None if door else workspace_name
    from . import linux_service as ls

    service = ls.service_name(service_for)
    ws = WorkspaceFacts(
        admin_port=int(config.admin_port),
        site_domain=domain_of(config.core_name or DEFAULT_CORE_NAME),
        gateway_port=int(config.gateway_port),
        gateway_wanted=feature_active("devices") and bool(config.gateway_builtin),
        http_port=int(config.http_port),
    )
    status = None
    if as_service:
        from .tools.service import system_module

        status = _Cached(lambda: system_module().status(workspace=service_for))
    return Facts(service=service, status=status, front_door=door, workspace=lambda: ws)
