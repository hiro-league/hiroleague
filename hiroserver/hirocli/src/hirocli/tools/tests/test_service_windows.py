"""`hiro service` on Windows (WinSW): the layout, the service's settings, the order of the install, the elevation;
without touching the service manager."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hiro_commons import winsw_service as w
from hiro_commons.env_file import parse_env_text
from hiro_commons.systemd_service import ServiceError
from hirocli import cpp_runtime
from hirocli import front_door_setup as door
from hirocli import linux_service as ls
from hirocli import release_install as rel
from hirocli import windows_service as ws
from hirocli.constants import ENV_DATA_DIR, ENV_SECRETS_FILE, ENV_SERVICE_MANAGER
from hirocli.tools import service as service_tools
from hirocli.tools import service_windows

EXE = r"C:\Users\michel\.local\bin\hiro.exe"
HOME = Path(r"D:\HiroLeague")


@pytest.fixture
def windows(monkeypatch):
    """Pretend to be Windows with `hiro` at EXE, not elevated."""
    monkeypatch.setattr(service_tools, "current_system", lambda: "win32")
    monkeypatch.setattr(service_windows, "require_windows", lambda: None)
    monkeypatch.setattr(service_windows, "is_admin", lambda: False)
    monkeypatch.setattr(ls, "hiro_executable", lambda: EXE)


@pytest.fixture
def elevated(monkeypatch, windows):
    """An administrator; every system step recorded, in order, instead of done."""
    calls: list[tuple] = []
    monkeypatch.setattr(service_windows, "is_admin", lambda: True)
    monkeypatch.setattr(service_windows, "require_permissions_disk", lambda path, label: calls.append(("disk", path)))
    monkeypatch.setattr(service_windows, "lock_program_folder", lambda path: calls.append(("lock_program", path)))
    monkeypatch.setattr(Path, "mkdir", lambda self, **kw: None)
    exe = HOME / "releases" / "20261125T120000Z" / "bin" / "hiro.exe"

    def fake_release(lay, source):
        calls.append(("release", source))
        return exe

    monkeypatch.setattr(rel, "install_release", fake_release)
    monkeypatch.setattr(rel, "copy_uv_into", lambda home: calls.append(("uv", home)))

    def fake_runtime(cache, downloads):
        calls.append(("cpp_runtime", cache, downloads))
        return "installed now (Microsoft's Visual C++ Redistributable)"

    monkeypatch.setattr(cpp_runtime, "install", fake_runtime)
    monkeypatch.setattr(door, "which_python", lambda release: HOME / "python" / "cpython-3.12" / "python.exe")

    def fake_door(home, core_python):
        calls.append(("front_door", home, core_python))
        return door.FrontDoorSetup(admin=door.socket_admin(home), program=str(home / "caddy" / "caddy.exe"),
                                   service="hiro-caddy", account=r"NT SERVICE\hiro-caddy",
                                   firewall=[door.RULE_CADDY, door.RULE_HTTPS, door.RULE_NAMES])

    monkeypatch.setattr(door, "install_windows", fake_door)
    monkeypatch.setattr(
        service_windows, "install_service",
        lambda spec, folder, *, downloads: calls.append(("register", spec, folder, downloads)),
    )
    monkeypatch.setattr(service_windows, "grant_read", lambda path, *, service_id: calls.append(("grant_read", path)))
    monkeypatch.setattr(door, "allow_core_windows",
                        lambda home, service_id: calls.append(("allow_core", home, service_id)))
    monkeypatch.setattr(
        service_windows, "lock_folder",
        lambda path, *, service_id, service_rights: calls.append(("lock_data", path, service_id, service_rights)),
    )

    def fake_secrets(path, content):
        calls.append(("secrets", path, content))
        return True

    monkeypatch.setattr(ws, "write_secrets_file", fake_secrets)
    monkeypatch.setattr(service_windows, "lock_file", lambda path, *, service_id: calls.append(("lock_secrets", path)))
    monkeypatch.setattr(
        service_windows, "start_service",
        lambda name: calls.append(("start", name)) or w.ServiceState(name=name, installed=True, state="RUNNING"),
    )
    monkeypatch.setattr(rel, "prune_releases", lambda lay, current: calls.append(("prune", current)) or [])
    return calls


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths join only on Windows")
def test_layout_defaults_to_programdata_and_takes_other_folders(monkeypatch) -> None:
    monkeypatch.setenv("ProgramData", r"C:\ProgramData")
    lay = ws.layout(None, None)
    assert lay.home == Path(r"C:\ProgramData\HiroLeague")
    assert lay.data_dir == Path(r"C:\ProgramData\HiroLeague\data")
    assert lay.logs_dir == Path(r"C:\ProgramData\HiroLeague\data\service-logs")
    assert lay.secrets_file("hiro") == Path(r"C:\ProgramData\HiroLeague\hiro.env")

    lay = ws.layout(r"D:\HiroLeague", r"E:\HiroData")
    assert (lay.home, lay.data_dir, lay.python_dir) == (Path(r"D:\HiroLeague"), Path(r"E:\HiroData"), Path(r"D:\HiroLeague\python"))


def test_layout_refuses_a_relative_folder() -> None:
    with pytest.raises(ServiceError, match="--data-dir must be a full path"):
        ws.layout(None, "HiroData")


def test_spec_runs_the_server_under_winsw_with_its_own_data_and_secrets() -> None:
    lay = rel.Layout(home=HOME, data_dir=HOME / "data", system="win32")
    exe = HOME / "releases" / "r1" / "bin" / "hiro.exe"
    spec = ws.build_spec(exe=exe, lay=lay, workspace=None)

    assert spec.id == "hiro"
    assert spec.account == r"NT SERVICE\hiro"
    assert spec.arguments == ["start", "--foreground"]
    env = spec.environment
    assert env[ENV_SERVICE_MANAGER] == "winsw"
    assert env["PYTHON_KEYRING_BACKEND"] == "keyring.backends.null.Keyring"
    assert env[ENV_SECRETS_FILE] == str(HOME / "hiro.env")
    assert env[ENV_DATA_DIR] == str(HOME / "data")
    # hirogate sits beside hiro.exe, the channels' commands in the home; nothing for WinSW to expand.
    assert env["PATH"].startswith(f"{exe.parent};{HOME / 'channels' / 'bin'};")
    # The home the install named, where the core installs apps and channels
    assert env["HIRO_HOME"] == str(HOME)
    assert "%" not in w.render_config(spec)


def test_spec_for_a_named_workspace_is_a_service_of_its_own() -> None:
    lay = rel.Layout(home=HOME, data_dir=HOME / "data", system="win32")
    spec = ws.build_spec(exe=HOME / "bin" / "hiro.exe", lay=lay, workspace="home")
    assert spec.id == "hiro-home"
    assert spec.arguments[-2:] == ["--workspace", "home"]
    assert spec.environment[ENV_SECRETS_FILE] == str(HOME / "hiro-home.env")


def test_secrets_template_lists_provider_keys_and_sets_none() -> None:
    text = ws.env_file_content("hiro")
    assert "# OPENAI_API_KEY=" in text
    assert "NT SERVICE\\hiro" in text
    assert "Restart-Service hiro" in text
    assert "systemd" not in text
    assert parse_env_text(text) == ({}, [])


def test_exe_from_config_reads_the_registered_wrapper() -> None:
    assert ws.exe_from_config('"C:\\Program Data\\HiroLeague\\service\\hiro.exe"') == Path(r"C:\Program Data\HiroLeague\service\hiro.exe")
    assert ws.exe_from_config(r"C:\HiroLeague\service\hiro.exe") == Path(r"C:\HiroLeague\service\hiro.exe")
    assert ws.exe_from_config("") is None


def test_install_without_an_administrator_says_exactly_what_to_run(windows) -> None:
    with pytest.raises(w.NeedsAdminError) as info:
        service_tools.ServiceInstallTool().execute(home=r"D:\HiroLeague", data_dir=r"E:\Data", workspace="home")
    assert info.value.command == subprocess.list2cmdline(
        [EXE, "service", "install", "--home", r"D:\HiroLeague", "--data-dir", r"E:\Data", "--workspace", "home"]
    )


def test_install_without_an_administrator_keeps_the_name(windows) -> None:
    with pytest.raises(w.NeedsAdminError) as info:
        service_tools.ServiceInstallTool().execute(core_name="testpc")
    assert info.value.command == subprocess.list2cmdline([EXE, "service", "install", "--name", "testpc"])


def test_the_cores_name_reaches_the_service_for_its_new_workspace(elevated) -> None:
    service_tools.ServiceInstallTool().execute(home=str(HOME), core_name="testpc")
    spec = next(c[1] for c in elevated if c[0] == "register")
    assert spec.environment["HIRO_CORE_NAME"] == "testpc"


def test_install_registers_then_locks_the_data_then_starts(elevated) -> None:
    result = service_tools.ServiceInstallTool().execute(home=str(HOME), source=r"C:\hiro\env4\hiroleague\hiroserver\hiroleague")

    steps = [c[0] for c in elevated]
    assert steps == [
        "disk", "disk", "lock_program", "release", "uv", "cpp_runtime", "front_door", "register", "grant_read",
        "allow_core", "lock_data", "lock_data", "secrets", "lock_secrets", "start", "prune",
    ]
    # The old releases go once the service runs the new one, never the new one itself
    assert elevated[15] == ("prune", HOME / "releases" / "20261125T120000Z")
    assert elevated[3] == ("release", r"C:\hiro\env4\hiroleague\hiroserver\hiroleague")
    # The service core's own uv, in the home: it installs a channel with it before any app is installed.
    assert elevated[4] == ("uv", HOME)
    # Microsoft's C++ runtime before the service starts: the graph database can't load without it
    assert elevated[5] == ("cpp_runtime", HOME / "cache", HOME / "cache" / "downloads")
    assert result.cpp_runtime.startswith("installed now")
    # The front door's firewall rule for names follows the release's own Python; the core is given its address.
    assert elevated[6] == ("front_door", HOME, HOME / "python" / "cpython-3.12" / "python.exe")
    assert elevated[7][1].environment["HIRO_FRONT_DOOR"] == f"unix/{(HOME / 'caddy' / 'run' / 'admin.sock').as_posix()}"
    assert elevated[7][1].environment["HIRO_FRONT_DOOR_HTTPS"] == "1"  # the rule for 443 is there: https may turn on
    # Its WinSW goes through the machine's downloads folder, where each app's service then finds it
    assert elevated[7][3] == HOME / "cache" / "downloads"
    # The account exists only once registered, so it is given the program and the data after, and it starts last.
    assert elevated[8] == ("grant_read", HOME)
    # The front door's admin socket: the core's account may open it once that account exists, before it starts
    assert elevated[9] == ("allow_core", HOME, "hiro")
    assert elevated[10] == ("lock_data", HOME / "data", "hiro", "M")
    # Its channels' programs go in the home, which it may change: never its account's own profile (Nov 27, 2026)
    assert elevated[11] == ("lock_data", HOME / "channels", "hiro", "M")
    assert elevated[13] == ("lock_secrets", HOME / "hiro.env")
    assert result.front_door == "hiro-caddy" and result.firewall == [door.RULE_CADDY, door.RULE_HTTPS, door.RULE_NAMES]
    assert result.manager == "winsw"
    assert result.user == r"NT SERVICE\hiro"
    assert result.data_dir == str(HOME / "data")
    assert result.secrets_file == str(HOME / "hiro.env")
    assert result.definition_path == str(HOME / "service" / "hiro.xml")


def test_install_on_a_disk_with_no_permissions_changes_nothing(elevated, monkeypatch) -> None:
    def refuse(path, label):
        raise ServiceError(f"{label} {path} is on a exFAT disk, which has no permissions")

    monkeypatch.setattr(service_windows, "require_permissions_disk", refuse)
    with pytest.raises(ServiceError, match="exFAT"):
        service_tools.ServiceInstallTool().execute(home=str(HOME))
    assert elevated == []


def test_a_failed_release_install_leaves_no_folder(tmp_path, monkeypatch) -> None:
    lay = rel.Layout(home=tmp_path, data_dir=tmp_path / "data", system="win32")
    monkeypatch.setattr(rel.shutil, "which", lambda name: r"C:\uv\uv.exe")

    def fake_run(cmd, **kw):
        Path(kw["env"]["UV_TOOL_BIN_DIR"]).mkdir(parents=True)  # uv got as far as making its folder
        return subprocess.CompletedProcess(cmd, 2)

    monkeypatch.setattr(rel.subprocess, "run", fake_run)
    with pytest.raises(ServiceError, match="uv exit code 2"):
        rel.install_release(lay, "hiroleague==0.2.0")
    assert list((tmp_path / "releases").iterdir()) == []


def test_release_install_without_uv_says_so(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(rel.shutil, "which", lambda name: None)
    with pytest.raises(ServiceError, match="uv is needed"):
        rel.install_release(rel.Layout(home=tmp_path, data_dir=tmp_path / "data", system="win32"), "hiroleague==0.2.0")


def test_status_reads_the_service_and_its_configuration(windows, tmp_path, monkeypatch) -> None:
    service_dir = tmp_path / "service"
    service_dir.mkdir()
    secrets = tmp_path / "hiro.env"
    secrets.write_text("", encoding="utf-8")
    # The program is a Windows path on every system (WinSW refuses anything else); the files the status reads are real.
    exe = Path(r"C:\HiroLeague\releases\r1\bin\hiro.exe")
    spec = ws.build_spec(exe=exe, lay=rel.Layout(home=tmp_path, data_dir=tmp_path / "data", system="win32"), workspace=None)
    (service_dir / "hiro.xml").write_text(w.render_config(spec), encoding="utf-8")
    monkeypatch.setattr(
        service_windows, "service_state",
        lambda name: w.ServiceState(
            name=name, installed=True, state="RUNNING", pid=4812, start_type="AUTO_START (DELAYED)",
            account=r"NT SERVICE\hiro", binary_path=f'"{service_dir / "hiro.exe"}"', exit_code=0,
        ),
    )
    result = service_tools.ServiceStatusTool().execute()

    assert (result.running, result.at_boot, result.main_pid) == (True, True, 4812)
    assert result.secrets_file == str(secrets)
    assert result.logs == str(tmp_path / "data" / "service-logs")
    assert result.definition_path == str(service_dir / "hiro.xml")


def test_status_when_not_installed_names_the_install_command(windows, monkeypatch) -> None:
    from hirocli.commands.app import app

    monkeypatch.setattr(service_windows, "service_state", lambda name: w.ServiceState(name=name, installed=False))
    result = CliRunner().invoke(app, ["service", "status"])
    assert result.exit_code == 1
    assert "hiro is not installed" in result.output
    assert "service install" in result.output


def test_cli_install_asks_for_an_administrator_once_and_shows_its_outcome(windows, monkeypatch) -> None:
    from hirocli.commands.app import app

    seen: dict = {}

    def fake_elevated(args, cwd=None):
        seen["args"] = args
        report = args[args.index("--report") + 1]
        installed = {
            "service": "hiro", "manager": "winsw", "user": r"NT SERVICE\hiro", "definition_path": r"D:\x\hiro.xml",
            "secrets_file": r"D:\x\hiro.env", "secrets_file_created": True, "exec_start": "hiro.exe start --foreground",
            "started": True, "edit_secrets": "notepad", "restart_command": "Restart-Service hiro",
            "logs": r"D:\x\data\service-logs", "data_dir": r"D:\x\data",
        }
        # The walk's outcome (install_steps.py): every step done, the service step's result inside
        Path(report).write_text(json.dumps({"ok": True, "result": {
            "steps": [], "finished": True, "installed": installed, "stopped_at": None, "admin_port": None,
            "site_domain": None,
        }}), encoding="utf-8")
        return 0

    monkeypatch.setattr(w, "run_elevated", fake_elevated)
    result = CliRunner().invoke(app, ["service", "install", "--home", r"D:\x"])

    assert result.exit_code == 0, result.output
    assert seen["args"][:5] == [EXE, "service", "install", "--home", r"D:\x"]
    assert "needs an administrator" in result.output
    assert "installed and started" in result.output
    assert r"D:\x\data" in result.output


def test_cli_install_when_the_prompt_is_declined(windows, monkeypatch) -> None:
    from hirocli.commands.app import app

    def declined(args, cwd=None):
        raise w.ElevationRefused("The administrator prompt was declined, so nothing was changed.")

    monkeypatch.setattr(w, "run_elevated", declined)
    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 1
    assert "declined" in result.output
    assert "service install" in result.output


def test_cli_elevated_failure_is_shown_here(windows, monkeypatch) -> None:
    from hirocli.commands.app import app

    def failed(args, cwd=None):
        report = args[args.index("--report") + 1]
        Path(report).write_text(json.dumps({"ok": False, "error": "The data folder E:\\ is on a exFAT disk"}), encoding="utf-8")
        return 1

    monkeypatch.setattr(w, "run_elevated", failed)
    result = CliRunner().invoke(app, ["service", "install", "--data-dir", "E:\\"])
    assert result.exit_code == 1
    assert "exFAT" in result.output


def test_an_unexpected_error_in_the_elevated_run_still_reaches_the_asking_terminal(windows, monkeypatch, tmp_path) -> None:
    from hirocli.commands.app import app

    from hirocli.tools.service_models import ServiceStatusResult

    monkeypatch.setattr(service_windows, "is_admin", lambda: True)
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))  # where the stop's marker goes
    monkeypatch.setattr(service_windows, "status", lambda **kw: ServiceStatusResult(
        service="hiro", manager="winsw", installed=False, running=False, state="", detail="", at_boot=None,
        boot_detail="", main_pid=None, active_since_iso=None, user="", restarts=None, definition_path=None,
        secrets_file=None, install_command="hiro service install", logs=""))

    def broken(**kw):
        raise OSError("disk full")

    monkeypatch.setattr(service_windows, "install", broken)
    report = tmp_path / "report.json"
    result = CliRunner().invoke(app, ["service", "install", "--report", str(report)])

    assert result.exit_code == 1
    payload = json.loads(report.read_text(encoding="utf-8"))
    # The walk keeps the bug to its step: the asking terminal shows that step failed, in words, no exception text
    assert payload["ok"] is True and payload["result"]["finished"] is False
    first = payload["result"]["steps"][0]
    assert first["state"] == "failed" and first["detail"] == "Something went wrong."
    assert "disk full" not in json.dumps(payload)  # never an exception's own text to a person


def test_a_failed_wrapper_download_is_a_service_error(monkeypatch, tmp_path) -> None:
    from hiro_commons.fetch import FetchError

    def refuse(url, dest, sha256, *, shared=None):
        raise FetchError("Could not download hiro.exe from https://github.com/...: name not resolved.")

    monkeypatch.setattr(w, "fetch_checked", refuse)
    with pytest.raises(ServiceError, match="Could not download hiro.exe"):
        w.fetch_wrapper(tmp_path / "hiro.exe")


def test_a_checkout_install_rebuilds_its_packages_and_pins_its_lock(tmp_path, monkeypatch) -> None:
    root = tmp_path / "hiroserver"
    (root / "hiroleague").mkdir(parents=True)
    (root / "hirocli").mkdir()
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / "uv.lock").write_text("", encoding="utf-8")
    (root / rel.ADMIN_ASSETS).mkdir(parents=True)
    (root / rel.ADMIN_ASSETS / "index.html").write_text("<html></html>", encoding="utf-8")
    (root / "hiroleague" / "pyproject.toml").write_text('[project]\nname = "hiroleague"\n', encoding="utf-8")
    (root / "hirocli" / "pyproject.toml").write_text('[project]\nname = "hirocli"\n', encoding="utf-8")
    (root / ".venv" / "lib" / "pyproject.toml").write_text('[project]\nname = "somebody-else"\n', encoding="utf-8")
    exported: list = []
    monkeypatch.setattr(
        rel.subprocess, "run",
        lambda cmd, **kw: exported.append((cmd, kw["cwd"])) or subprocess.CompletedProcess(cmd, 0),
    )
    release = tmp_path / "releases" / "r1"

    args = rel._checkout_args("uv", root / "hiroleague", release)

    assert args == [
        "--refresh-package", "hirocli", "--refresh-package", "hiroleague",
        "--constraints", str(release / "constraints.txt"),
    ]
    ((cmd, cwd),) = exported
    assert cmd[:3] == ["uv", "export", "--frozen"] and "--package" in cmd and "hiroleague" in cmd
    assert cwd == root


def _fake_uv(home_line: str):
    """A uv that installs a release whose tool environment runs on the Python ``home_line`` names."""

    def run(cmd, **kw):
        if "tool" in cmd:
            assert "--managed-python" in cmd  # never a Python from someone's profile
            bin_dir, tools = Path(kw["env"]["UV_TOOL_BIN_DIR"]), Path(kw["env"]["UV_TOOL_DIR"])
            bin_dir.mkdir(parents=True)
            (bin_dir / "hiro.exe").write_bytes(b"")
            (tools / "hiroleague").mkdir(parents=True)
            (tools / "hiroleague" / "pyvenv.cfg").write_text(f"home = {home_line}\nversion_info = 3.12.10\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)

    return run


def test_a_release_on_a_python_in_someones_profile_is_refused(tmp_path, monkeypatch) -> None:
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    monkeypatch.setattr(rel.shutil, "which", lambda name: r"C:\uv\uv.exe")
    monkeypatch.setattr(rel.subprocess, "run", _fake_uv(r"C:\Users\michel\AppData\Local\Programs\Python\Python312"))

    with pytest.raises(ServiceError, match="could not start it"):
        rel.install_release(lay, "hiroleague==0.2.0")
    assert list(lay.releases_dir.iterdir()) == []


def test_a_release_copies_its_libraries_never_links_them_to_the_persons_uv_cache(tmp_path, monkeypatch) -> None:
    # A hard link shares its permissions with the person's cache: the service's account couldn't load
    # _pydantic_core from it, and every start failed (a clean laptop, Nov 26, 2026).
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    monkeypatch.setattr(rel.shutil, "which", lambda name: r"C:\uv\uv.exe")
    fake = _fake_uv(str(lay.python_dir / "cpython-3.12.10-windows-x86_64-none"))
    envs: list[dict] = []

    def run(cmd, **kw):
        if "tool" in cmd:
            envs.append(kw["env"])
        return fake(cmd, **kw)

    monkeypatch.setattr(rel.subprocess, "run", run)
    rel.install_release(lay, "hiroleague==0.2.0")
    assert [env.get("UV_LINK_MODE") for env in envs] == ["copy"]


def _releases(lay: rel.Layout, *names: str) -> None:
    for name in names:
        (lay.releases_dir / name / "bin").mkdir(parents=True)
        (lay.releases_dir / name / "bin" / "hiro.exe").write_bytes(b"")


def test_an_install_keeps_the_newest_three_releases_and_any_a_service_runs(tmp_path) -> None:
    # The fix: every install made a new release folder (a whole Python environment) and none was ever removed
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    _releases(lay, "20261101T000000Z", "20261102T000000Z", "20261103T000000Z", "20261104T000000Z",
              "20261105T000000Z", "20261106T000000Z")
    # Another workspace's service still runs the oldest one
    lay.service_dir.mkdir(parents=True)
    other = lay.releases_dir / "20261101T000000Z" / "bin" / "hiro.exe"
    (lay.service_dir / "hiro-test.xml").write_text(f"<service><executable>{other}</executable></service>",
                                                   encoding="utf-8")

    gone = rel.prune_releases(lay, current=lay.releases_dir / "20261106T000000Z")
    assert gone == ["20261103T000000Z", "20261102T000000Z"]
    assert sorted(p.name for p in lay.releases_dir.iterdir()) == [
        "20261101T000000Z", "20261104T000000Z", "20261105T000000Z", "20261106T000000Z"]
    assert rel.prune_releases(lay, current=lay.releases_dir / "20261106T000000Z") == []  # nothing more to remove


def test_a_release_with_a_file_in_use_is_kept_with_a_line(tmp_path, monkeypatch, caplog) -> None:
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    _releases(lay, "20261101T000000Z", "20261102T000000Z", "20261103T000000Z", "20261104T000000Z",
              "20261105T000000Z")
    real_rename = Path.rename

    def rename(self, target):
        if self.name == "20261101T000000Z":  # a `hiro` still running from it: Windows refuses the rename
            raise PermissionError(13, "The process cannot access the file", str(self))
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    caplog.set_level("WARNING", logger="CLI.SERVICE")
    assert rel.prune_releases(lay, current=lay.releases_dir / "20261105T000000Z") == ["20261102T000000Z"]
    assert (lay.releases_dir / "20261101T000000Z" / "bin" / "hiro.exe").is_file()
    assert not list(lay.releases_dir.glob(f"{rel.REMOVING}*"))
    [kept] = [r for r in caplog.records if "kept" in r.getMessage()]
    assert kept.levelname == "WARNING" and "20261101T000000Z" in kept.getMessage()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own refusal of a folder with an open file")
def test_a_release_in_use_on_windows_stays_whole(tmp_path) -> None:
    # A fix: rmtree deleted every file it could and left the release a running `hiro` uses half gone
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    _releases(lay, "20261101T000000Z", "20261102T000000Z", "20261103T000000Z", "20261104T000000Z")
    old = lay.releases_dir / "20261101T000000Z"
    (old / "Lib").mkdir()
    (old / "Lib" / "site.py").write_text("x", encoding="utf-8")
    with (old / "bin" / "hiro.exe").open("rb"):  # in use, as a running hiro.exe is
        assert rel.prune_releases(lay, current=lay.releases_dir / "20261104T000000Z") == []
    assert (old / "Lib" / "site.py").is_file() and (old / "bin" / "hiro.exe").is_file()
    assert rel.prune_releases(lay, current=lay.releases_dir / "20261104T000000Z") == ["20261101T000000Z"]


def test_a_release_renamed_but_not_removed_goes_at_the_next_install(tmp_path) -> None:
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    _releases(lay, "20261104T000000Z", f"{rel.REMOVING}20261101T000000Z")
    assert rel.prune_releases(lay, current=lay.releases_dir / "20261104T000000Z") == []
    assert [p.name for p in lay.releases_dir.iterdir()] == ["20261104T000000Z"]


def test_the_home_gets_its_own_uv_once(tmp_path, monkeypatch) -> None:
    person_uv = tmp_path / "person" / "uv.exe"
    person_uv.parent.mkdir()
    person_uv.write_bytes(b"uv")
    monkeypatch.setattr(rel.shutil, "which", lambda name: str(person_uv))

    rel.copy_uv_into(tmp_path / "HiroLeague", "win32")
    assert (tmp_path / "HiroLeague" / "bin" / "uv.exe").read_bytes() == b"uv"
    person_uv.write_bytes(b"newer")
    rel.copy_uv_into(tmp_path / "HiroLeague", "win32")  # kept: every app's admin step calls it again
    assert (tmp_path / "HiroLeague" / "bin" / "uv.exe").read_bytes() == b"uv"


def test_the_home_without_uv_anywhere_says_to_install_it(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(rel.shutil, "which", lambda name: None)
    with pytest.raises(ServiceError, match="install uv"):
        rel.copy_uv_into(tmp_path / "HiroLeague", "win32")


def test_a_release_on_the_homes_own_python_is_kept(tmp_path, monkeypatch) -> None:
    lay = rel.Layout(home=tmp_path / "HiroLeague", data_dir=tmp_path / "HiroLeague" / "data", system="win32")
    monkeypatch.setattr(rel.shutil, "which", lambda name: r"C:\uv\uv.exe")
    monkeypatch.setattr(rel.subprocess, "run", _fake_uv(str(lay.python_dir / "cpython-3.12.10-windows-x86_64-none")))

    exe = rel.install_release(lay, "hiroleague==0.2.0")
    assert exe.name == "hiro.exe" and exe.is_file()


def test_a_checkout_without_its_admin_pages_is_refused_with_the_build_command(tmp_path) -> None:
    root = tmp_path / "hiroleague" / "hiroserver"
    (root / "hiroleague").mkdir(parents=True)
    (root / "uv.lock").write_text("", encoding="utf-8")

    with pytest.raises(ServiceError, match="admin pages aren't built") as info:
        rel._checkout_args("uv", root / "hiroleague", tmp_path / "releases" / "r1")
    assert "run package:python" in str(info.value)
    assert str(tmp_path / "hiroleague" / "admin_frontend") in str(info.value)


def test_from_a_checkout_the_install_defaults_to_that_checkout(monkeypatch, tmp_path) -> None:
    from hiro_commons import process

    (tmp_path / "hiroleague").mkdir()
    (tmp_path / "hiroleague" / "pyproject.toml").write_text('[project]\nname = "hiroleague"\n', encoding="utf-8")
    monkeypatch.setattr(process, "find_workspace_root", lambda start=None: tmp_path)
    assert rel.installed_package_spec() == str(tmp_path / "hiroleague")


def test_an_installed_hiro_defaults_to_its_own_version(monkeypatch) -> None:
    from hiro_commons import process

    monkeypatch.setattr(process, "find_workspace_root", lambda start=None: None)
    assert rel.installed_package_spec().startswith("hiroleague==")


@pytest.mark.parametrize("given", [".", "hiroserver", "hiroserver/hiroleague"])
def test_a_checkout_is_installed_from_its_top_folder_or_its_package(tmp_path, given) -> None:
    """Fixed: --from with a checkout's top folder, as its help says, failed in uv ("does not appear to be a Python
    project"): uv takes only the package's own folder."""
    package = tmp_path / "hiroserver" / "hiroleague"
    package.mkdir(parents=True)
    (package / "pyproject.toml").write_text('[project]\nname = "hiroleague"\n', encoding="utf-8")

    assert rel.checkout_package(tmp_path / given) == package.resolve()


