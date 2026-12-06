"""Pair again is refused while the app is connected (Ground B): a code then could only hand its approvals to another
program."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hirocli.admin_svelte.routes import extensions


class _Manager:
    def __init__(self, connected: dict[str, str]) -> None:
        self.connected = connected

    def name_of(self, extension_id: str) -> str:
        return self.connected.get(extension_id, "")


def _request(tmp_path: Path, manager: _Manager) -> SimpleNamespace:
    ctx = SimpleNamespace(workspace_path=tmp_path, extension_manager=manager)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ctx=ctx)))


def test_a_connected_app_is_not_paired_again(tmp_path: Path) -> None:
    request = _request(tmp_path, _Manager({"ext-1": "homehiro"}))
    with patch.object(extensions.ExtensionService, "workspace_path", return_value=tmp_path), \
            patch.object(extensions.ExtensionService, "pair_again_code") as code:
        answer = asyncio.run(extensions.pair_extension_again("ext-1", request, "ws"))
    code.assert_not_called()
    assert answer.status_code == 400
    assert "homehiro is connected" in json.loads(answer.body)["detail"]


def test_an_app_that_cant_connect_gets_its_code(tmp_path: Path) -> None:
    request = _request(tmp_path, _Manager({}))
    with patch.object(extensions.ExtensionService, "workspace_path", return_value=tmp_path), \
            patch.object(extensions.ExtensionService, "pair_again_code") as code:
        code.return_value = SimpleNamespace(ok=False, data=None, error="That extension isn't in the list any more.")
        asyncio.run(extensions.pair_extension_again("ext-1", request, "ws"))
    code.assert_called_once()
