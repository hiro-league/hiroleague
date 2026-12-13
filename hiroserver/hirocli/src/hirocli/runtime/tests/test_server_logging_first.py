"""The server starts its logging before it loads the preferences: a conversion's summary line, written while they
load, reaches the server's daily file. It was lost when logging started after the context was built."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hirocli.domain import workspace
from hirocli.runtime import server_process

# Run in a process of its own: starting the real logging changes the logging of every later test in the same process.
_LOAD_AS_THE_SERVER_DOES = """
import json, sys
from pathlib import Path
from hiro_commons import logging_foundation
from hiro_commons.logging_foundation import daily
from hirocli.domain.config import Config, resolve_log_dir
from hirocli.domain.preferences import load_preferences
from hirocli.runtime.server_process import _start_logging

workspace = Path(sys.argv[1])
config = Config(log_level="INFO")
_start_logging(workspace, config, foreground=False)
load_preferences(workspace)
logging_foundation.flush()
for _day, path in daily.files(resolve_log_dir(workspace, config), "server"):
    for line in path.read_text(encoding="utf-8").splitlines():
        print(json.loads(line)["Body"])
"""


def test_a_conversion_while_the_server_loads_its_preferences_reaches_the_servers_file(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    # An older file the load converts (v4 → v5 here; any conversion logs the same way).
    (workspace / "preferences.json").write_text(json.dumps({"version": 4}), encoding="utf-8")

    done = subprocess.run(
        [sys.executable, "-c", _LOAD_AS_THE_SERVER_DOES, str(workspace)],
        capture_output=True, text=True, encoding="utf-8", timeout=120, check=False,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},  # the lines hold emoji; a Windows console's code page doesn't
    )

    assert done.returncode == 0, done.stderr[-2000:]
    assert "Preferences converted" in done.stdout, "the conversion's summary line is not in server-<day>.jsonl"


def test_the_server_starts_logging_before_it_builds_its_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    class _Stop(Exception):
        pass

    def build(*_args: object, **_kwargs: object) -> None:
        order.append("context")  # the preferences load (and may convert) in here
        raise _Stop

    monkeypatch.setattr(server_process, "_start_logging", lambda *_a, **_k: order.append("logging"))
    monkeypatch.setattr(server_process, "_build_context", build)
    # A fix: _main pins this process to its workspace and starts the loop watcher's thread, and both outlived the
    # test. A later test on the same worker then logged into this test's workspace (the deploy's check of 0.3.27 failed
    # so on Simone). The pin is put back after the test, and the watcher isn't started.
    monkeypatch.setattr(workspace, "_OWN", workspace.serving())
    monkeypatch.setattr(server_process, "_start_loop_watcher", lambda *_a, **_k: (None, False))
    with pytest.raises(_Stop):
        asyncio.run(server_process._main(workspace_path=tmp_path / "ws", workspace_name="ws"))
    assert order == ["logging", "context"]
