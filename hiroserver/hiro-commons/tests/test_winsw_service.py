from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from hiro_commons import winsw_service as w
from hiro_commons.systemd_service import ServiceError


def _spec(**overrides) -> w.WinswSpec:
    values = dict(
        id="hiro",
        name="HiroLeague (hiro)",
        description="HiroLeague server",
        executable=Path(r"C:\ProgramData\HiroLeague\releases\20261125T120000Z\bin\hiro.exe"),
        arguments=["start", "--foreground"],
        working_directory=Path(r"C:\ProgramData\HiroLeague\data"),
        log_dir=Path(r"C:\ProgramData\HiroLeague\data\service-logs"),
        environment={"HIRO_SERVICE_MANAGER": "winsw", "HIRO_DATA_DIR": r"C:\ProgramData\HiroLeague\data"},
    )
    values.update(overrides)
    return w.WinswSpec(**values)


def _xml(spec: w.WinswSpec) -> ET.Element:
    return ET.fromstring(w.render_config(spec))  # noqa: S314 — text this test just rendered


def test_the_pinned_release_is_2_14_2_with_its_reviewed_checksum() -> None:
    # Changing any of these is a new review of WinSW (the module's comment says why 2.14.2, and what 2.12.0 broke).
    assert w.WINSW_VERSION == "2.14.2"
    assert w.WINSW_URL == "https://github.com/winsw/winsw/releases/download/v2.14.2/WinSW-x64.exe"
    assert w.WINSW_SHA256 == "77bc980a0ad882ada588d7682ad4281fcdf4a540e6dd599e35d3a28d1f622448"


def test_config_runs_the_program_as_its_virtual_account_and_restarts_on_failure() -> None:
    root = _xml(_spec())

    assert root.findtext("id") == "hiro"
    assert root.findtext("executable").endswith(r"\bin\hiro.exe")
    assert root.findtext("arguments") == "start --foreground"
    assert root.findtext("serviceaccount/domain") == "NT SERVICE"
    assert root.findtext("serviceaccount/user") == "hiro"
    assert root.find("serviceaccount/password") is None
    assert root.findtext("startmode") == "Automatic"
    assert root.findtext("delayedAutoStart") == "true"
    failure = root.findall("onfailure")
    assert [(f.get("action"), f.get("delay")) for f in failure] == [("restart", "5 sec")]
    assert root.findtext("stoptimeout") == "60 sec"
    assert root.findtext("logpath") == r"C:\ProgramData\HiroLeague\data\service-logs"
    assert {e.get("name"): e.get("value") for e in root.findall("env")}["HIRO_SERVICE_MANAGER"] == "winsw"


def test_arguments_with_spaces_and_xml_characters_survive() -> None:
    root = _xml(_spec(arguments=["start", "--workspace", "Home & <Kids>"], description='say "hi" & go'))
    assert root.findtext("arguments") == 'start --workspace "Home & <Kids>"'
    assert root.findtext("description") == 'say "hi" & go'


def test_a_percent_sign_is_refused_since_winsw_would_expand_it() -> None:
    with pytest.raises(ServiceError, match="%"):
        w.render_config(_spec(environment={"PATH": r"%SystemRoot%\System32"}))
    with pytest.raises(ServiceError, match="%"):
        w.render_config(_spec(arguments=["start", "--workspace", "50%off"]))


def test_a_relative_program_and_a_bad_name_are_refused() -> None:
    with pytest.raises(ServiceError, match="absolute"):
        w.render_config(_spec(executable=Path("hiro.exe")))
    with pytest.raises(ServiceError, match="not a valid service name"):
        w.render_config(_spec(id="hiro home"))
    with pytest.raises(ServiceError, match="environment variable"):
        w.render_config(_spec(environment={"BAD-NAME": "x"}))


def test_wrapper_and_config_sit_side_by_side_under_the_service_name() -> None:
    folder = Path(r"C:\ProgramData\HiroLeague\service")
    assert w.wrapper_path(folder, "hiro-home") == folder / "hiro-home.exe"
    assert w.config_path(folder, "hiro-home") == folder / "hiro-home.xml"


QUERYEX_RUNNING = """
SERVICE_NAME: hiro
        TYPE               : 10  WIN32_OWN_PROCESS
        STATE              : 4  RUNNING
                                (STOPPABLE, NOT_PAUSABLE, ACCEPTS_SHUTDOWN)
        WIN32_EXIT_CODE    : 0  (0x0)
        SERVICE_EXIT_CODE  : 0  (0x0)
        CHECKPOINT         : 0x0
        WAIT_HINT          : 0x0
        PID                : 4812
        FLAGS              :
"""