def test_a_folder_with_no_hiroleague_package_is_refused(tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "somebody-else"\n', encoding="utf-8")
    with pytest.raises(ServiceError, match="isn't a Hiro League checkout"):
        rel.checkout_package(tmp_path)


def _checkout_with_pages(tmp_path: Path) -> Path:
    root = tmp_path / "hiroleague" / "hiroserver"
    (root / "hiroleague").mkdir(parents=True)
    (root / "uv.lock").write_text("", encoding="utf-8")
    (root / rel.ADMIN_ASSETS).mkdir(parents=True)
    (root / rel.ADMIN_ASSETS / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "hiroleague" / "admin_frontend" / "src").mkdir(parents=True)
    return root


def test_admin_pages_older_than_their_sources_are_refused(tmp_path) -> None:
    """Fixed: pages built weeks before went into the service without a word, and it showed an old admin."""
    import os

    root = _checkout_with_pages(tmp_path)
    page = tmp_path / "hiroleague" / "admin_frontend" / "src" / "page.svelte"
    page.write_text("<p></p>", encoding="utf-8")
    built = (root / rel.ADMIN_ASSETS / "index.html").stat().st_mtime
    os.utime(page, (built + 60, built + 60))

    with pytest.raises(ServiceError, match="older than their sources") as info:
        rel._checkout_args("uv", root / "hiroleague", tmp_path / "releases" / "r1")
    assert "page.svelte" in str(info.value) and "run package:python" in str(info.value)


def test_admin_pages_built_after_their_sources_pass(tmp_path) -> None:
    import os

    root = _checkout_with_pages(tmp_path)
    page = tmp_path / "hiroleague" / "admin_frontend" / "src" / "page.svelte"
    page.write_text("<p></p>", encoding="utf-8")
    built = (root / rel.ADMIN_ASSETS / "index.html").stat().st_mtime
    os.utime(page, (built - 60, built - 60))

    assert rel._checkout_args("uv", root / "hiroleague", tmp_path / "releases" / "r1") == []
