"""The core's install, step by step (install_steps.py; Onboarding phase 2): each step's check, its failure line (level
and fields, logs.md), a second run going on from the failure, the story it tells, and the terminal's lines."""

from __future__ import annotations

import http.server
import json
import logging
import threading
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.systemd_service import ServiceError
from hirocli import install_steps as steps
from hirocli.tools.service_models import ServiceInstallResult, ServiceStatusResult

WS = steps.WorkspaceFacts(admin_port=18083, site_domain="hiro.local", gateway_port=18090, gateway_wanted=True,
                          http_port=18080)


def _status(**over: Any) -> ServiceStatusResult:
    base = dict(service="hiro", manager="winsw", installed=True, running=True, state="RUNNING", detail="",
                at_boot=True, boot_detail="AUTO_START", main_pid=42, active_since_iso=None, user="NT SERVICE\\hiro",
                restarts=None, definition_path="C:/x/hiro.xml", secrets_file="C:/x/hiro.env",
                install_command="hiro service install", logs="C:/ProgramData/HiroLeague/data/logs")
    base.update(over)
    return ServiceStatusResult(**base)


@dataclass
class Machine:
    """What a machine answers: every step passes until a test changes one thing."""

    status: ServiceStatusResult = field(default_factory=_status)
    status_error: str = ""
    ws: steps.WorkspaceFacts | None = WS
    door: tuple[int, str, str] | None = (200, "Caddy", "<!doctype html>admin")
    names: list[str] = field(default_factory=lambda: ["192.168.1.20"])
    mine: set[str] = field(default_factory=lambda: {"127.0.0.1", "192.168.1.20"})
    gateway: bool = True
    admin: tuple[int, str, str] | None = (200, "uvicorn", "<!doctype html>")
    control: tuple[int, str, str] | None = (401, "uvicorn", '{"detail": "the control port needs its token"}')

    def ask_status(self) -> ServiceStatusResult:
        if self.status_error:
            raise ServiceError(self.status_error)
        return self.status

    def facts(self, *, front_door: bool = True, as_service: bool = True) -> steps.Facts:
        return steps.Facts(service="hiro", status=self.ask_status if as_service else None, front_door=front_door,
                           workspace=lambda: self.ws, system="win32")


class FakeProbes(steps.Probes):
    def __init__(self, machine: Machine) -> None:
        self.m = machine

    def tcp(self, port: int) -> bool:
        return self.m.gateway if port == WS.gateway_port else False

    def http(self, port: int, host: str | None = None) -> tuple[int, str, str] | None:
        if port == 80:
            return self.m.door
        return self.m.control if port == WS.http_port else self.m.admin

    def resolve(self, name: str) -> list[str]:
        return list(self.m.names)

    def own_addresses(self) -> set[str]:
        return set(self.m.mine)


# The way to break each step, and what its line must then say
BREAKS: dict[str, tuple[dict[str, Any], str]] = {
    steps.SERVICE: ({"status": _status(installed=False, running=False)}, "isn't registered"),
    steps.STARTED: ({"status": _status(running=False, state="STOPPED", detail="exit code 1")}, "not running"),
    steps.FRONT_DOOR: ({"door": None}, "Nothing answers on port 80"),
    steps.NAME: ({"names": []}, "doesn't answer on this network"),
    steps.GATEWAY: ({"gateway": False}, "doesn't answer on port 18090"),
    steps.ADMIN: ({"admin": None}, "doesn't answer on port 18083"),
}


def _broken(step_id: str) -> Machine:
    m = Machine()
    for key, value in BREAKS[step_id][0].items():
        setattr(m, key, value)
    return m


def _check(step_id: str, machine: Machine, **facts: Any) -> steps.Seen:
    step = next(s for s in steps.STEPS if s.id == step_id)
    return step.check(machine.facts(**facts), FakeProbes(machine))


# ---------------------------------------------------------------------------
# Each check: done, and not done with what was seen and what to do
# ---------------------------------------------------------------------------


def test_every_step_is_done_on_a_machine_that_works() -> None:
    m = Machine()
    states = steps.check_all(m.facts(), FakeProbes(m))
    assert [s.id for s in states] == ["service", "started", "front_door", "name", "gateway", "admin"]
    assert [s.state for s in states] == ["done"] * 6
    assert all(s.fix == "" for s in states)


@pytest.mark.parametrize("step_id", list(BREAKS))
def test_a_broken_step_says_what_was_seen_and_what_to_do(step_id: str) -> None:
    seen = _check(step_id, _broken(step_id))
    assert not seen.done
    assert BREAKS[step_id][1] in seen.detail
    assert seen.fix