QC = r"""[SC] QueryServiceConfig SUCCESS

SERVICE_NAME: hiro
        TYPE               : 10  WIN32_OWN_PROCESS
        START_TYPE         : 2   AUTO_START  (DELAYED)
        ERROR_CONTROL      : 1   NORMAL
        BINARY_PATH_NAME   : "C:\ProgramData\HiroLeague\service\hiro.exe"
        LOAD_ORDER_GROUP   :
        TAG                : 0
        DISPLAY_NAME       : HiroLeague (hiro)
        DEPENDENCIES       :
        SERVICE_START_NAME : NT SERVICE\hiro
"""


def test_parse_sc_output_reads_a_running_service() -> None:
    state = w.parse_sc_output("hiro", QUERYEX_RUNNING, QC)
    assert state.installed is True
    assert state.state == "RUNNING"
    assert state.pid == 4812
    assert state.start_type == "AUTO_START (DELAYED)"
    assert state.account == r"NT SERVICE\hiro"
    assert state.binary_path == r"C:\ProgramData\HiroLeague\service\hiro.exe"
    assert state.exit_code == 0


def test_parse_sc_output_reads_a_stopped_service_with_no_pid() -> None:
    queryex = QUERYEX_RUNNING.replace("4  RUNNING", "1  STOPPED").replace("4812", "0").replace(
        "WIN32_EXIT_CODE    : 0  (0x0)", "WIN32_EXIT_CODE    : 1067  (0x42b)"
    )
    state = w.parse_sc_output("hiro", queryex, "")
    assert state.state == "STOPPED"
    assert state.pid is None
    assert state.exit_code == 1067
    assert state.start_type == ""


def test_needs_admin_error_names_the_command() -> None:
    exc = w.NeedsAdminError("Installing the HiroLeague service", r"C:\x\hiro.exe service install")
    assert exc.command == r"C:\x\hiro.exe service install"
    assert "needs an administrator" in str(exc)
    assert isinstance(exc, ServiceError)


def test_a_start_the_service_manager_beat_us_to_waits_for_it_to_run(monkeypatch) -> None:
    # Between the state read and `sc start`, the service manager restarted it after a failure: sc answers 1056, and an
    # upgrade's going back failed on it (the fresh-install test, Nov 28, 2026)
    import subprocess

    states = iter(["STOPPED", "START_PENDING", "RUNNING"])
    monkeypatch.setattr(w, "require_windows", lambda: None)
    monkeypatch.setattr(w, "service_state", lambda name: w.ServiceState(name=name, installed=True, state=next(states)))
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    monkeypatch.setattr(w, "_run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1056, stdout="[SC] StartService FAILED 1056:\n\nAn instance of the service is already running.\n", stderr=""))
    assert w.start_service("hiro-example-hello").state == "RUNNING"


def test_a_start_that_really_fails_says_so(monkeypatch) -> None:
    import subprocess

    monkeypatch.setattr(w, "require_windows", lambda: None)
    monkeypatch.setattr(w, "service_state", lambda name: w.ServiceState(name=name, installed=True, state="STOPPED"))
    monkeypatch.setattr(w, "_run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1053, stdout="[SC] StartService FAILED 1053:\n\nThe service did not respond in a timely fashion.\n",
        stderr=""))
    with pytest.raises(ServiceError, match="Starting the service hiro-example-hello failed"):
        w.start_service("hiro-example-hello")


class _Manager:
    """The service manager as a stop sees it: the states it reads in turn (the last repeats), the sc commands it ran,
    and a clock that moves only with the stop's sleeps."""

    def __init__(self, monkeypatch, states: list[tuple[str, int]]) -> None:
        import subprocess

        self.states = list(states)
        self.commands: list[list[str]] = []
        self.now = 0.0
        monkeypatch.setattr(w, "require_windows", lambda: None)
        monkeypatch.setattr(w, "service_state", self.read)
        monkeypatch.setattr(w.time, "sleep", self.sleep)
        monkeypatch.setattr(w.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(w, "_run", lambda cmd, **kw: (self.commands.append(cmd),
                                                          subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""))[1])

    def read(self, name: str) -> w.ServiceState:
        state, code = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return w.ServiceState(name=name, installed=True, state=state, exit_code=code)

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_a_stopped_service_is_left_as_it_is(monkeypatch) -> None:
    manager = _Manager(monkeypatch, [("STOPPED", 0)])
    assert w.stop_service("hiro-example-hello").state == "STOPPED"
    assert manager.commands == []
    assert manager.now == 0.0


