"""`hiro service` on Linux (systemd): unit/env generation and argument handling, without systemd."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from hiro_commons import systemd_service as sd
from hirocli import core_move
from hirocli import front_door_setup as door
from hirocli import linux_service as ls
from hirocli.constants import ENV_DATA_DIR, ENV_SERVICE_MANAGER, SERVICE_RESTART_EXIT_CODE
from hirocli.domain.site_names import SiteNameError
from hirocli.tools import service as service_tools
from hirocli.tools import service_linux

EXE = "/opt/hiroleague/current/bin/hiro"
PERSON_EXE = "/home/michel/.local/bin/hiro"
HIRO = sd.ServiceUser(name="hiro", uid=990, gid=990, group="hiro", home=Path("/opt/hiroleague/data"))


@pytest.fixture
def linux_as_user(monkeypatch):
    """Pretend to be a non-root user on Linux whose `hiro` is their own."""
    monkeypatch.setattr(service_tools, "current_system", lambda: "linux")
    monkeypatch.setattr(service_linux, "require_linux", lambda: None)
    monkeypatch.setattr(service_linux, "is_root", lambda: False)
    monkeypatch.setattr(ls, "hiro_executable", lambda: PERSON_EXE)


@pytest.fixture
def linux_as_root(monkeypatch, linux_as_user, tmp_path):
    """Pretend to be root on Linux; record what would be installed instead of touching the system, in order."""
    monkeypatch.delenv("HIRO_HOME", raising=False)
    monkeypatch.setattr(service_linux, "is_root", lambda: True)
    calls: dict = {"order": []}
    order = calls["order"]
    monkeypatch.setattr(service_linux, "service_state", lambda name: sd.ServiceState(name=name, installed=False))
    monkeypatch.setattr(service_linux, "unit_path", lambda name: tmp_path / f"{name}.service")
    monkeypatch.setattr(service_linux, "installed_environment", lambda name: {})
    release = tmp_path / "releases" / "r1"

    def fake_release(lay, source, release_id=None):
        order.append("release")
        calls["layout"] = lay
        return release / "bin" / "hiro"

    monkeypatch.setattr(service_linux.rel, "install_release", fake_release)
    monkeypatch.setattr(service_linux.rel, "installed_package_spec", lambda: "hiroleague==0.3.23")
    monkeypatch.setattr(service_linux.rel, "copy_uv_into", lambda home, system: order.append("uv"))
    monkeypatch.setattr(service_linux.rel, "switch_current", lambda lay, r: order.append(("current", r.name)))
    monkeypatch.setattr(service_linux.rel, "prune_releases", lambda lay, current: order.append("prune") or [])
    monkeypatch.setattr(service_linux.account, "ensure_account", lambda home, system: order.append("account") or HIRO)
    monkeypatch.setattr(service_linux.account, "installing_person", lambda: "michel")
    monkeypatch.setattr(service_linux.account, "add_admin", lambda person, system: order.append(("admin", person)))
    monkeypatch.setattr(service_linux.account, "admins", lambda: ["michel"])
    monkeypatch.setattr(service_linux.account, "set_owners", lambda home, core: order.append(("owners", core.name)))
    monkeypatch.setattr(service_linux.account, "write_sudoers", lambda text: calls.update(sudoers=text))
    monkeypatch.setattr(service_linux.account, "lines_by_hand",
                        lambda: [service_linux.account.HandLines("/etc/sudoers.d/hiroleague-deploy", ["a line"], [])])
    monkeypatch.setattr(service_linux, "check_user_can_run",
                        lambda user, args: calls.setdefault("checked", (user.name, args)))
    monkeypatch.setattr(service_linux, "start_service", lambda name: order.append(("start", name)))
    monkeypatch.setattr(service_linux, "restart_service", lambda name: order.append(("restart", name)))
    monkeypatch.setattr(service_linux, "stop_service", lambda name: order.append(("stop", name)))

    def fake_install(spec, user, env_content, *, start=True):
        order.append("unit")
        calls.update(spec=spec, user=user.name, env=env_content, start=start)
        return True

    monkeypatch.setattr(service_linux, "install_service", fake_install)

    def fake_door(user):
        calls["door"] = user.name
        return door.FrontDoorSetup(admin=door.LINUX_ADMIN, program="/opt/hiroleague/caddy/2.11.9/caddy",
                                   service="hiro-caddy.service", account="hiro-caddy")

    monkeypatch.setattr(door, "install_linux", fake_door)
    return calls


def test_service_name_per_workspace() -> None:
    assert ls.service_name(None) == "hiro"
    assert ls.service_name("home") == "hiro-home"
    assert ls.service_name("My Home") == "hiro-My-Home"


def test_build_spec_runs_the_homes_current_release_and_names_the_data_folder(monkeypatch) -> None:
    """Phase 13: the unit runs <home>/current/bin/hiro (root's) and names its data folder, <home>/data."""
    monkeypatch.delenv("HIRO_HOME", raising=False)
    spec = ls.build_spec(user="hiro", group="hiro", workspace=None)

    assert spec.exec_args == [EXE, "start", "--foreground"]
    assert spec.env_file.as_posix() == "/etc/hiro/hiro.env"
    assert spec.environment["PYTHON_KEYRING_BACKEND"] == "keyring.backends.null.Keyring"
    assert spec.environment[ENV_SERVICE_MANAGER] == "systemd"
    # The folder holding `hiro` also holds hirogate; the channels the server starts are the Hiro home's.
    assert spec.environment["PATH"].startswith("/opt/hiroleague/current/bin:/opt/hiroleague/channels/bin:")
    assert spec.environment["HIRO_HOME"] == "/opt/hiroleague"
    assert spec.environment[ENV_DATA_DIR] == "/opt/hiroleague/data"
    assert spec.restart_exit_code == SERVICE_RESTART_EXIT_CODE

    unit = sd.render_unit(spec)
    assert f"ExecStart={EXE} start --foreground" in unit
    assert "User=hiro" in unit
    assert sd.unit_environment(unit)[ENV_DATA_DIR] == "/opt/hiroleague/data"


def test_build_spec_follows_the_named_home() -> None:
    spec = ls.build_spec(user="hiro", group="hiro", workspace=None, home_folder="/srv/hiro")
    assert spec.exec_args[0] == "/srv/hiro/current/bin/hiro"
    assert spec.environment[ENV_DATA_DIR] == "/srv/hiro/data"


def test_build_spec_for_named_workspace_passes_it_on() -> None:
    spec = ls.build_spec(user="hiro", group="hiro", workspace="home")
    assert spec.name == "hiro-home"
    assert spec.exec_args[-2:] == ["--workspace", "home"]
    assert spec.env_file.as_posix() == "/etc/hiro/hiro-home.env"


def test_env_file_lists_the_catalog_provider_variables() -> None:
    # Hidden catalog providers (e.g. Cloudflare while image generation is hidden) are left out,
    # like everywhere else providers are listed (scan-env included).
    text = ls.env_file_content("hiro")
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY"):
        assert f"# {name}=" in text
    assert "sudo systemctl restart hiro.service" in text
    assert "Only root and the core's account can read and change it (mode 0600)" in text


def test_sudo_command_spells_out_the_path() -> None:
    assert ls.sudo_command(EXE, "install", workspace=None) == f"sudo {EXE} service install"
    assert (ls.sudo_command("/home/m/my apps/hiro", "install", workspace="home")
            == "sudo '/home/m/my apps/hiro' service install --workspace home")


def test_install_without_root_says_exactly_what_to_run(linux_as_user) -> None:
    with pytest.raises(sd.NeedsRootError) as info:
        service_tools.ServiceInstallTool().execute()
    assert info.value.command == f"sudo {PERSON_EXE} service install"


def test_install_without_root_keeps_the_workspace(linux_as_user) -> None:
    with pytest.raises(sd.NeedsRootError) as info:
        service_tools.ServiceInstallTool().execute(workspace="home")
    assert info.value.command == f"sudo {PERSON_EXE} service install --workspace home"


def test_uninstall_without_root_says_exactly_what_to_run(linux_as_user) -> None:
    with pytest.raises(sd.NeedsRootError) as info:
        service_tools.ServiceUninstallTool().execute()
    assert info.value.command == f"sudo {PERSON_EXE} service uninstall"


def test_install_as_root_runs_the_core_under_its_own_account(linux_as_root) -> None:
    """Phase 13: the program root's in a new release, the account and its group with the person installing, the
    owners, the sudo lines, then the unit (written, then started), as the core's account, never the person's."""
    result = service_tools.ServiceInstallTool().execute()

    assert linux_as_root["order"] == [
        "release", "uv", "account", ("admin", "michel"), ("current", "r1"), ("owners", "hiro"), "unit",
        ("restart", "hiro"), "prune",
    ]
    assert linux_as_root["layout"].data_dir.as_posix() == "/opt/hiroleague/data"
    assert linux_as_root["checked"] == ("hiro", [EXE, "--help"])
    assert linux_as_root["spec"].user == "hiro"
    # The secrets file is the core's account's: a key typed in the admin is saved in it
    assert linux_as_root["user"] == "hiro"
    assert linux_as_root["start"] is False
    assert "HIRO_ADMINS ALL=(hiro) NOPASSWD: /opt/hiroleague/current/bin/hiro" in linux_as_root["sudoers"]
    assert "# OPENAI_API_KEY=" in linux_as_root["env"]
    assert result.user == "hiro"
    assert result.data_dir == "/opt/hiroleague/data"
    assert result.admins == ["michel"]
    assert [h.file for h in result.by_hand] == ["/etc/sudoers.d/hiroleague-deploy"]
    assert result.moved_from is None
    assert result.service == "hiro.service"
    assert result.manager == "systemd"
    assert result.secrets_file_created is True
    assert result.restart_command == "sudo systemctl restart hiro.service"
    assert result.logs == "journalctl -u hiro.service -f"


def test_the_default_service_sets_up_the_front_door_and_is_given_its_address(linux_as_root) -> None:
    result = service_tools.ServiceInstallTool().execute()
    # Set up for the core's account (it joins Caddy's group), before the core starts with the address.
    assert linux_as_root["door"] == "hiro"
    assert linux_as_root["spec"].environment["HIRO_FRONT_DOOR"] == "unix//run/hiro-caddy/admin.sock|0660"
    assert (result.front_door, result.front_door_account) == ("hiro-caddy.service", "hiro-caddy")


def test_a_named_workspace_leaves_the_machines_front_door_alone(linux_as_root) -> None:
    result = service_tools.ServiceInstallTool().execute(workspace="home")
    assert "door" not in linux_as_root and "HIRO_FRONT_DOOR" not in linux_as_root["spec"].environment
    assert result.front_door is None


def test_the_cores_name_reaches_the_service_for_its_new_workspace(linux_as_root) -> None:
    """`hiro service install --name testpc`: the service's first start makes its workspace with that name."""
    service_tools.ServiceInstallTool().execute(core_name="TestPC")
    assert linux_as_root["spec"].environment["HIRO_CORE_NAME"] == "testpc"


def test_without_a_name_the_service_is_given_none(linux_as_root) -> None:
    """Simone's move runs `hiro service install` again on its existing workspace: nothing names it."""
    service_tools.ServiceInstallTool().execute()
    assert "HIRO_CORE_NAME" not in linux_as_root["spec"].environment


def test_a_name_that_cant_be_the_cores_is_refused_before_anything_is_installed(linux_as_user) -> None:
    with pytest.raises(SiteNameError):
        service_tools.ServiceInstallTool().execute(core_name="test pc")


def test_install_without_root_keeps_the_name(linux_as_user) -> None:
    with pytest.raises(sd.NeedsRootError) as info:
        service_tools.ServiceInstallTool().execute(core_name="testpc")
    assert info.value.command == f"sudo {PERSON_EXE} service install --name testpc"


def _old_core(tmp_path: Path) -> core_move.OldCore:
    return core_move.OldCore(account="michel", uid=1000, gid=1000, data=tmp_path / "michel-data",
                             definition=tmp_path / "hiro.service", text=b"[Service]\nUser=michel\n")


@pytest.fixture
def a_person_core(linux_as_root, monkeypatch, tmp_path):
    """The installed core runs as a person (Simone's before its move): the move's own steps recorded."""
    order = linux_as_root["order"]
    old = _old_core(tmp_path)
    monkeypatch.setattr(service_linux.core_move, "old_core", lambda *a: old)
    moved = core_move.Moved(old=old, data=tmp_path / "data", kept=tmp_path / "michel-data-before-own-account",
                            apps=[("code", "codehiro")])

    def fake_copy(o, home):
        order.append("copy")
        return moved

    monkeypatch.setattr(service_linux.core_move, "copy_data", fake_copy)
    monkeypatch.setattr(service_linux.core_move, "give_to_core", lambda m, home, core: order.append("hand over"))
    monkeypatch.setattr(service_linux.core_move, "repair_apps", lambda home, apps: order.append("apps") or [])
    linux_as_root["healthy"] = True
    monkeypatch.setattr(service_linux.core_move, "wait_healthy",
                        lambda data: order.append("health") or linux_as_root["healthy"])

    def fake_put_back(m, home, restore):
        order.append("put back")
        return tmp_path / "data.failed-1"

    monkeypatch.setattr(service_linux.core_move, "put_back", fake_put_back)
    return linux_as_root


def test_a_core_that_ran_as_a_person_moves_then_starts_as_its_own_account(a_person_core) -> None:
    """The release is made while the old core runs; then it stops, its data is copied and checked, handed over, the
    unit written, the apps set up for the new account, and only then the core starts, its health waited for."""
    result = service_tools.ServiceInstallTool().execute()
    assert a_person_core["order"] == [
        "release", "uv", "account", ("admin", "michel"), ("stop", "hiro"), "copy", ("current", "r1"),
        ("owners", "hiro"), "hand over", "unit", "apps", ("restart", "hiro"), "health", "prune",
    ]
    assert result.moved_from.endswith("michel-data")
    assert result.kept_folder.endswith("michel-data-before-own-account")


def test_a_move_whose_core_isnt_healthy_goes_back_by_itself(a_person_core) -> None:
    a_person_core["healthy"] = False
    with pytest.raises(sd.ServiceError, match="The move went back: the core runs as michel again"):
        service_tools.ServiceInstallTool().execute()
    assert a_person_core["order"][-2:] == ["health", "put back"]
    assert "prune" not in a_person_core["order"]


def test_a_copy_that_isnt_whole_starts_the_old_core_again_and_changes_nothing(a_person_core, monkeypatch) -> None:
    def refused(old, home):
        raise sd.ServiceError("The copy of the core's data isn't whole")

    monkeypatch.setattr(service_linux.core_move, "copy_data", refused)
    with pytest.raises(sd.ServiceError, match="isn't whole"):
        service_tools.ServiceInstallTool().execute()
    order = a_person_core["order"]
    assert order[-2:] == [("stop", "hiro"), ("start", "hiro")]
    assert "unit" not in order and ("current", "r1") not in order


def test_caddys_unit_binds_port_80_by_its_capability_alone_and_resumes_what_it_had() -> None:
    from pathlib import PurePosixPath

    unit = door.render_linux_unit(PurePosixPath("/opt/hiroleague/caddy/2.11.9/caddy"))
    for line in (
        "User=hiro-caddy", "Group=hiro-caddy", "Type=notify",
        "AmbientCapabilities=CAP_NET_BIND_SERVICE", "CapabilityBoundingSet=CAP_NET_BIND_SERVICE",
        "RuntimeDirectory=hiro-caddy", "RuntimeDirectoryMode=0750",
        "Environment=XDG_CONFIG_HOME=/opt/hiroleague/caddy/config",
        "ExecStart=/opt/hiroleague/caddy/2.11.9/caddy run --resume --config /opt/hiroleague/caddy/initial.json",
        "Restart=on-failure", "WantedBy=multi-user.target",
    ):
        assert f"\n{line}\n" in unit, line


def test_service_tools_are_cli_only() -> None:
    for tool in (
        service_tools.ServiceInstallTool, service_tools.ServiceUninstallTool, service_tools.ServiceStatusTool,
        service_tools.ServiceStartTool, service_tools.ServiceStopTool,
    ):
        assert tool.surfaces == frozenset({"cli"})


def test_cli_install_without_root_prints_sudo_command(linux_as_user) -> None:
    from hirocli.commands.app import app

    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 1
    assert "needs root" in result.output
    assert f"sudo {PERSON_EXE} service install" in result.output


def _walk_done(**more) -> dict:
    """An install walk's outcome as the run through sudo reports it: every step done."""
    installed = {
        "service": "hiro.service", "manager": "systemd", "user": "michel", "definition_path": "/etc/systemd/system/hiro.service",
        "secrets_file": "/etc/hiro/hiro.env", "secrets_file_created": True, "exec_start": f"{EXE} start --foreground",
        "started": True, "edit_secrets": "sudoedit /etc/hiro/hiro.env", "restart_command": "sudo systemctl restart hiro",
        "logs": "journalctl -u hiro",
    }
    return {"steps": [], "finished": True, "installed": installed, "stopped_at": None, "admin_port": None,
            "site_domain": None, **more}


def test_cli_install_from_a_terminal_runs_itself_through_sudo_then_looks_for_keys(linux_as_user, monkeypatch) -> None:
    """Fixed: the person was told to type it again through sudo, which clears their terminal's variables, so the
    install's key scan found nothing on Linux and Mac. It raises itself for the install, then looks as them, and hands
    the keys it found over with the link the run through sudo made."""
    import json

    from hirocli.commands import service as cmd
    from hirocli.commands.app import app

    order: list[str] = []
    seen: dict = {}

    def look(console):
        order.append("looked")
        return ["a key found"]

    def through_sudo(args):
        order.append("sudo")
        seen["args"] = args
        report = Path(args[args.index("--report") + 1])
        report.write_text(json.dumps({"ok": True, "result": _walk_done(
            admin_port=7001, setup_link="http://localhost:7001/welcome#code")}), encoding="utf-8")
        return 0

    monkeypatch.setattr(cmd, "_sudo_can_ask", lambda: True)
    monkeypatch.setattr(cmd, "_look_for_keys", look)
    monkeypatch.setattr(cmd, "_through_sudo", through_sudo)
    monkeypatch.setattr(cmd, "_hand_keys", lambda console, found, link, port: seen.update(handed=(found, link, port)))
    result = CliRunner().invoke(app, ["service", "install"])

    assert result.exit_code == 0, result.output
    assert order == ["sudo", "looked"]
    assert seen["args"][:3] == [PERSON_EXE, "service", "install"]
    assert seen["handed"] == (["a key found"], "http://localhost:7001/welcome#code", 7001)
    assert "sudo asks for your password" in result.output
    assert "installed and started" in result.output
    assert not Path(seen["args"][-1]).parent.exists()  # the report's folder is gone


def test_cli_install_asks_for_no_keys_when_hiro_has_its_owner(linux_as_user, monkeypatch) -> None:
    """Fixed: the install asked for keys and said "They wait for setup", then dropped them because Hiro had its owner
    already (a workspace kept from an earlier install). With no setup link there is nobody to hand them to: no
    question."""
    import json

    from hirocli.commands import service as cmd
    from hirocli.commands.app import app

    def through_sudo(args):
        report = Path(args[args.index("--report") + 1])
        report.write_text(json.dumps({"ok": True, "result": _walk_done(admin_port=7001)}), encoding="utf-8")
        return 0

    def looked(console):
        raise AssertionError("the install looked for keys nobody can take")

    monkeypatch.setattr(cmd, "_sudo_can_ask", lambda: True)
    monkeypatch.setattr(cmd, "_through_sudo", through_sudo)
    monkeypatch.setattr(cmd, "_look_for_keys", looked)
    monkeypatch.setattr(cmd, "_announce_service_admin", lambda *a, **kw: None)
    result = CliRunner().invoke(app, ["service", "install"])

    assert result.exit_code == 0, result.output
    assert "installed and started" in result.output


def test_cli_install_when_sudo_does_not_run_it(linux_as_user, monkeypatch) -> None:
    from hirocli.commands import service as cmd
    from hirocli.commands.app import app

    monkeypatch.setattr(cmd, "_sudo_can_ask", lambda: True)
    monkeypatch.setattr(cmd, "_through_sudo", lambda args: 1)  # a wrong password: nothing ran, no report
    result = CliRunner().invoke(app, ["service", "install"])

    assert result.exit_code == 1
    assert "installed and started" not in result.output
    assert f"sudo {PERSON_EXE} service install" in result.output


def test_the_run_through_sudo_keeps_its_own_lines_out_of_the_terminal(monkeypatch) -> None:
    import subprocess

    from hirocli.commands import service as cmd

    ran: dict = {}

    def run(args, **kw):
        ran.update(args=args, kw=kw)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(cmd.subprocess, "run", run)
    assert cmd._through_sudo([EXE, "service", "stop"]) == 0
    assert ran["args"] == ["sudo", EXE, "service", "stop"]
    assert ran["kw"]["stdout"] == subprocess.DEVNULL and "stderr" not in ran["kw"]  # sudo's own words still show


def test_an_install_typed_through_sudo_asks_for_no_keys(monkeypatch) -> None:
    """Fixed: under sudo the question was asked and nothing could be found."""
    import io

    from rich.console import Console

    from hirocli.commands import service as cmd

    def asked(*a, **kw):
        raise AssertionError("the install asked to look for keys it can't see")

    monkeypatch.setattr(cmd.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cmd.typer, "confirm", asked)
    monkeypatch.setenv("SUDO_USER", "michel")
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    assert cmd._look_for_keys(Console(file=io.StringIO())) == []


def test_cli_status_when_not_installed(monkeypatch, linux_as_user) -> None:
    from hirocli.commands.app import app

    monkeypatch.setattr(service_linux, "service_state", lambda name: sd.ServiceState(name=name, installed=False))
    result = CliRunner().invoke(app, ["service", "status"])
    assert result.exit_code == 1
    assert "hiro.service is not installed" in result.output
    assert f"sudo {PERSON_EXE} service install" in result.output


def test_cli_start_without_root_prints_sudo_command(linux_as_user) -> None:
    from hirocli.commands.app import app

    result = CliRunner().invoke(app, ["service", "stop"])
    assert result.exit_code == 1
    assert f"sudo {PERSON_EXE} service stop" in result.output


def test_unsupported_system_says_so(monkeypatch) -> None:
    from hirocli.commands.app import app

    monkeypatch.setattr(service_tools, "current_system", lambda: "freebsd14")
    result = CliRunner().invoke(app, ["service", "status"])
    assert result.exit_code == 1
    assert "not supported" in result.output


def test_foreground_start_when_already_running_fails(monkeypatch) -> None:
    # Under systemd a do-nothing foreground start must not exit 0 (the service would look stopped
    # with no error); a background start keeps reporting "already running" as before.
    from hirocli.commands.app import app
    from hirocli.tools import server as server_tools
    from hirocli.tools.server_models import StartResult

    result_obj = StartResult(
        workspace="default", workspace_path="/x", already_running=True, pid=123,
        http_host="127.0.0.1", http_port=18080, admin_port=None,
    )
    monkeypatch.setattr(server_tools.StartTool, "execute", lambda self, **kw: result_obj)

    fg = CliRunner().invoke(app, ["start", "--foreground", "--no-admin"])
    assert fg.exit_code == 1
    assert "already running" in fg.output

    bg = CliRunner().invoke(app, ["start", "--no-admin"])
    assert bg.exit_code == 0




def test_the_cores_unit_asks_for_systemds_watchdog(monkeypatch) -> None:
    """Ground B, phase 12: the core's watcher thread says it lives; a program whose every thread froze is restarted."""
    monkeypatch.delenv("HIRO_HOME", raising=False)
    assert ls.build_spec(user="hiro", group="hiro", workspace=None).watchdog_s == ls.WATCHDOG_S
