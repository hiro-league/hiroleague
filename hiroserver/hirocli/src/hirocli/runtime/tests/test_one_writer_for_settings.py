"""The running core is the one writer of its workspace's preferences.

Before: the ``hiro`` command wrote ``preferences.json`` itself while the core ran; the core kept its own copy in memory,
so its next save wrote the command's change away. Writers inside the core that load, change and save the whole file
(the setup's models, the owner's name) wrote away a save made between their read and their write.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import textwrap
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from hiro_commons.process import write_pid

from hirocli.constants import PID_FILENAME
from hirocli.domain.config import Config, save_config
from hirocli.domain.control_token import new_token
from hirocli.domain.preferences import WorkspacePreferences, load_preferences
from hirocli.runtime import http_server
from hirocli.runtime.preferences_runtime import (
    PreferencePathError,
    WorkspacePreferencesRuntime,
    _CoreHoldsThem,
    edits_between,
    preferences_runtime_for,
)
from hirocli.tools.preferences import PreferencesUpdateTool
from hirocli.tools.registry import ToolRegistry, port_policy

SRC = Path(__file__).resolve().parents[2]  # hirocli/src/hirocli

# The `hiro` command's side, in a process of its own: what a command that writes preferences does while the core runs.
_COMMAND = textwrap.dedent("""
    import sys
    from pathlib import Path
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    prefs = preferences_runtime_for(Path(sys.argv[1]))
    print(type(prefs).__name__)
    prefs.update_many({"memory.user_name": "Maro"})
    prefs.change(lambda p: setattr(p.chat, "max_messages", 11))
