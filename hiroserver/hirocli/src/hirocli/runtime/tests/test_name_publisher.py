"""Windows' and the Mac's name publisher: python-zeroconf is imported off the event loop.

The real python-zeroconf would announce on the LAN, so a small stand-in module takes its place."""

from __future__ import annotations

import asyncio
import logging
import threading
from types import SimpleNamespace
from typing import Any

import pytest

from hirocli.runtime import name_publisher
from hirocli.runtime.name_publisher import ZeroconfPublisher


class _NonUnique(Exception):
    pass


class _AsyncZeroconf:
    def __init__(self, interfaces: list[str], ip_version: str) -> None:
        self.interfaces = interfaces
        self.registered: list[dict[str, Any]] = []

    async def async_register_service(self, info: dict[str, Any]) -> Any:
        self.registered.append(info)
        return asyncio.sleep(0)  # zeroconf answers with a task that ends once the name is announced


def _stand_in(imported_on: list[int]) -> Any:
    def import_zeroconf() -> Any:
        imported_on.append(threading.get_ident())
        return SimpleNamespace(
            ServiceInfo=lambda *args, **kw: {"args": args, **kw},
            IPVersion=SimpleNamespace(V4Only="v4"),
            NonUniqueNameException=_NonUnique,
            asyncio=SimpleNamespace(AsyncZeroconf=_AsyncZeroconf),
        )

    return import_zeroconf


@pytest.mark.asyncio
async def test_zeroconf_is_imported_once_off_the_loop_at_the_first_announce(monkeypatch) -> None:
    imported_on: list[int] = []
    monkeypatch.setattr(name_publisher, "_import_zeroconf", _stand_in(imported_on))
    publisher = ZeroconfPublisher("192.168.1.10")
    assert imported_on == []  # made on the loop: imports nothing
    await publisher.sync({"hiro.local"})
    await publisher.sync({"hiro.local", "gate.hiro.local"})
    assert len(imported_on) == 1
    assert imported_on[0] != threading.get_ident()
    assert publisher.announced == {"hiro.local", "gate.hiro.local"}
    assert publisher._zc.interfaces == ["192.168.1.10"]


@pytest.mark.asyncio
async def test_without_zeroconf_names_arent_announced_and_it_is_said(monkeypatch, caplog) -> None:
    def missing() -> Any:
        raise ImportError("No module named 'zeroconf'")

    monkeypatch.setattr(name_publisher, "_import_zeroconf", missing)
    caplog.set_level(logging.WARNING, logger="SITE_NAMES")
    publisher = ZeroconfPublisher("192.168.1.10")
    await publisher.sync({"hiro.local"})
    assert publisher.announced == set()
    assert "python-zeroconf isn't installed" in publisher.note
    assert any(r.levelno == logging.WARNING and "python-zeroconf isn't installed" in r.getMessage()
               for r in caplog.records)
