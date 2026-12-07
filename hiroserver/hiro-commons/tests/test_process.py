from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from hiro_commons import process


def test_uv_python_cmd_uses_workspace_python(monkeypatch) -> None:
    workspace_root = Path("/tmp/hiro-workspace")

    monkeypatch.setattr(process, "find_workspace_root", lambda: workspace_root)

    assert process.uv_python_cmd() == [
        "uv",
        "run",
        "--directory",
        str(workspace_root),
        "python",
    ]


def test_uv_python_cmd_falls_back_to_current_interpreter(monkeypatch) -> None:
    monkeypatch.setattr(process, "find_workspace_root", lambda: None)

    assert process.uv_python_cmd() == [sys.executable]


def test_wait_for_pid_error_includes_stderr_tail(tmp_path) -> None:
    stderr_log = tmp_path / "stderr.log"
    stderr_log.write_text("\n".join(f"line {i}" for i in range(45)), encoding="utf-8")

    try:
        process.wait_for_pid(
            tmp_path,
            "missing.pid",
            timeout=0,
            stderr_log=stderr_log,
        )
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("wait_for_pid should fail when no PID file appears")

    assert "Recent stderr:" in message
    assert "line 5" in message
    assert "line 44" in message
    assert "line 0" not in message


def _posix_kill(monkeypatch, answers: dict[int, type[OSError] | None]) -> None:
    """`os.kill(pid, 0)` as POSIX answers it, on any system: nothing (ours), PermissionError (another account's) or
    ProcessLookupError (gone)."""
    def kill(pid: int, sig: int) -> None:
        error = answers[pid]
        if error is not None:
            raise error(pid)

    monkeypatch.setattr(process, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(process.os, "kill", kill)


def test_another_accounts_process_is_running(monkeypatch) -> None:
    # The lab (Ubuntu, Dec 5, 2026): a service core read as "not running" from a person's terminal, so their `hiro`
    # command wrote beside it
    _posix_kill(monkeypatch, {10: None, 11: PermissionError, 12: ProcessLookupError})

    assert process.is_running(10)
    assert process.is_running(11)
    assert not process.is_running(12)


# A plugin's process record carries its start time (Ground B, phase 6): a number reused after a power cut is never
# acted on, and the core never ends itself or its own group.


def test_a_plugins_record_carries_its_start_time(tmp_path: Path) -> None:
    process.write_channel_pid(tmp_path, "whatsapp", os.getpid())

    pid, create_time = process.read_channel_record(tmp_path, "whatsapp")
    assert pid == os.getpid()
    assert create_time is not None
    assert process.running_channel_pid(tmp_path, "whatsapp") == os.getpid()


def test_a_record_with_a_number_alone_is_not_the_cores_and_goes(tmp_path: Path) -> None:
    # An older core's record, or one left by a power cut: the number may name any process now
    target = process.channel_pid_file(tmp_path, "whatsapp")
    target.parent.mkdir(parents=True)
    target.write_text(str(os.getpid()), encoding="utf-8")

    assert process.running_channel_pid(tmp_path, "whatsapp") is None
    assert not target.exists()


def test_a_number_reused_by_another_process_is_left_alone(tmp_path: Path) -> None:
    target = process.channel_pid_file(tmp_path, "whatsapp")
    target.parent.mkdir(parents=True)
    target.write_text(f"{os.getpid()}\n12345.0", encoding="utf-8")  # this number, another process's start time

    assert process.running_channel_pid(tmp_path, "whatsapp") is None
    assert not target.exists()


def test_the_core_never_ends_itself(monkeypatch) -> None:
    sent: list[object] = []
    warned: list[str] = []
    # The structlog proxy writes through stdlib logging only once set up: read its warning where it is made
    monkeypatch.setattr(process, "log", SimpleNamespace(warning=lambda words, **_: warned.append(words)))
    monkeypatch.setattr(process.subprocess, "run", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(process.os, "kill", lambda *a: sent.append(a))
    if sys.platform != "win32":
        monkeypatch.setattr(process.os, "killpg", lambda *a: sent.append(a))

    assert not process.kill_process(os.getpid(), include_tree=True)
    assert sent == []
    assert warned and "core's own group" in warned[0]


@pytest.mark.skipif(sys.platform == "win32", reason="a process group is POSIX's")
def test_a_reused_number_in_the_cores_own_group_is_never_signalled(monkeypatch) -> None:
    # After a power cut the record's number belonged to a process in the core's own group: ending "its group" ended
    # the core
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])  # same group as this test
    try:
        assert process.is_own_group(child.pid)
        assert not process.kill_process(child.pid, include_tree=True)
        assert child.poll() is None
        assert not process.end_group(os.getpgrp())
    finally:
        child.kill()
        child.wait()