""")


class _RunningCore:
    """The core's control port with its preferences' copy, served in a thread on a free port, as `hiro start` does."""

    def __init__(self, workspace: Path) -> None:
        self.prefs = WorkspacePreferencesRuntime(workspace)
        ctx = SimpleNamespace(comm_manager=SimpleNamespace(ctx=SimpleNamespace(preferences=self.prefs)))
        registry = ToolRegistry(policy=port_policy, runtime=ctx)  # type: ignore[arg-type]
        registry.register(PreferencesUpdateTool())
        http_server.app.state.tool_registry = registry
        http_server.app.state.ctx = None
        http_server.app.state.control_token = new_token(workspace)
        self._server = uvicorn.Server(uvicorn.Config(http_server.app, host="127.0.0.1", port=0, log_level="warning"))
        self._thread = threading.Thread(target=lambda: asyncio.run(self._server.serve()), daemon=True)
        self._thread.start()
        for _ in range(500):
            if self._server.started:
                break
            threading.Event().wait(0.01)
        port = self._server.servers[0].sockets[0].getsockname()[1]
        save_config(workspace, Config(http_port=port))
        write_pid(workspace, PID_FILENAME, os.getpid())  # this test's process is the core

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(5)


@pytest.fixture
def core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for name in ("tool_registry", "ctx", "control_token"):
        monkeypatch.setattr(http_server.app.state, name, getattr(http_server.app.state, name, None))
    running = _RunningCore(tmp_path)
    yield running
    running.stop()


def test_a_change_from_the_command_while_the_core_runs_is_still_there_after_the_cores_next_save(
    core: _RunningCore, tmp_path: Path
) -> None:
    # A bare child has no logging set up: its log lines go to a console that must take UTF-8 on Windows too.
    run = subprocess.run([sys.executable, "-c", _COMMAND, str(tmp_path)], capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=120, check=False)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines()[0] == "_CoreHoldsThem"

    assert core.prefs.current.memory.user_name == "Maro"  # the core's own copy holds the command's change
    assert core.prefs.current.chat.max_messages == 11
    core.prefs.update("media.output.voice", True)  # the core's next save, from its admin

    saved = load_preferences(tmp_path)
    assert (saved.memory.user_name, saved.chat.max_messages, saved.media.output.voice) == ("Maro", 11, True)


@pytest.mark.filterwarnings("ignore:Pydantic serializer warnings")  # the wrong value set on purpose below
def test_a_change_the_core_would_refuse_fails_in_words_and_sends_nothing(tmp_path: Path) -> None:
    save_config(tmp_path, Config(http_port=9))  # nothing listens: a call would fail otherwise
    held = _CoreHoldsThem(tmp_path)
    with pytest.raises(PreferencePathError, match="Unknown preference path"):
        held.update_many({"nothing.here": 1})
    with pytest.raises(ValueError):
        held.change(lambda p: setattr(p.chat, "max_messages", "many"))


def test_with_no_core_running_the_command_writes_the_file_itself(tmp_path: Path) -> None:
    prefs = preferences_runtime_for(tmp_path)
    assert type(prefs).__name__ == "_FileWhileNoCore"
    prefs.update_many({"memory.user_name": "Maro"})
    assert load_preferences(tmp_path).memory.user_name == "Maro"


def test_a_pid_file_naming_this_process_is_not_another_core(tmp_path: Path) -> None:
    write_pid(tmp_path, PID_FILENAME, os.getpid())
    assert type(preferences_runtime_for(tmp_path)).__name__ == "_FileWhileNoCore"


def test_a_whole_change_keeps_a_save_made_meanwhile(tmp_path: Path) -> None:
    prefs = WorkspacePreferencesRuntime(tmp_path)
    admin = threading.Thread(target=prefs.update, args=("chat.max_messages", 9))

    def name_memory(draft: WorkspacePreferences) -> None:
        # An admin save while this change is between its read and its write: it waits for the lock, then lands.
        admin.start()
        admin.join(0.2)
        draft.memory.user_name = "Maro"

    prefs.change(name_memory)
    admin.join(5)
    saved = load_preferences(tmp_path)
    assert (saved.memory.user_name, saved.chat.max_messages) == ("Maro", 9)


def test_a_change_with_nothing_changed_writes_nothing(tmp_path: Path) -> None:
    prefs = WorkspacePreferencesRuntime(tmp_path)
    before = (tmp_path / "preferences.json").stat().st_mtime_ns
    prefs.change(lambda draft: None)
    assert (tmp_path / "preferences.json").stat().st_mtime_ns == before


def test_edits_between_names_each_changed_value_at_its_own_path() -> None:
    before = WorkspacePreferences()
    after = before.model_copy(deep=True)
    after.memory.user_name = "Maro"
    after.chat.max_messages = 9
    after.ai.uses["home:ask"] = None
    assert edits_between(before, after) == {
        "memory.user_name": "Maro", "chat.max_messages": 9, "ai.uses.home:ask": None,
    }


def test_edits_between_sends_a_map_whole_when_it_lost_a_key_or_a_key_holds_a_dot() -> None:
    before = WorkspacePreferences()
    before.ai.uses["home:ask"] = None
    after = before.model_copy(deep=True)
    del after.ai.uses["home:ask"]
    assert edits_between(before, after) == {"ai.uses": {}}
    dotted = before.model_copy(deep=True)
    dotted.ai.uses["acme.weather:summary"] = None
    assert edits_between(before, dotted) == {"ai.uses": {"home:ask": None, "acme.weather:summary": None}}


def test_the_core_runs_a_handed_change_only_through_its_port() -> None:
    assert PreferencesUpdateTool.surfaces == frozenset({"http"})
    port_policy(PreferencesUpdateTool(), {"edits": {}})  # allowed there


def test_nothing_outside_the_preferences_layer_saves_the_file_itself() -> None:
    """Every write goes through ``preferences_runtime_for`` (the one writer); a direct save is how the bug came back."""
    allowed = {SRC / "domain" / "preferences" / "io.py", SRC / "runtime" / "preferences_runtime.py"}
    direct = sorted(
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if "tests" not in path.parts and not path.name.startswith("test_") and path not in allowed
        and re.search(r"\bsave_preferences\(", path.read_text(encoding="utf-8"))
    )
    assert direct == [], direct


def test_the_core_writes_its_pid_before_it_reads_any_settings() -> None:
    """Ground B: the core read its preferences, then wrote its pid. A command's save in between saw no core, wrote the
    file only, and the core's next save wrote it away. With the pid first, the one writer hands every save it makes
    after that to the starting core (it waits for its port), and a save before it is in the file the core reads."""
    import ast

    tree = ast.parse((SRC / "runtime" / "server_process.py").read_text(encoding="utf-8"))
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_main")
    first: dict[str, int] = {}
    for node in ast.walk(main):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            first[node.func.id] = min(first.get(node.func.id, node.lineno), node.lineno)
    assert first["write_pid"] < first["load_config"] < first["_build_context"]