def test_a_service_that_doesnt_start_at_boot_is_not_registered_right() -> None:
    seen = _check(steps.SERVICE, Machine(status=_status(at_boot=False, boot_detail="DEMAND_START")))
    assert not seen.done and "doesn't start at boot" in seen.detail


def test_a_stopped_service_points_at_its_log() -> None:
    seen = _check(steps.STARTED, _broken(steps.STARTED))
    assert "hiro service start" in seen.fix and "C:/ProgramData/HiroLeague/data/logs" in seen.fix


def test_a_service_manager_that_cant_be_asked_says_its_words() -> None:
    seen = _check(steps.SERVICE, Machine(status_error="sc.exe isn't there"))
    assert not seen.done and "sc.exe isn't there" in seen.detail


def test_hiro_running_before_its_workspace_is_made_waits_for_it() -> None:
    seen = _check(steps.STARTED, Machine(ws=None))
    assert not seen.done and "isn't made yet" in seen.detail and "within a minute" in seen.fix


def test_hiro_is_started_only_once_its_server_answers_its_control_port() -> None:
    """The lab's Windows 11 (Dec 9, 2026): its process ran and its workspace was there from an earlier start, yet the
    server was still loading, and the front door's wait ran out behind it. Any answer counts: the port asks for its
    token."""
    seen = _check(steps.STARTED, Machine(control=None))
    assert not seen.done and "doesn't answer on port 18080 yet" in seen.detail and "slow PC" in seen.fix
    assert _check(steps.STARTED, Machine()).done


def test_the_front_doors_wait_starts_once_the_server_answers() -> None:
    machine = Machine(control=None, door=None)
    asked: list[str] = []
    probes = FakeProbes(machine)
    real = probes.http

    def slow_first_start(port: int, host: str | None = None) -> tuple[int, str, str] | None:
        if port == WS.http_port:
            asked.append("control")
            if asked.count("control") >= 3:  # the server's start is done: its names reach the front door at once
                machine.control, machine.door = (401, "uvicorn", ""), (200, "Caddy", "admin")
        elif port == 80:
            asked.append("door")
        return real(port, host)

    probes.http = slow_first_start  # type: ignore[method-assign]
    outcome = steps.walk(machine.facts(), Actions(machine).map(), probes=probes,
                         waits={steps.STARTED: 5.0, steps.FRONT_DOOR: 0.0}, poll_s=0.0)
    assert outcome.finished
    # The walk's first look asks each step once; after it, the front door is asked only once the server answered
    answered = [i for i, what in enumerate(asked) if what == "control"][2]
    first_look_door = asked.index("door")
    assert [i for i, what in enumerate(asked) if what == "door" and first_look_door < i < answered] == []


def test_an_unreadable_workspace_says_to_run_as_an_administrator() -> None:
    m = Machine()

    def unreadable() -> steps.WorkspaceFacts:
        raise steps.Unreadable("Hiro's workspace can't be read from this terminal: it is the service's own.")

    facts = replace(m.facts(), workspace=unreadable)
    seen = steps.check_admin(facts, FakeProbes(m))
    assert not seen.done and "can't be read" in seen.detail and "administrator" in seen.fix


def _unreadable() -> steps.WorkspaceFacts:
    raise steps.Unreadable("Hiro's workspace can't be read from this terminal: it is the service's own.")


def test_steps_a_terminal_cant_read_are_not_checked_rather_than_failed() -> None:
    m = Machine()
    states = steps.check_all(replace(m.facts(), workspace=_unreadable), FakeProbes(m))
    assert states[0].state == "done"  # the service manager answers anyone
    assert [s.state for s in states[1:]] == ["not_run"] * 5
    assert all(s.detail == steps.NOT_CHECKED and s.fix == "" for s in states[1:])


def test_the_install_never_goes_past_a_step_it_cant_read() -> None:
    m = Machine()
    outcome = steps.walk(replace(m.facts(), workspace=_unreadable), Actions(m).map(), probes=FakeProbes(m),
                         waits={s.id: 0.0 for s in steps.STEPS}, poll_s=0.0)
    assert outcome.stopped_at == steps.STARTED and outcome.steps[1].state == "failed"


def test_another_program_on_port_80_is_named() -> None:
    seen = _check(steps.FRONT_DOOR, Machine(door=(200, "Microsoft-IIS/10.0", "<html>")))
    assert not seen.done and "Microsoft-IIS/10.0" in seen.detail


