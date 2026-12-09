"""A command that changed nothing because its target doesn't exist exits 1, so a script sees it failed."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from hirocli.commands import device as device_cmd
from hirocli.commands import provider as provider_cmd


def _group(register) -> typer.Typer:
    group = typer.Typer()
    register(group, Console())
    return group


def test_revoking_an_unknown_device_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(device_cmd, "run_tool", lambda tool, **kw: SimpleNamespace(removed=False, device_id="phone-x"))
    out = CliRunner().invoke(_group(device_cmd.register), ["revoke", "phone-x"])
    assert out.exit_code == 1


def test_revoking_a_known_device_exits_0(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(device_cmd, "run_tool", lambda tool, **kw: SimpleNamespace(removed=True, device_id="phone-x"))
    assert CliRunner().invoke(_group(device_cmd.register), ["revoke", "phone-x"]).exit_code == 0


def test_removing_a_provider_with_no_entry_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provider_cmd, "run_tool", lambda tool, **kw: SimpleNamespace(removed=False))
    out = CliRunner().invoke(_group(provider_cmd.register), ["remove", "openai", "--yes"])
    assert out.exit_code == 1
