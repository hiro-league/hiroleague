"""A gateway that couldn't be ended isn't told as stopped, and a teardown with purge keeps its files (a fix)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from hiro_commons import process

from hirogateway import service
from hirogateway.constants import PID_FILENAME
from hirogateway.instance import GatewayInstanceError


@pytest.fixture
def instance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    entry = SimpleNamespace(name="home", path=str(tmp_path))
    monkeypatch.setattr(service, "resolve_instance", lambda name: (entry, None))
    monkeypatch.setattr(process, "kill_process", lambda pid, **_: False)
    process.write_pid(tmp_path, PID_FILENAME)
    return tmp_path


@pytest.mark.parametrize("exists", [None, True])  # it couldn't be checked; it couldn't be ended
def test_a_gateway_that_couldnt_be_stopped_is_said_so_and_kept(instance: Path, monkeypatch, exists) -> None:
    removed: list[str] = []
    monkeypatch.setattr(service, "remove_instance", lambda name, purge: removed.append(name))
    monkeypatch.setattr(process, "_pid_exists", lambda pid: exists)

    with pytest.raises(GatewayInstanceError, match="couldn't be stopped"):
        service.stop_instance("home")
    with pytest.raises(GatewayInstanceError, match="couldn't be stopped"):
        service.teardown_instance("home", purge=True)
    assert removed == [] and (instance / PID_FILENAME).exists()


def test_a_gateway_that_crashed_is_not_running(instance: Path, monkeypatch) -> None:
    monkeypatch.setattr(process, "_pid_exists", lambda pid: False)
    assert service.stop_instance("home").was_running is False
    assert not (instance / PID_FILENAME).exists()
