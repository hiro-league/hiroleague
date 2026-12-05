from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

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
