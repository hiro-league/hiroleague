"""The core's open-files limit at start (Ground B, phase 14): a Mac's 256 ran out under load."""

from __future__ import annotations

import logging
import sys
from types import SimpleNamespace

import pytest

from hiro_commons import open_files
from hiro_commons.open_files import raise_open_files_limit

INFINITY = -1


class _Resource:
    """The system's limits: ``refuses_above`` stands for what the system allows a process."""

    RLIMIT_NOFILE = 7
    RLIM_INFINITY = INFINITY

    def __init__(self, soft: int, hard: int, refuses_above: int | None = None) -> None:
        self.limits = (soft, hard)
        self.refuses_above = refuses_above

    def getrlimit(self, _which: int) -> tuple[int, int]:
        return self.limits

    def setrlimit(self, _which: int, limits: tuple[int, int]) -> None:
        if self.refuses_above is not None and limits[0] > self.refuses_above:
            raise ValueError("not allowed to raise maximum limit")
        self.limits = limits


@pytest.fixture
def system(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    holder = SimpleNamespace(resource=None)

    def use(resource: _Resource) -> _Resource:
        monkeypatch.setitem(sys.modules, "resource", resource)
        monkeypatch.setattr(open_files.sys, "platform", "darwin")
        holder.resource = resource
        return resource

    holder.use = use
    return holder


def test_a_macs_256_is_raised_within_an_unlimited_hard_limit(system: SimpleNamespace) -> None:
    resource = system.use(_Resource(256, INFINITY))
    assert raise_open_files_limit() == (256, open_files.WANTED)
    assert resource.limits == (open_files.WANTED, INFINITY)


def test_the_hard_limit_caps_it(system: SimpleNamespace) -> None:
    resource = system.use(_Resource(1024, 4096))
    assert raise_open_files_limit() == (1024, 4096)
    assert resource.limits == (4096, 4096)


def test_a_system_that_allows_less_gets_the_most_it_allows(system: SimpleNamespace) -> None:
    system.use(_Resource(256, INFINITY, refuses_above=5000))
    assert raise_open_files_limit() == (256, 4096)


def test_a_higher_limit_is_never_lowered(system: SimpleNamespace) -> None:
    resource = system.use(_Resource(65536, INFINITY))
    assert raise_open_files_limit() == (65536, 65536)
    assert resource.limits == (65536, INFINITY)


def test_a_limit_that_cant_be_raised_is_a_warning(system: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="hiro.open_files")
    system.use(_Resource(256, INFINITY, refuses_above=256))
    assert raise_open_files_limit() == (256, 256)
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "the limit stays at 256" in warning.getMessage()


def test_windows_has_no_such_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(open_files.sys, "platform", "win32")
    assert raise_open_files_limit() is None
