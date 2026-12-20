"""`hiro start` in the background waits for the server itself, for as long as its process lives."""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

import pytest

from hirocli.tools import server_control


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_slow_start_is_waited_for(tmp_path: Path) -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    opens = threading.Timer(0.8, server.listen)
    opens.start()
    began = time.monotonic()
    try:
        server_control.wait_until_up(server.getsockname()[1], os.getpid(), tmp_path / "stderr.log")
        assert time.monotonic() - began >= 0.5
    finally:
        opens.join()
        server.close()


def test_a_server_that_ends_while_it_starts_fails_at_once_with_what_it_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "stderr.log").write_text("ImportError: DLL load failed\n", encoding="utf-8")
    monkeypatch.setattr(server_control, "is_running", lambda pid: False)
    with pytest.raises(RuntimeError, match="ended while it was starting") as failed:
        server_control.wait_until_up(_closed_port(), 4242, tmp_path / "stderr.log")
    assert "DLL load failed" in str(failed.value)


def test_one_still_starting_past_the_limit_is_left_to_go_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING"):
        server_control.wait_until_up(_closed_port(), os.getpid(), tmp_path / "stderr.log", timeout=0)
    assert any("isn't answering" in r.getMessage() and r.levelname == "WARNING" for r in caplog.records)
