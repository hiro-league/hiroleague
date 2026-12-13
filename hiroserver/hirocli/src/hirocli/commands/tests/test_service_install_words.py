"""What `hiro service install` says about sudoers files written by hand (Ground B, the deploy's faults): a file is
named for removal only when the core's own file holds every line of it."""

from __future__ import annotations

from dataclasses import asdict

from rich.console import Console

from hirocli.commands.service import _print_installed
from hirocli.core_account import HandLines
from hirocli.tools.service_models import ServiceInstallResult

TAR = "michelhabib ALL=(hiro) NOPASSWD: /usr/bin/tar -C /opt/hiroleague/data -X /etc/aicam-backup/hiro.exclude -cf - ."
STOP = "michelhabib ALL=(root) NOPASSWD: /usr/bin/systemctl stop hiro.service"


def _said(*hands: HandLines) -> str:
    result = ServiceInstallResult(
        service="hiro.service", manager="systemd", user="hiro", definition_path="/etc/systemd/system/hiro.service",
        secrets_file="/etc/hiro/hiro.env", secrets_file_created=False, exec_start="hiro start", started=True,
        edit_secrets="sudoedit /etc/hiro/hiro.env", restart_command="sudo systemctl restart hiro.service",
        logs="journalctl -u hiro.service -f", sudo_lines="/etc/sudoers.d/hiro", by_hand=list(hands))
    console = Console(record=True, width=300)
    _print_installed(console, asdict(result), None)
    return console.export_text()


def test_a_file_whose_lines_are_all_the_cores_is_named_for_removal() -> None:
    said = _said(HandLines("/etc/sudoers.d/hiroleague-deploy", [STOP], []))
    assert "/etc/sudoers.d/hiroleague-deploy (its lines are in /etc/sudoers.d/hiro now: remove them" in said


def test_a_file_with_lines_of_its_own_says_which_go_and_that_the_rest_stays() -> None:
    said = _said(HandLines("/etc/sudoers.d/mixed", [STOP], [TAR]))
    assert "its lines are in" not in said
    assert "its other lines stay" in said
    assert f"can go: {STOP}" in said
    assert f"stays:  {TAR}" in said
