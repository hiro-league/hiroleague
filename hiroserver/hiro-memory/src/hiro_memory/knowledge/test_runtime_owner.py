"""An ingest job's owner (runtime_owner.py) is checked without signalling it.

Before: ``os.kill(pid, 0)`` checked the owner; on Windows signal 0 is CTRL_C_EVENT, so the check sent a Ctrl-C to the
owner's console.
"""

from __future__ import annotations

import os
import socket
import sys

import pytest

from hiro_memory.knowledge import runtime_owner


def test_the_owner_check_sends_no_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows the check never calls ``os.kill`` (signal 0 is CTRL_C_EVENT there). Elsewhere ``os.kill(pid, 0)`` is
    the standard liveness check and sends nothing: only signal 0 is allowed. A fix (the lab, Ground B): the test
    refused any ``os.kill`` on every system, and failed on the Macs, where the check rightly uses signal 0."""
    real_kill = os.kill
    sent: list[int] = []

    def kill(pid: int, sig: int) -> None:
        sent.append(sig)
        if sys.platform == "win32" or sig != 0:
            raise AssertionError(f"the owner check signalled a process (signal {sig})")
        real_kill(pid, sig)

    monkeypatch.setattr(os, "kill", kill)
    assert runtime_owner.is_owner_token_alive(runtime_owner.current_owner_token())
    assert all(sig == 0 for sig in sent) and (sys.platform != "win32" or not sent)


def test_an_owner_that_is_gone_or_elsewhere_is_not_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_owner, "is_running", lambda pid: False)
    assert not runtime_owner.is_owner_token_alive(f"{socket.gethostname()}:123:boot")
    assert not runtime_owner.is_owner_token_alive(f"{socket.gethostname()}:not-a-pid:boot")
    assert not runtime_owner.is_owner_token_alive("another-host:1:boot")
    assert not runtime_owner.is_owner_token_alive(None)
