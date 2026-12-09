"""Where a `hiro` command keeps its own log: the workspace's logs folder, only when this account may write there."""

from __future__ import annotations

import os
from pathlib import Path

from hirocli.commands.app import may_write_log


def test_a_folder_this_account_writes_keeps_the_command_s_log(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    assert may_write_log(logs)
    assert may_write_log(tmp_path / "not-yet")  # made at the first line, in a folder this account writes


def test_a_folder_only_read_keeps_none(tmp_path: Path, monkeypatch) -> None:
    # A person in the hiro group reads the core's workspace but may not write its logs (Ground B, phase 13)
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(os, "access", lambda path, mode: mode != os.W_OK)
    assert not may_write_log(logs)
