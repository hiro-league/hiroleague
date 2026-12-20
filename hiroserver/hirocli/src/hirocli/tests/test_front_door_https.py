"""The front door's setup for https: Windows' rule for the second port, and an uninstall that leaves no key behind
(Caddy saves the last configuration it took, each name's key included)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from hiro_commons import launchd_service
from hiro_commons import winsw_service as w
from typer.testing import CliRunner

from hirocli import front_door_setup as door
from hirocli.tools import service as service_tools
from hirocli.tools import teardown
from hirocli.tools.service_models import ServiceUninstallResult

KEY = "-----BEGIN PRIVATE KEY-----"
WITH_HTTPS = {"admin": {}, "apps": {"tls": {"certificates": {"load_pem": [{"certificate": "x", "key": KEY}]}}}}
HTTP_ALONE = {"admin": {}, "apps": {"http": {}}}


def _saved(caddy_home: Path, config: object) -> Path:
    autosave = caddy_home / "config" / "caddy" / "autosave.json"
    autosave.parent.mkdir(parents=True, exist_ok=True)
    autosave.write_text(config if isinstance(config, str) else json.dumps(config), encoding="utf-8")
    return autosave


@pytest.fixture
def ran(monkeypatch) -> list[list[str]]:
    commands: list[list[str]] = []

    def run(cmd, what, *, ok_codes=(0,)):
        commands.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(door, "_run", run)
    return commands


@pytest.mark.parametrize(("config", "https"), [(WITH_HTTPS, True), (HTTP_ALONE, False), ("{broken", False)])
def test_an_uninstall_deletes_the_configuration_caddy_saved(tmp_path, monkeypatch, ran, config, https) -> None:
    unit = tmp_path / "hiro-caddy.service"
    unit.write_text("[Unit]\n", encoding="utf-8")
    monkeypatch.setattr(door, "LINUX_UNIT", unit)
    monkeypatch.setattr(door, "LINUX_HOME", tmp_path)
    autosave = _saved(tmp_path, config)
    assert door.uninstall_linux() == door.FrontDoorRemoved(True, https)
    assert not autosave.exists()


def test_on_a_mac_too(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(launchd_service, "uninstall_service", lambda label: True)
    autosave = _saved(tmp_path / "caddy", WITH_HTTPS)
    assert door.uninstall_mac(tmp_path) == door.FrontDoorRemoved(True, True)
    assert not autosave.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="a service's path is Windows' own")
def test_on_windows_with_its_rules(tmp_path, monkeypatch, ran) -> None:
    monkeypatch.setattr(w, "service_state", lambda name: w.ServiceState(
        name=name, installed=True, state="RUNNING", binary_path=f'"{tmp_path / "service" / "hiro-caddy.exe"}"'))
    monkeypatch.setattr(w, "remove_service", lambda name: True)
    autosave = _saved(tmp_path / "caddy", WITH_HTTPS)
    assert door.uninstall_windows() == door.FrontDoorRemoved(True, True)
    assert not autosave.exists()
    assert [c[-1] for c in ran] == [f"name={r}" for r in (door.RULE_CADDY, door.RULE_HTTPS, door.RULE_NAMES)]


def test_the_rule_opens_443_to_caddy_alone(ran) -> None:
    door._netsh_rule(door.RULE_HTTPS, Path("caddy.exe"), "TCP", 443)
    assert ran[0][3:5] == ["delete", "rule"]
    assert {"program=caddy.exe", "protocol=TCP", "localport=443", "action=allow"} <= set(ran[1])


def test_a_saved_configuration_that_cant_be_deleted_is_said(tmp_path, monkeypatch, caplog) -> None:
    autosave = _saved(tmp_path, WITH_HTTPS)
    warned: list[str] = []
    monkeypatch.setattr(door.log, "warning", lambda words, **kw: warned.append(kw["path"]))

    def refuse(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "unlink", refuse)
    assert door._clear_autosave(tmp_path) is False
    assert warned == [str(autosave)]


def test_the_uninstall_says_the_devices_still_trust_it(monkeypatch) -> None:
    """Hiro can't take the certificate off a device: both commands say who does."""
    from hirocli.commands.app import app

    def removed(self, workspace=None):
        return ServiceUninstallResult(service="hiro", removed=True, secrets_file=None, front_door_removed=True,
                                      https_on_devices=True)

    monkeypatch.setattr(service_tools.ServiceUninstallTool, "execute", removed)
    said = " ".join(CliRunner().invoke(app, ["service", "uninstall"]).output.split())
    assert 'The devices set up for https still trust Hiro\'s certificate: remove "Hiro League"' in said

    monkeypatch.setattr(teardown.ctrl, "stop_server", lambda path: (False, None))
    plan = teardown.WorkspaceTeardown(id="x", name="default", path="nowhere", running=False, service="hiro",
                                      service_workspace=None, purge=False, leaves_list=False)
    teardown.carry_out_workspace(plan)
    assert teardown.HTTPS_ON_DEVICES in plan.done and plan.problem is None


def test_the_command_shows_the_certificate_s_last_day_as_the_page_does(monkeypatch) -> None:
    """Fixed: it gave the day in UTC, one before the page's when the certificate was made late in the evening."""
    from datetime import datetime

    from hirocli.commands.app import app
    from hirocli.domain import workspace_server_client
    from hirocli.tools.https import HttpsResult

    for expires in ("2036-12-18T00:30:00+00:00", "2036-12-18T23:30:00+00:00"):  # one of them is another day here
        now = HttpsResult(on=True, address="https://hiro.local", expires=expires, fingerprint="AB", problem="")
        monkeypatch.setattr(workspace_server_client, "run_tool", lambda tool, now=now, **asked: now)
        here = datetime.fromisoformat(expires).astimezone()
        said = CliRunner().invoke(app, ["https", "status"]).output
        assert f"expires {here:%b} {here.day}, {here.year}" in said