def test_the_front_door_that_doesnt_serve_the_name_yet_is_not_up() -> None:
    seen = _check(steps.FRONT_DOOR, Machine(door=(404, "Caddy", "<h1>No app answers to this name</h1>")))
    assert not seen.done and "doesn't serve hiro.local yet" in seen.detail


def test_the_front_door_is_up_while_the_admin_behind_it_still_starts() -> None:
    assert _check(steps.FRONT_DOOR, Machine(door=(502, "Caddy", ""))).done  # the admin's own step comes later


def test_a_name_another_device_answers_to_is_a_clash() -> None:
    seen = _check(steps.NAME, Machine(names=["192.168.1.10"]))
    assert not seen.done and "another device" in seen.detail and "--name" in seen.fix


def test_a_named_workspaces_service_has_no_front_door_or_name_to_check() -> None:
    m = _broken(steps.FRONT_DOOR)
    states = steps.check_all(m.facts(front_door=False), FakeProbes(m))
    assert [s.state for s in states] == ["done", "done", "skipped", "skipped", "done", "done"]


def test_a_core_without_its_own_gateway_skips_that_step() -> None:
    m = Machine(ws=replace(WS, gateway_wanted=False), gateway=False)
    assert steps.check_all(m.facts(), FakeProbes(m))[4].state == "skipped"


def test_a_core_run_from_a_terminal_shows_it_is_not_a_service() -> None:
    m = Machine()
    states = steps.check_all(m.facts(front_door=False, as_service=False), FakeProbes(m))
    assert states[0].state == "failed" and "terminal" in states[0].detail and "hiro service install" in states[0].fix
    assert [s.state for s in states[1:]] == ["done", "skipped", "skipped", "done", "done"]


def test_an_admin_that_answers_an_error_is_not_answering() -> None:
    assert not _check(steps.ADMIN, Machine(admin=(500, "uvicorn", ""))).done


# ---------------------------------------------------------------------------
# The walk: stops at a failure with its line, goes on from it on a second run
# ---------------------------------------------------------------------------


@dataclass
class Actions:
    machine: Machine
    calls: list[str] = field(default_factory=list)
    install_error: Exception | None = None

    def install(self) -> ServiceInstallResult:
        self.calls.append("install")
        if self.install_error is not None:
            raise self.install_error
        self.machine.status = _status()
        return ServiceInstallResult(
            service="hiro", manager="winsw", user="NT SERVICE\\hiro", definition_path="d", secrets_file="s",
            secrets_file_created=True, exec_start="hiro start -f", started=True, edit_secrets="e",
            restart_command="r", logs="l",
        )

    def start(self) -> None:
        self.calls.append("start")
        self.machine.status = _status()

    def map(self) -> dict[str, Any]:
        return {steps.SERVICE: self.install, steps.STARTED: self.start}


def _walk(machine: Machine, actions: Actions | None = None, marker: Path | None = None,
          **facts: Any) -> steps.WalkOutcome:
    actions = actions or Actions(machine)
    zero = {s.id: 0.0 for s in steps.STEPS}
    return steps.walk(machine.facts(**facts), actions.map(), probes=FakeProbes(machine), waits=zero, poll_s=0.0,
                      marker=marker)


def _records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "CLI.INSTALL"]


