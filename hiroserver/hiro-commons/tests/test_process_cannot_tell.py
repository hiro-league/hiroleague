"""A check of whether a process runs that couldn't be made is not "stopped".

Dec 22, 2026: with the PC out of memory, Windows couldn't start `tasklist`, a running core read as stopped, and its
record was deleted: a red dot in the admin until its next restart, for every workspace the status walked over.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from hiro_commons import process

RECORD = "run/server.pid"


@pytest.fixture
def warned(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    lines: list[tuple[str, dict]] = []
    monkeypatch.setattr(process, "log", SimpleNamespace(
        warning=lambda words, **fields: lines.append((words, fields)), debug=lambda *a, **k: None))
    return lines


def _no_new_process(*args: object, **kwargs: object) -> None:
    raise OSError(22, "The paging file is too small for this operation to complete", None, 1455)


def _fails_without_a_word(*args: object, **kwargs: object) -> SimpleNamespace:
    return SimpleNamespace(returncode=1, stdout="", stderr="")


@pytest.mark.parametrize("run", [_no_new_process, _fails_without_a_word])
def test_a_running_process_is_running_when_no_program_can_be_started(monkeypatch, tmp_path: Path, run) -> None:
    process.write_pid(tmp_path, RECORD)
    monkeypatch.setattr(process.subprocess, "run", run)

    assert process.read_running_pid(tmp_path, RECORD) == os.getpid()
    assert (tmp_path / RECORD).exists()


@pytest.fixture
def cannot_tell(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A record of this running process, whose check can't be made from now on."""
    process.write_pid(tmp_path, RECORD)
    monkeypatch.setattr(process, "_pid_exists", lambda pid: None)
    return tmp_path


def test_a_check_that_couldnt_be_made_reads_as_running_with_a_warning(cannot_tell: Path, warned) -> None:
    assert process.read_running_pid(cannot_tell, RECORD) == os.getpid()
    assert (cannot_tell / RECORD).exists()
    assert len(warned) == 1 and "Couldn't tell" in warned[0][0] and warned[0][1] == {"pid": os.getpid()}


def test_a_start_time_that_couldnt_be_read_reads_as_running(monkeypatch, tmp_path: Path, warned) -> None:
    process.write_pid(tmp_path, RECORD)
    monkeypatch.setattr(process, "_proc_create_time", lambda pid: None)

    assert process.read_running_pid(tmp_path, RECORD) == os.getpid()
    assert process.confirmed_pid(tmp_path, RECORD) is None
    assert len(warned) == 2


def test_a_process_that_couldnt_be_confirmed_is_never_ended(cannot_tell: Path, warned, monkeypatch) -> None:
    ended: list[int] = []
    monkeypatch.setattr(process, "kill_process", lambda pid, **_: ended.append(pid) or True)

    assert process.confirmed_pid(cannot_tell, RECORD) is None
    assert process.stop_process(cannot_tell, RECORD) is False
    assert ended == []
    assert (cannot_tell / RECORD).exists()


def test_a_plugins_record_stays_when_its_process_couldnt_be_checked(monkeypatch, tmp_path: Path, warned) -> None:
    process.write_channel_pid(tmp_path, "whatsapp", os.getpid())
    monkeypatch.setattr(process, "_pid_exists", lambda pid: None)

    assert process.running_channel_pid(tmp_path, "whatsapp") is None  # so it is never ended
    assert process.channel_pid_file(tmp_path, "whatsapp").exists()


def test_a_read_of_a_stale_record_leaves_it_and_a_stop_removes_it(tmp_path: Path) -> None:
    target = tmp_path / RECORD
    target.parent.mkdir()
    target.write_text(f"{os.getpid()}\n12345.0", encoding="utf-8")  # this number, another process's start time

    assert process.read_running_pid(tmp_path, RECORD) is None
    assert process.confirmed_pid(tmp_path, RECORD) is None
    assert target.exists()
    assert process.stop_process(tmp_path, RECORD) is False
    assert not target.exists()


def test_a_process_that_ended_is_gone_even_while_its_parent_holds_it() -> None:
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        assert process.is_running(child.pid)
    finally:
        child.communicate(b"\n", timeout=30)
    assert not process.is_running(child.pid)  # on Windows Popen still holds its handle here


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own check")
def test_windows_own_check(monkeypatch) -> None:
    pid = os.getpid()
    assert process._windows_pid_exists(pid) is True
    assert process._windows_pid_exists(pid + 1) is False  # Windows opens `pid` for it: no such process
    assert process._windows_pid_exists(4) is True  # the System process: no one may open it
    assert process._windows_pid_exists(0x7FFFFFFC) is False

    def refused(error: int) -> SimpleNamespace:
        def open_process(*_a: object) -> None:
            process.ctypes.set_last_error(error)

        return SimpleNamespace(OpenProcess=open_process)

    monkeypatch.setattr(process, "_kernel32", lambda: refused(1455))  # the paging file is too small
    assert process._windows_pid_exists(pid) is None

    def no_memory() -> None:
        raise MemoryError

    monkeypatch.setattr(process, "_kernel32", no_memory)
    assert process._windows_pid_exists(pid) is None
