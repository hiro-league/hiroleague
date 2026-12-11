"""`hiro extension remove` finds an installed app where the core's databases are written: through the running core,
never by opening them itself (a person in the hiro group only reads them: Ground B, phase 13)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from hirocli.commands import extension as extension_cmd
from hirocli.commands import extension_install
from hirocli.domain import installs, workspace, workspace_server_client
from hirocli.tools.extension import ExtensionListResult
from hirocli.tools.extension_install import InstallsResult

HELLO = {"key": "example.hello", "title": "Hello", "folder": "/opt/hiroleague/apps/example.hello"}


@pytest.fixture
def through_core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    seen: dict = {"tools": [], "removed": []}

    def run_tool(tool, **params):
        seen["tools"].append(tool.name)
        if tool.name == "extension_installs":
            return InstallsResult(installs=[HELLO])
        return ExtensionListResult(extensions=[{"extension_id": "ext-123", "name": "example.hello"}])

    def opened_itself(*_a, **_k):
        raise AssertionError("the command opened the core's databases itself")

    monkeypatch.setattr(workspace_server_client, "run_tool", run_tool)
    monkeypatch.setattr(installs, "get_install", opened_itself)
    monkeypatch.setattr(workspace, "resolve_workspace",
                        lambda name=None: (SimpleNamespace(path=str(tmp_path), id="ws-1"), None))
    monkeypatch.setattr(extension_install, "remove_installed",
                        lambda console, path, ws_id, key, *, purge: seen["removed"].append((ws_id, key, purge)))
    return seen


def _group() -> typer.Typer:
    group = typer.Typer()
    extension_cmd.register(group, Console())
    return group


def test_an_installed_app_is_found_by_its_key_through_the_core(through_core: dict) -> None:
    out = CliRunner().invoke(_group(), ["remove", "example.hello", "--purge", "--yes"])
    assert out.exit_code == 0, out.output
    assert through_core["tools"] == ["extension_installs"]
    assert through_core["removed"] == [("ws-1", "example.hello", True)]


def test_an_installed_app_is_found_by_its_paired_id_through_the_core(through_core: dict) -> None:
    out = CliRunner().invoke(_group(), ["remove", "ext-123"])
    assert out.exit_code == 0, out.output
    assert through_core["tools"] == ["extension_installs", "extension_list"]
    assert through_core["removed"] == [("ws-1", "example.hello", False)]


def test_a_channel_is_found_through_the_core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.domain import channel_config
    from hirocli.tools.channel import ChannelListResult

    asked: list[str] = []
    stepped: list[tuple] = []

    def run_tool(tool, **params):
        asked.append(tool.name)
        if tool.name == "extension_installs":
            return InstallsResult(installs=[])
        if tool.name == "extension_list":
            return ExtensionListResult(extensions=[])
        return ChannelListResult(channels=[{"name": "whatsapp", "enabled": True, "command": "", "config_keys": []}])

    def opened_itself(*_a, **_k):
        raise AssertionError("the command opened the core's databases itself")

    monkeypatch.setattr(workspace_server_client, "run_tool", run_tool)
    monkeypatch.setattr(channel_config, "load_channel_config", opened_itself)
    monkeypatch.setattr(workspace, "resolve_workspace",
                        lambda name=None: (SimpleNamespace(path=str(tmp_path), id="ws-1"), None))
    monkeypatch.setattr(extension_install, "channel_step",
                        lambda console, tool, name, params, ws: stepped.append((tool, name, params)) or True)
    out = CliRunner().invoke(_group(), ["remove", "whatsapp"])
    assert out.exit_code == 0, out.output
    assert asked[-1] == "channel_list"
    assert stepped == [("extension_remove_channel", "whatsapp", {"purge": False})]
