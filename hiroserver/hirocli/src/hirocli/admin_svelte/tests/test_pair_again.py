"""Pair again is refused while the app is connected (Ground B): a code then could only hand its approvals to another
program. The tool refuses it, so the admin page, `hiro extension pair-again` and the control port all meet it."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from hirocli.admin_svelte.routes import extensions
from hirocli.domain.extensions import add_paired_extension, load_extension_pairing
from hirocli.tools import extension as extension_tools
from hirocli.tools.extension import ExtensionPairAgainTool


class _Manager:
    def __init__(self, connected: dict[str, str]) -> None:
        self.connected = connected

    def name_of(self, extension_id: str) -> str:
        return self.connected.get(extension_id, "")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(extension_tools, "_resolve_path", lambda _ws: tmp_path)
    return add_paired_extension(tmp_path, name="home", public_key="pk-home", info={"name": "home"}).extension_id


def _server(tmp_path: Path, manager: _Manager) -> SimpleNamespace:
    return SimpleNamespace(workspace_path=tmp_path, extension_manager=manager)


def _request(server: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ctx=server)))


def test_the_admin_page_refuses_a_connected_app(tmp_path: Path, home: str, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    request = _request(_server(tmp_path, _Manager({home: "home"})))

    answer = asyncio.run(extensions.pair_extension_again(home, request, "ws"))

    assert answer.status_code == 400
    assert "home is connected" in json.loads(answer.body)["detail"]
    assert load_extension_pairing(tmp_path) is None
    [line] = [r for r in caplog.records if "Pair again refused" in r.getMessage()]
    assert line.levelno == logging.WARNING and "home" in line.getMessage()


def test_the_admin_page_gives_a_code_to_an_app_that_cant_connect(tmp_path: Path, home: str) -> None:
    request = _request(_server(tmp_path, _Manager({})))

    answer = asyncio.run(extensions.pair_extension_again(home, request, "ws"))

    assert answer["pairs_again"] == "home" and load_extension_pairing(tmp_path).extension_id == home


def test_the_control_port_refuses_a_connected_app(tmp_path: Path, home: str) -> None:
    # What the server's /invoke attaches: the server is reached as comm_manager.ctx (the hiro command's way in).
    tool = ExtensionPairAgainTool()
    tool.attach_runtime(SimpleNamespace(comm_manager=SimpleNamespace(ctx=_server(tmp_path, _Manager({home: "home"})))))

    with pytest.raises(ValueError, match="home is connected"):
        tool.execute(home)
    assert load_extension_pairing(tmp_path) is None


def test_a_core_serving_another_workspace_refuses_nothing_here(tmp_path: Path, home: str) -> None:
    tool = ExtensionPairAgainTool()
    tool.attach_runtime(_server(tmp_path / "other", _Manager({home: "home"})))

    assert tool.execute(home).pairs_again == "home"
