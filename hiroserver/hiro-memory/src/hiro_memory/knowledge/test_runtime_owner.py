"""An ingest job's owner (runtime_owner.py) is checked without signalling it.

Before: ``os.kill(pid, 0)`` checked the owner; on Windows signal 0 is CTRL_C_EVENT, so the check sent a Ctrl-C to the
owner's console.
"""

from __future__ import annotations

import os
import socket

import pytest

from hiro_memory.knowledge import runtime_owner


def test_the_owner_check_sends_no_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_signals(*_a: object) -> None:
        raise AssertionError("the owner check signalled a process")

    monkeypatch.setattr(os, "kill", no_signals)
    assert runtime_owner.is_owner_token_alive(runtime_owner.current_owner_token())


def test_an_owner_that_is_gone_or_elsewhere_is_not_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_owner, "is_running", lambda pid: False)
    assert not runtime_owner.is_owner_token_alive(f"{socket.gethostname()}:123:boot")
    assert not runtime_owner.is_owner_token_alive(f"{socket.gethostname()}:not-a-pid:boot")
    assert not runtime_owner.is_owner_token_alive("another-host:1:boot")
    assert not runtime_owner.is_owner_token_alive(None)
