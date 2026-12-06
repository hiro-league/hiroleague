"""An app can't take a name that belongs to the house (Ground B): a known house name, this machine's own name, or a name
another device on the network answers to; and avahi never takes such a name later, when that device is off."""

from __future__ import annotations

import asyncio
import socket

import pytest

from hirocli.domain.site_names import SiteNameError, check_house_name
from hirocli.runtime import site_names


def test_homeassistant_and_the_machines_own_name_are_the_houses() -> None:
    with pytest.raises(SiteNameError, match="device's name"):
        check_house_name("homeassistant.local", "simone")
    with pytest.raises(SiteNameError, match="this machine's own"):
        check_house_name("ai-simone.local", "AI-SIMONE")
    check_house_name("mozakra.local", "simone")  # one word, free: an app's (StudyHiro)
    check_house_name("homeassistant.hiro.local", "simone")  # a subdomain of the core's: the core's to give


def test_a_name_another_device_answers_to_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def answers(name, port, family):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.11", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", answers)
    assert asyncio.run(site_names.another_device("printer.local", {"192.168.1.10"})) == "192.168.1.11"
    assert asyncio.run(site_names.another_device("printer.local", {"192.168.1.11"})) == ""  # ours: announced here
    assert asyncio.run(site_names.another_device("reports.hiro.local", set())) == ""  # the core's subdomain: no look


def test_a_name_nobody_answers_to_is_free(monkeypatch: pytest.MonkeyPatch) -> None:
    def nobody(name, port, family):
        raise socket.gaierror(socket.EAI_NONAME, "not known")

    monkeypatch.setattr(socket, "getaddrinfo", nobody)
    assert asyncio.run(site_names.another_device("free.local", set())) == ""


def test_avahi_never_takes_a_name_another_device_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.runtime import name_publisher

    class Ended:
        returncode = 255

        async def communicate(self):
            return b"", b"Failed to add address: Local name collision"

    runs: list[str] = []

    async def start(*cmd, **kw):
        runs.append(cmd[3])
        return Ended()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    publisher = name_publisher.AvahiPublisher.__new__(name_publisher.AvahiPublisher)
    publisher.ip = "192.168.1.10"
    asyncio.run(asyncio.wait_for(publisher._publish("printer.local"), timeout=2))  # ends: no restart loop
    assert runs == ["printer.local"]
