"""The front door's Linux setup makes sure avahi is there: without it a fresh Ubuntu announces no name on the LAN."""

from __future__ import annotations

import logging
import subprocess

import pytest

from hirocli import front_door_setup as door


class _Apt:
    """Stands in for apt-get: records each call, answers with the exit code given for its first word."""

    def __init__(self, codes: dict[str, int] | None = None) -> None:
        self.calls: list[tuple[list[str], str]] = []
        self.codes = codes or {}

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw["env"].get("DEBIAN_FRONTEND", "")))
        code = self.codes.get(cmd[1], 0)
        return subprocess.CompletedProcess(cmd, code, "", "E: Could not get lock /var/lib/dpkg/lock-frontend" if code else "")


def _system(monkeypatch: pytest.MonkeyPatch, *programs: str, apt: _Apt) -> None:
    monkeypatch.setattr(door.shutil, "which", lambda name: f"/usr/bin/{name}" if name in programs else None)
    monkeypatch.setattr(door.subprocess, "run", apt)


def test_avahi_there_already_installs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    apt = _Apt()
    _system(monkeypatch, "avahi-publish", "apt-get", apt=apt)
    assert door.ensure_avahi() == "avahi (announces each name on the LAN)"
    assert apt.calls == []


def test_a_fresh_ubuntu_gets_avahi_from_apt_without_a_question(monkeypatch: pytest.MonkeyPatch) -> None:
    apt = _Apt()
    _system(monkeypatch, "apt-get", apt=apt)
    assert door.ensure_avahi() == "avahi (installed now; announces each name on the LAN)"
    assert apt.calls == [(["apt-get", "update"], "noninteractive"),
                         (["apt-get", "install", "-y", "avahi-daemon", "avahi-utils"], "noninteractive")]


def test_apt_failing_never_fails_the_install_and_says_what_to_do(monkeypatch: pytest.MonkeyPatch,
                                                                 caplog: pytest.LogCaptureFixture) -> None:
    _system(monkeypatch, "apt-get", apt=_Apt({"install": 100}))
    caplog.set_level(logging.WARNING)
    said = door.ensure_avahi()
    assert said.startswith("avahi isn't installed") and "avahi-daemon and avahi-utils" in said
    warned = [r for r in caplog.records if "avahi couldn't be installed" in r.getMessage()]
    assert warned and warned[0].levelno == logging.WARNING


def test_no_apt_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    apt = _Apt()
    _system(monkeypatch, apt=apt)
    assert door.ensure_avahi().startswith("avahi isn't installed")
    assert apt.calls == []


def test_the_front_doors_account_is_made_in_its_own_new_group() -> None:
    cmd = door.new_account_command(group_exists=False)
    assert cmd[:3] == ["useradd", "--system", "--user-group"] and cmd[-1] == door.SERVICE


def test_a_group_left_by_an_earlier_install_is_used() -> None:
    """Fixed: `useradd --user-group` refuses when the group is there, so an install after an uninstall stopped at its
    first step (Ubuntu, Nov 30)."""
    cmd = door.new_account_command(group_exists=True)
    assert "--user-group" not in cmd
    assert cmd[cmd.index("--gid") + 1] == door.SERVICE and cmd[-1] == door.SERVICE


def test_removing_the_front_door_removes_its_group_too(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """Fixed: userdel keeps the group while the core's account is in it, and the group then stopped the next install."""
    unit = tmp_path / "hiro-caddy.service"
    unit.write_text("[Unit]\n", encoding="utf-8")
    ran: list[tuple[list[str], tuple[int, ...]]] = []

    def run(cmd, what, *, ok_codes=(0,)):
        ran.append((cmd, ok_codes))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(door, "LINUX_UNIT", unit)
    monkeypatch.setattr(door, "_run", run)
    monkeypatch.setattr(door, "LINUX_HOME", tmp_path)
    assert door.uninstall_linux() == door.FrontDoorRemoved(True)
    assert not unit.exists()
    assert ran[-2:] == [(["userdel", door.SERVICE], (0, 6)), (["groupdel", door.SERVICE], (0, 6))]