@pytest.fixture
def lines(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    caplog.set_level(logging.DEBUG, logger="CLI.INSTALL")
    yield caplog


@pytest.mark.parametrize("step_id", [s.id for s in steps.STEPS if s.id != steps.SERVICE])
def test_each_steps_failure_is_one_warning_with_its_step_detail_and_fix(step_id: str, lines) -> None:
    machine = _broken(step_id)
    if step_id == steps.STARTED:  # its action starts the service: a service that stays stopped is the failure
        actions = Actions(machine)
        actions.start = lambda: actions.calls.append("start")  # type: ignore[method-assign]
    else:
        actions = Actions(machine)
    outcome = _walk(machine, actions)
    number = next(i for i, s in enumerate(steps.STEPS, 1) if s.id == step_id)
    assert not outcome.finished and outcome.stopped_at == step_id
    failed = [r for r in _records(lines) if r.levelno == logging.WARNING and r.getMessage().startswith("⚠️ Install stopped")]
    assert len(failed) == 1
    record = failed[0]
    title = steps.STEPS[number - 1].title
    assert record.getMessage().startswith(f"⚠️ Install stopped — {number}. {title}: ")
    fields = getattr(record, ATTRIBUTES)
    assert fields["step"] == step_id
    assert BREAKS[step_id][1] in fields["detail"]
    assert fields["fix"]
    assert isinstance(fields["elapsed_ms"], float)
    assert [s.state for s in outcome.steps][number:] == ["not_run"] * (6 - number)


def test_the_service_steps_failure_carries_the_systems_words(lines) -> None:
    machine = _broken(steps.SERVICE)
    actions = Actions(machine, install_error=ServiceError("Downloading Caddy failed: the connection was refused"))
    outcome = _walk(machine, actions)
    assert outcome.stopped_at == steps.SERVICE
    record = next(r for r in _records(lines) if r.levelno == logging.WARNING)
    fields = getattr(record, ATTRIBUTES)
    assert fields["step"] == "service" and "Downloading Caddy failed" in fields["detail"]
    assert "run the same command again" in fields["fix"]


def test_an_action_that_breaks_is_an_error_with_its_traceback_and_a_failed_step(lines) -> None:
    machine = _broken(steps.SERVICE)
    outcome = _walk(machine, Actions(machine, install_error=KeyError("boom")))
    assert outcome.steps[0].state == "failed" and outcome.steps[0].detail == "Something went wrong."
    errors = [r for r in _records(lines) if r.levelno == logging.ERROR]
    assert errors and errors[0].exc_info is not None


def test_a_second_run_goes_on_from_the_failed_step(lines, tmp_path: Path) -> None:
    marker = steps.marker_path(tmp_path, "hiro")
    machine = _broken(steps.SERVICE)
    machine.door = None  # the first run will stop at the front door
    actions = Actions(machine)
    first = _walk(machine, actions, marker)
    assert first.stopped_at == steps.FRONT_DOOR and actions.calls == ["install"]
    assert json.loads(marker.read_text(encoding="utf-8")) == {"step": "front_door"}

    machine.door = (200, "Caddy", "admin")  # the person fixed it: every check passes now
    again = Actions(machine)
    second = _walk(machine, again, marker)
    assert second.finished
    assert again.calls == []  # neither registered nor started again
    assert [s.already for s in second.steps] == [True, True, False, False, False, False]
    assert any("going on from step 3, Front door up" in r.getMessage() for r in _records(lines))
    assert not marker.exists()  # finished: the next run installs again, as asked


def test_a_step_that_broke_before_the_marked_one_is_where_the_run_goes_on(tmp_path: Path) -> None:
    marker = steps.marker_path(tmp_path, "hiro")
    marker.parent.mkdir(parents=True)
    marker.write_text(json.dumps({"step": "admin"}), encoding="utf-8")
    machine = _broken(steps.STARTED)  # stopped since the last run
    actions = Actions(machine)
    outcome = _walk(machine, actions, marker)
    assert outcome.finished and actions.calls == ["start"]
    assert [s.already for s in outcome.steps] == [True, False, False, False, False, False]


def test_a_marker_that_cant_be_read_is_said_and_the_run_starts_from_what_is_not_done(lines, tmp_path: Path) -> None:
    marker = steps.marker_path(tmp_path, "hiro")
    marker.parent.mkdir(parents=True)
    marker.write_text("{not json", encoding="utf-8")
    machine = _broken(steps.GATEWAY)
    outcome = _walk(machine, Actions(machine), marker)
    assert outcome.stopped_at == steps.GATEWAY
    assert any(r.levelno == logging.WARNING and "can't be read" in r.getMessage() for r in _records(lines))


def test_a_registered_but_stopped_service_is_started_not_installed_again() -> None:
    machine = _broken(steps.STARTED)
    actions = Actions(machine)
    assert _walk(machine, actions).finished
    assert actions.calls == ["start"]


def _as_a_person(machine: Machine, account: str = "michel") -> steps.Facts:
    """A Linux machine whose registered, running service is a person's: its data is in that person's folder, so the
    install finds no workspace where the core's own account keeps it."""
    machine.status = _status(manager="systemd", user=account, install_command="sudo hiro service install")
    machine.ws = None
    return replace(machine.facts(), system="linux")


def test_a_core_that_runs_as_a_person_is_not_registered_right() -> None:
    seen = steps.check_service(_as_a_person(Machine()), steps.Probes())
    assert not seen.done and "runs as michel, a person's account" in seen.detail
    assert "sudo hiro service install" in seen.fix


@pytest.mark.parametrize(("system", "account"), [("linux", "hiro"), ("linux", "root"), ("darwin", "hiro"),
                                                 ("win32", "NT SERVICE\\hiro"), ("win32", "michel")])
def test_a_core_under_its_own_account_is_registered(system: str, account: str) -> None:
    facts = replace(Machine(status=_status(user=account)).facts(), system=system)
    assert steps.check_service(facts, steps.Probes()).done


def test_the_install_moves_a_core_that_runs_as_a_person(tmp_path: Path) -> None:
    # Simone, December 10, 2026: step 1 "done already", then 90 s at "its workspace isn't made yet", nothing moved.
    # The stop's marker of that run is there too: the run still starts at the service step.
    marker = steps.marker_path(tmp_path, "hiro")
    marker.parent.mkdir(parents=True)
    marker.write_text(json.dumps({"step": "started"}), encoding="utf-8")
    machine = Machine()
    facts = _as_a_person(machine)
    actions = Actions(machine)

    def install() -> ServiceInstallResult:  # the move: the core runs as its own account, its workspace in its place
        result = actions.install()
        machine.status, machine.ws = _status(manager="systemd", user="hiro"), WS
        return result

    zero = {s.id: 0.0 for s in steps.STEPS}
    outcome = steps.walk(facts, {**actions.map(), steps.SERVICE: install}, probes=FakeProbes(machine), waits=zero,
                         poll_s=0.0, marker=marker)
    assert actions.calls == ["install"]
    assert outcome.finished and not marker.exists()


def test_a_run_that_finds_every_step_done_installs_again_as_asked(lines) -> None:
    machine = Machine()
    actions = Actions(machine)
    outcome = _walk(machine, actions)
    assert outcome.finished and actions.calls == ["install"]
    assert outcome.installed is not None
    assert (outcome.admin_port, outcome.site_domain) == (18083, "hiro.local")


def test_the_walk_waits_for_a_step_that_comes_up_by_itself() -> None:
    machine = Machine(door=None)
    tries = {"n": 0}
    probes = FakeProbes(machine)
    real = probes.http

    def door_comes_up(port: int, host: str | None = None) -> tuple[int, str, str] | None:
        if port == 80:
            tries["n"] += 1
            if tries["n"] >= 3:
                machine.door = (200, "Caddy", "admin")
        return real(port, host)

    probes.http = door_comes_up  # type: ignore[method-assign]
    outcome = steps.walk(machine.facts(), Actions(machine).map(), probes=probes, waits={steps.FRONT_DOOR: 5.0},
                         poll_s=0.0)
    assert outcome.finished and tries["n"] >= 3


def _story_lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [getattr(r, ATTRIBUTES, {}) or {} for r in caplog.records]


def test_the_install_is_the_core_install_story_titled_by_its_outcome(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    _walk(Machine())
    ends = [a for a in _story_lines(caplog) if a.get("story.name") == "core.install" and a.get("step") == "install.run"]
    assert ends and ends[-1]["story.title"] == "Installed: 6 steps" and ends[-1]["story.kind"] == "job"

    caplog.clear()
    _walk(_broken(steps.FRONT_DOOR))
    ends = [a for a in _story_lines(caplog) if a.get("story.name") == "core.install" and a.get("step") == "install.run"]
    assert ends[-1]["story.title"] == "Install stopped at the front door"


def _namings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The story's first line (naming it), not its end line."""
    return [r for r in caplog.records
            if (getattr(r, ATTRIBUTES, {}) or {}).get("story.name") == "core.install" and r.msg != "%s took %s"
            and "step" not in (getattr(r, ATTRIBUTES, {}) or {})]


def test_the_story_is_named_once_its_lines_reach_hiros_own_logs(caplog) -> None:
    """A fresh install: the workspace comes with Hiro's first start, so the lines move during step 2 and the story is
    named from there, its step 2 line already in Hiro's logs."""
    caplog.set_level(logging.DEBUG)
    machine = Machine()
    events: list[str] = []
    answers = iter([False, False, True])  # before the walk, after step 1, after step 2

    def logs() -> bool:
        moved = next(answers)
        events.append("moved" if moved else "not yet")
        return moved

    class Lines(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.getMessage().startswith("✅ Install step done — 2."):
                events.append("step 2 said")

    handler = Lines()
    logging.getLogger("CLI.INSTALL").addHandler(handler)
    try:
        outcome = steps.walk(machine.facts(), Actions(machine).map(), probes=FakeProbes(machine),
                             waits={s.id: 0.0 for s in steps.STEPS}, poll_s=0.0, logs=logs)
    finally:
        logging.getLogger("CLI.INSTALL").removeHandler(handler)
    assert outcome.finished
    assert events == ["not yet", "not yet", "moved", "step 2 said"]  # asked no more once moved
    assert len(_namings(caplog)) == 1


def test_a_story_that_never_reaches_hiros_logs_is_still_named_once(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    machine = _broken(steps.SERVICE)
    outcome = steps.walk(machine.facts(), Actions(machine, install_error=ServiceError("no")).map(),
                         probes=FakeProbes(machine), waits={s.id: 0.0 for s in steps.STEPS}, poll_s=0.0,
                         logs=lambda: False)
    assert outcome.stopped_at == steps.SERVICE
    assert len(_namings(caplog)) == 1


def test_the_install_moves_its_lines_into_the_services_own_logs_once(tmp_path: Path) -> None:
    data = _service_data(tmp_path, admin_port=18087)
    ws = steps.workspace_facts(data / "workspaces" / "home")
    there: dict[str, Any] = {"ws": None}
    started: list[tuple[Path, str]] = []
    facts = replace(Machine().facts(), workspace=lambda: there["ws"])
    to_logs = steps.ServiceLogs(
        facts, start=lambda folder, *, name, service, console: started.append((folder, name, console)))
    assert to_logs() is False and started == []  # Hiro hasn't made its workspace yet
    there["ws"] = ws
    assert to_logs() is True and to_logs() is True
    # Its own file, moved once, and off the terminal: the step lines are what a person reads there
    assert started == [(data / "workspaces" / "home" / "logs", "install", False)]


def test_as_root_the_services_logs_stay_its_own_accounts(tmp_path: Path, monkeypatch) -> None:
    """Fixed: the install, as root, made the service's logs folder first, so the service's account couldn't write its
    own log file there and the service never started (a fresh Ubuntu, Nov 30)."""
    import os

    data = _service_data(tmp_path, admin_port=18087)
    ws = steps.workspace_facts(data / "workspaces" / "home")
    logs = data / "workspaces" / "home" / "logs"
    owner = ws.path.stat()
    given: list[tuple[str, int, int]] = []
    seen_at_start: list[list[str]] = []

    def start(folder: Path, **_: Any) -> None:
        seen_at_start.append([name for name, *_ in given])  # the folder is the account's before the first line
        (folder / "crash.log").touch()  # what starting the logs makes

    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: given.append((Path(path).name, uid, gid)), raising=False)
    to_logs = steps.ServiceLogs(replace(Machine().facts(), workspace=lambda: ws), start=start)

    assert to_logs() is True
    assert logs.is_dir()
    # The install's own file for today is the account's before its first line too (fixed, Ground B phase 13: the log
    # opened it as root, and a root-owned install-<day>.jsonl stayed in the core's data)
    assert len(seen_at_start) == 1 and seen_at_start[0][0] == "logs"
    assert any(n.startswith("install-") and n.endswith(".jsonl") for n in seen_at_start[0])
    assert ("crash.log", owner.st_uid, owner.st_gid) in given
    assert all((uid, gid) == (owner.st_uid, owner.st_gid) for _, uid, gid in given)


def test_not_as_root_the_install_changes_no_owner(tmp_path: Path, monkeypatch) -> None:
    import os

    data = _service_data(tmp_path, admin_port=18087)
    ws = steps.workspace_facts(data / "workspaces" / "home")

    def refuse(*a: Any) -> None:
        raise AssertionError("an owner was changed")

    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(os, "chown", refuse, raising=False)
    assert steps.ServiceLogs(replace(Machine().facts(), workspace=lambda: ws), start=lambda folder, **_: None)() is True


def test_logs_that_cant_be_opened_are_said_once_and_the_install_goes_on(tmp_path: Path, lines) -> None:
    data = _service_data(tmp_path, admin_port=18087)
    ws = steps.workspace_facts(data / "workspaces" / "home")
    tries: list[int] = []

    def refuses(folder: Path, **_: Any) -> None:
        tries.append(1)
        raise PermissionError("denied")

    to_logs = steps.ServiceLogs(replace(Machine().facts(), workspace=lambda: ws), start=refuses)
    assert to_logs() is False and to_logs() is False
    assert tries == [1]
    warned = [r for r in _records(lines) if r.levelno == logging.WARNING and "Hiro's own logs" in r.getMessage()]
    assert len(warned) == 1


def test_a_named_workspaces_install_counts_only_its_steps(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    outcome = _walk(Machine(), front_door=False)
    assert outcome.finished
    ends = [a for a in _story_lines(caplog) if a.get("story.name") == "core.install" and a.get("step") == "install.run"]
    assert ends[-1]["story.title"] == "Installed: 4 steps"


# ---------------------------------------------------------------------------
# Where the facts come from, and what the probes see
# ---------------------------------------------------------------------------


def _service_data(tmp_path: Path, **cfg: Any) -> Path:
    ws = tmp_path / "workspaces" / "home"
    ws.mkdir(parents=True)
    (ws / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    registry = {"default_workspace": "id-1", "workspaces": {"id-1": {"id": "id-1", "name": "home", "path": str(ws), "port_slot": 0}}}
    (tmp_path / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
    return tmp_path


def test_the_install_reads_the_services_own_workspace(tmp_path: Path) -> None:
    data = _service_data(tmp_path, admin_port=18087, core_name="home", gateway_port=18091, http_port=18086)
    facts = steps.facts_for_install("home", lambda: _status(data_dir=str(data)), service="hiro-home")
    ws = facts.workspace()
    assert ws is not None and (ws.admin_port, ws.site_domain, ws.gateway_port, ws.http_port) == (
        18087, "home.local", 18091, 18086)
    facts = steps.facts_for_install(None, lambda: _status(data_dir=str(data)), service="hiro")  # its default
    assert facts.workspace() is not None and facts.front_door


def test_a_service_folder_not_made_yet_has_no_workspace(tmp_path: Path) -> None:
    facts = steps.facts_for_install(None, lambda: _status(data_dir=str(tmp_path / "missing")), service="hiro")
    assert facts.workspace() is None


def test_an_unregistered_service_has_no_workspace_to_read(tmp_path: Path) -> None:
    data = _service_data(tmp_path, admin_port=18087)
    facts = steps.facts_for_install(None, lambda: _status(installed=False, data_dir=str(data)), service="hiro")
    assert facts.workspace() is None


class _Page(http.server.BaseHTTPRequestHandler):
    def version_string(self) -> str:  # the Server header, as Caddy's
        return "Caddy"

    def do_GET(self) -> None:  # noqa: N802 — http.server's name
        body = f"host={self.headers.get('Host')}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


@pytest.fixture
def page() -> Iterator[int]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_http_probe_asks_for_the_name_and_reads_the_server(page: int) -> None:
    assert steps.Probes().http(page, "hiro.local") == (200, "Caddy", "host=hiro.local")


class _PassedOn(_Page):
    """A page the front door passes on, as Caddy answers it: the program's own Server header, Caddy named in Via."""

    def version_string(self) -> str:
        return "uvicorn"

    def end_headers(self) -> None:
        self.send_header("Via", "1.1 Caddy")
        super().end_headers()


def test_a_page_the_front_door_passes_on_is_the_front_doors(monkeypatch) -> None:
    """Fixed: a working front door was taken for another program on port 80, and the install stopped there."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _PassedOn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        answer = steps.Probes().http(server.server_address[1], "hiro.local")
    finally:
        server.shutdown()
        server.server_close()
    assert answer == (200, "uvicorn, 1.1 Caddy", "host=hiro.local")
    assert _check(steps.FRONT_DOOR, Machine(door=answer)).done


def test_the_probes_see_nothing_where_nothing_listens(page: int) -> None:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert steps.Probes().http(free) is None
    assert steps.Probes().tcp(free) is False
    assert steps.Probes().tcp(page) is True


# ---------------------------------------------------------------------------
# The terminal: each step's line, the stop and what to do
# ---------------------------------------------------------------------------


def test_the_install_command_prints_the_failed_steps_fix_and_exits_1(monkeypatch, tmp_path: Path) -> None:
    from hirocli.commands import app as app_module
    from hirocli.tools import service as service_tools

    monkeypatch.setenv("HIRO_HOME", str(tmp_path))  # where the stop's marker goes

    machine = _broken(steps.SERVICE)
    machine.names = []  # it will stop at the name
    actions = Actions(machine)

    class System:
        @staticmethod
        def require_install_rights(**_: Any) -> None:
            return None

        @staticmethod
        def status(workspace: str | None = None) -> ServiceStatusResult:
            return machine.ask_status()

        @staticmethod
        def start(workspace: str | None = None) -> None:
            actions.start()

    monkeypatch.setattr(service_tools, "system_module", lambda: System)
    monkeypatch.setattr(service_tools.ServiceInstallTool, "execute", lambda self, **_: actions.install())
    monkeypatch.setattr(steps, "Probes", lambda: FakeProbes(machine))
    monkeypatch.setattr(steps, "facts_for_install",
                        lambda workspace, status, service: machine.facts())
    zero = {s.id: 0.0 for s in steps.STEPS}
    real_walk = steps.walk
    monkeypatch.setattr(steps, "walk", lambda *a, **k: real_walk(*a, **{**k, "waits": zero, "poll_s": 0.0}))

    result = CliRunner().invoke(app_module.app, ["service", "install"])
    assert result.exit_code == 1, result.output
    out = result.output
    assert "1. Service registered" in out and "3. Front door up" in out
    assert "4. Name announced" in out and "hiro.local doesn't answer on this network" in out
    assert "What to do:" in out and "UDP 5353" in out
    assert "5. Gateway started  · not run" in out
    assert "The install stopped at step 4, name announced." in out and "goes on from this one" in out
    assert json.loads(steps.marker_path(tmp_path, "hiro").read_text(encoding="utf-8")) == {"step": "name"}


def test_the_admins_setup_tab_reads_the_steps_of_its_own_server(monkeypatch, tmp_path: Path) -> None:
    """The Install steps' route: every step checked on the running server, in the panel's shape. A core run from a
    terminal is no service: step 1 says so, with what to do."""
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from hirocli.admin_svelte.routes.install_steps import install_steps_router
    from hirocli.constants import ENV_SERVICE_MANAGER
    from hirocli.domain.front_door import ENV_FRONT_DOOR

    monkeypatch.delenv(ENV_SERVICE_MANAGER, raising=False)
    monkeypatch.delenv(ENV_FRONT_DOOR, raising=False)
    monkeypatch.setattr(steps, "Probes", lambda: FakeProbes(Machine()))
    app = FastAPI()
    app.state.ctx = SimpleNamespace(
        workspace_path=tmp_path, workspace_name="home",
        config=SimpleNamespace(admin_port=18083, core_name="hiro", gateway_port=18090, gateway_builtin=True,
                               http_port=18080),
    )
    app.include_router(install_steps_router, prefix="/api")

    answer = TestClient(app).get("/api/install-steps")
    assert answer.status_code == 200
    rows = answer.json()["steps"]
    assert [r["id"] for r in rows] == ["service", "started", "front_door", "name", "gateway", "admin"]
    assert set(rows[0]) == {"id", "number", "title", "state", "detail", "fix"}
    assert rows[0]["state"] == "failed" and "not as a service" in rows[0]["detail"]
    assert "hiro service install" in rows[0]["fix"]


def test_steps_from_a_terminal_without_the_rights_say_so_once(monkeypatch) -> None:
    from hirocli.commands import app as app_module
    from hirocli.tools import service as service_tools

    machine = Machine()
    monkeypatch.setattr(service_tools, "system_module", lambda: object())
    monkeypatch.setattr(steps, "Probes", lambda: FakeProbes(machine))
    monkeypatch.setattr(steps, "facts_for_install",
                        lambda workspace, status, service: replace(machine.facts(), workspace=_unreadable))

    result = CliRunner().invoke(app_module.app, ["service", "steps"])
    assert result.exit_code == 1, result.output
    out = result.output
    assert "1. Service registered" in out and "❌" not in out
    assert out.count("not checked from this terminal") == 5
    assert out.count("administrator terminal") == 1


def test_the_elevated_runs_steps_reach_the_terminal_that_asked(monkeypatch) -> None:
    """Windows: the elevated window closes when it ends, so each step it writes to <report>.steps is printed here."""
    import io

    from rich.console import Console

    from hiro_commons import winsw_service
    from hiro_commons.winsw_service import NeedsAdminError
    from hirocli import linux_service as ls
    from hirocli.commands import service as cmd

    def elevated(args: list[str], **_: Any) -> int:
        report = args[args.index("--report") + 1]
        with open(f"{report}.steps", "a", encoding="utf-8") as fh:
            for state in (steps.StepState("service", 1, "Service registered", "done", "hiro is registered."),
                          steps.StepState("started", 2, "Hiro started", "failed", "hiro is not running (STOPPED).",
                                          "Start it: hiro service start.")):
                fh.write(json.dumps(asdict(state)) + "\n")
        Path(report).write_text(json.dumps({"ok": True, "result": {"finished": False}}), encoding="utf-8")
        return 1

    monkeypatch.setattr(winsw_service, "run_elevated", elevated)
    monkeypatch.setattr(ls, "hiro_executable", lambda: "hiro")
    out = io.StringIO()
    console = Console(file=out, width=200)
    result = cmd._elevate(console, NeedsAdminError("Installing the HiroLeague service", "hiro service install"),
                          ["install"], cmd._StepPrinter(console))
    text = out.getvalue()
    assert result == {"finished": False}
    assert "1. Service registered" in text and "2. Hiro started" in text
    assert "What to do: Start it: hiro service start." in text