def test_a_crash_s_restart_is_stopped_as_it_comes(monkeypatch) -> None:
    # The fresh-install test on Windows 11 (Dec 10, 2026): Hello 0.1.3 crashes at start; the going back read it
    # STOPPED between a crash and the restart, skipped the stop, and the service manager started 0.1.3 again
    manager = _Manager(monkeypatch, [("STOPPED", 1067), ("STOPPED", 1067), ("START_PENDING", 0), ("RUNNING", 0),
                                     ("STOPPED", 0)])
    assert w.stop_service("hiro-example-hello").exit_code == 0
    assert manager.commands == [["sc.exe", "stop", "hiro-example-hello"]]


def test_a_crashed_service_that_stays_stopped_is_held_through_its_restart_delay(monkeypatch) -> None:
    manager = _Manager(monkeypatch, [("STOPPED", 1067)])
    assert w.stop_service("hiro-example-hello").state == "STOPPED"
    assert manager.commands == []
    assert manager.now >= w.RESTART_DELAY_S


def test_a_service_that_keeps_coming_back_says_so(monkeypatch) -> None:
    manager = _Manager(monkeypatch, [("STOPPED", 1067), ("START_PENDING", 0)])
    with pytest.raises(ServiceError, match="kept starting again"):
        w.stop_service("hiro-example-hello")
    assert manager.commands == []


@pytest.fixture
def registered(monkeypatch, tmp_path):
    """A service on an older WinSW, running: its file is the old release's until the service is removed."""
    wrapper = tmp_path / "hiro.exe"
    wrapper.write_bytes(b"old")
    seen: list[str] = []

    def fetch(url, dest, sha256, *, shared=None) -> bool:
        seen.append(f"fetched, the service's file still {wrapper.read_bytes().decode()}")
        dest.write_bytes(b"new")
        return True

    monkeypatch.setattr(w, "require_windows", lambda: None)
    monkeypatch.setattr(w, "is_admin", lambda: True)
    monkeypatch.setattr(w, "fetch_checked", fetch)
    monkeypatch.setattr(w, "service_state", lambda name: w.ServiceState(name=name, installed=True, state="RUNNING"))
    monkeypatch.setattr(w, "remove_service", lambda name: seen.append(f"removed, its file {wrapper.read_bytes().decode()}"))
    monkeypatch.setattr(w, "_wrapper", lambda exe, command, what: seen.append(f"{command} with {exe.read_bytes().decode()}"))
    monkeypatch.setattr(w.time, "sleep", lambda s: None)
    return wrapper, seen


def test_a_new_winsw_replaces_the_old_one_only_once_the_service_is_removed(registered, tmp_path) -> None:
    _, seen = registered

    w.install_service(_spec(), tmp_path)

    assert seen == ["fetched, the service's file still old", "removed, its file old", "install with new"]
    assert not (tmp_path / "hiro.new.exe").exists()


def test_a_failed_winsw_download_leaves_the_running_service_alone(registered, tmp_path, monkeypatch) -> None:
    wrapper, seen = registered

    def refuse(url, dest, sha256, *, shared=None):
        raise w.FetchError("Could not download it.")

    monkeypatch.setattr(w, "fetch_checked", refuse)

    with pytest.raises(w.ServiceError, match="Could not download"):
        w.install_service(_spec(), tmp_path)

    assert seen == [] and wrapper.read_bytes() == b"old"


def test_a_winsw_still_closing_is_waited_for_then_said(registered, tmp_path, monkeypatch) -> None:
    wrapper, seen = registered
    replace, refused = w.os.replace, []

    def held(src, dst):
        if dst == wrapper and len(refused) < 2:
            refused.append(1)
            raise PermissionError(13, "in use")
        replace(src, dst)

    monkeypatch.setattr(w.os, "replace", held)
    w.install_service(_spec(), tmp_path)
    assert len(refused) == 2 and seen[-1] == "install with new"

    wrapper.write_bytes(b"old")
    refused.clear()
    monkeypatch.setattr(w, "_FILE_RELEASE_S", 0.0)
    with pytest.raises(w.ServiceError, match="another program is using it"):
        w.install_service(_spec(), tmp_path)
