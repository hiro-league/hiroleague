"""A start loads its libraries before its event loop runs, and gives its process id before that: on a fresh install, or
just after an upgrade, they all compile first (minutes of work on a slow machine). On the loop they held it 6 to 21 s;
before the id, they made `hiro start` report a start that was going well as failed."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from hirocli.constants import ENV_ADMIN_UI, ENV_DATA_DIR, ENV_SERVICE_MANAGER, ENV_WORKSPACE, ENV_WORKSPACE_PATH, PID_FILENAME
from hirocli.domain.config import Config, save_config
from hirocli.runtime import first_imports, server_process

SCRIPT = Path(server_process.__file__)
# A library is hundreds of modules; a few small ones a first call brings are no stall
_A_FEW = 40

# The server's script, run as `hiro start` runs it, with a finder that sees each module first looked for
_AS_HIRO_START = """
import asyncio, json, runpy, socket, sys, threading, time
from pathlib import Path

script, out, port, pid_file = sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
seen = {"on_the_loop": [], "pid_before_the_heavy_imports": None}

class Finder:
    @staticmethod
    def find_spec(name, path=None, target=None):
        if name == "langgraph" and seen["pid_before_the_heavy_imports"] is None:
            seen["pid_before_the_heavy_imports"] = pid_file.exists()
        if asyncio._get_running_loop() is not None:
            seen["on_the_loop"].append(name)
        return None

def stop_once_up():
    while True:
        try:
            socket.create_connection(("127.0.0.1", int(port)), timeout=2).close()
            break
        except OSError:
            time.sleep(0.1)
    time.sleep(1)  # each part's first round
    from hirocli.runtime.http_server import request_shutdown
    request_shutdown("now")

sys.meta_path.insert(0, Finder)
threading.Thread(target=stop_once_up, daemon=True).start()
sys.argv = [script]
runpy.run_path(script, run_name="__main__")
out.write_text(json.dumps(seen), encoding="utf-8")
"""


def _free_ports(count: int) -> list[int]:
    held = [socket.socket() for _ in range(count)]
    try:
        for s in held:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in held]
    finally:
        for s in held:
            s.close()


def test_a_whole_start_imports_no_library_on_its_loop_and_gives_its_pid_first(tmp_path: Path) -> None:
    workspace, out = tmp_path / "ws", tmp_path / "seen.json"
    workspace.mkdir()
    http, admin, extension, gateway = _free_ports(4)
    save_config(workspace, Config(device_id="first-imports-test", http_port=http, admin_port=admin, extension_port=extension,
                                  gateway_port=gateway, gateway_builtin=False))
    env = {**os.environ, ENV_DATA_DIR: str(tmp_path / "data"), ENV_WORKSPACE_PATH: str(workspace), ENV_WORKSPACE: "ws",
           ENV_ADMIN_UI: "1", "OUTPUTS": "off", "PYTHONIOENCODING": "utf-8"}
    for name in (ENV_SERVICE_MANAGER, "HIRO_FRONT_DOOR"):  # no service here, and no front door to load
        env.pop(name, None)

    done = subprocess.run(
        [sys.executable, "-c", _AS_HIRO_START, str(SCRIPT), str(out), str(http), str(workspace / PID_FILENAME)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, check=False, env=env,
    )

    assert done.returncode == 0 and out.exists(), done.stderr[-3000:]
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["pid_before_the_heavy_imports"] is True
    on_the_loop = seen["on_the_loop"]
    assert len(on_the_loop) < _A_FEW, (
        f"{len(on_the_loop)} modules were imported on the loop: add what brings them to runtime/first_imports.py: {on_the_loop}"
    )


def test_a_library_that_fails_to_load_is_said_and_the_rest_load(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    loaded: list[str] = []

    def load(name: str) -> None:
        if name == "broken":
            raise ImportError("its native library is missing")
        loaded.append(name)

    monkeypatch.setattr(first_imports, "_PARTS", ("one", "broken", "two"))
    monkeypatch.setattr(first_imports, "_ADMIN", ("admin",))
    for step in ("_tools", "_pictures", "_keyring", "_zeroconf"):
        monkeypatch.setattr(first_imports, step, lambda: None)
    monkeypatch.setattr(first_imports.importlib, "import_module", load)
    with caplog.at_level("WARNING"):
        first_imports.load(admin=False)
    assert loaded == ["one", "two"]  # and nothing of the admin, which this start doesn't serve
    assert [r.levelname for r in caplog.records if "broken" in r.getMessage()] == ["WARNING"]
