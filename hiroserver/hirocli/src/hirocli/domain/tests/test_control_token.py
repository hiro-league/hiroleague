"""The control port's token: one per start, owner-only, read with words when it can't be."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from hirocli.domain import control_token
from hirocli.domain.control_token import ControlTokenError


def test_each_start_writes_a_new_token_the_caller_reads_back(tmp_path: Path) -> None:
    first = control_token.new_token(tmp_path)
    assert control_token.read_token(tmp_path) == first
    second = control_token.new_token(tmp_path)
    assert second != first and control_token.read_token(tmp_path) == second
    assert control_token.auth_headers(tmp_path) == {"Authorization": f"Bearer {second}"}
    # Nothing but the token is left in the run folder (no temporary file)
    assert [p.name for p in control_token.token_path(tmp_path).parent.iterdir()] == ["control.token"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes; a Windows file takes its folder's rights")
def test_the_token_is_readable_by_the_cores_account_only(tmp_path: Path) -> None:
    control_token.new_token(tmp_path)
    mode = stat.S_IMODE(os.stat(control_token.token_path(tmp_path)).st_mode)
    assert mode == 0o600


def test_a_missing_token_is_said_in_words(tmp_path: Path) -> None:
    with pytest.raises(ControlTokenError, match="missing"):
        control_token.read_token(tmp_path)


def test_a_stop_removes_its_own_token_never_a_newer_starts(tmp_path: Path) -> None:
    old = control_token.new_token(tmp_path)
    newer = control_token.new_token(tmp_path)  # a restart's new process wrote its own first
    control_token.remove_token(tmp_path, old)
    assert control_token.read_token(tmp_path) == newer
    control_token.remove_token(tmp_path, newer)
    assert not control_token.token_path(tmp_path).exists()
    control_token.remove_token(tmp_path, newer)  # already gone: nothing to do


def test_only_the_exact_bearer_token_matches() -> None:
    assert control_token.matches("abc", "Bearer abc")
    for header in (None, "", "abc", "Bearer ", "Bearer abd", "Basic abc", "bearer abc"):
        assert not control_token.matches("abc", header), header
    assert not control_token.matches("", "Bearer ")  # a core with no token refuses everyone


def test_a_service_cores_token_is_read_by_its_group() -> None:
    """Phase 13: the administrators in the core's group read its token (`hiro status`, the deploy's health check); a
    core a person runs keeps it to that person."""
    assert control_token.token_mode(group_reads=True) == 0o640
    assert control_token.token_mode(group_reads=False) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes; a Windows file takes its folder's rights")
def test_a_service_cores_token_file_is_made_group_readable(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        control_token.new_token(tmp_path, group_reads=True)
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(control_token.token_path(tmp_path)).st_mode) == 0o640
