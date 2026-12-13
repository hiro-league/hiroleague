"""A domain event with no loop to run on: quiet in a process that never had one (a command), a warning once the
server's loop is gone."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from hirocli.domain.events import DomainEvent, DomainEventBus, DomainEventType


def _event() -> DomainEvent:
    return DomainEvent(type=DomainEventType.PROVIDERS_CHANGED, workspace_path=Path("ws"), payload={})


def _drops(caplog: pytest.LogCaptureFixture) -> list[int]:
    return [r.levelno for r in caplog.records if "Domain event dropped" in r.getMessage()]


def test_a_command_with_no_server_loop_drops_it_quietly(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="DOMAIN.BUS")
    DomainEventBus().publish(_event())
    assert _drops(caplog) == [logging.DEBUG]


def test_after_the_server_loop_is_gone_a_drop_is_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="DOMAIN.BUS")
    bus = DomainEventBus()
    loop = asyncio.new_event_loop()
    try:
        bus.attach_loop(loop)
        bus.detach_loop()
        bus.publish(_event())
    finally:
        loop.close()
    assert _drops(caplog) == [logging.WARNING]
