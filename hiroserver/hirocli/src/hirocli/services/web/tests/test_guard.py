"""Nothing inside the home is reached: by number, by name, through a redirect, or written another way."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from types import SimpleNamespace

import psutil
import pytest

from hirocli.services.web import guard


@pytest.mark.parametrize("ip", [
    "192.168.1.10", "10.0.0.1", "172.16.0.1", "127.0.0.1", "0.0.0.0", "169.254.169.254", "100.64.0.1", "224.0.0.1",
    "255.255.255.255", "::1", "::", "fe80::1", "fc00::1", "fd12::1", "ff02::1", "::ffff:192.168.1.10",
    "::ffff:127.0.0.1", "64:ff9b::c0a8:10a", "2002:c0a8:10a::1", "192.0.2.1", "2001:db8::1",
])
def test_an_address_of_the_home_or_kept_aside_is_not_public(ip: str) -> None:
    assert not guard.is_public(ipaddress.ip_address(ip))


@pytest.mark.parametrize("ip", ["93.184.215.14", "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_an_address_of_the_internet_is_public(ip: str) -> None:
    assert guard.is_public(ipaddress.ip_address(ip))


def _leads(monkeypatch: pytest.MonkeyPatch, *ips: str) -> None:
    async def look_up(_host: str, _port: int) -> list[guard.Ip]:
        return [ipaddress.ip_address(ip) for ip in ips]

    monkeypatch.setattr(guard, "look_up", look_up)


def test_a_name_that_leads_inside_the_home_is_refused_even_beside_a_public_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(guard, "own_networks", lambda: [])
    for ips in (("192.168.1.10",), ("93.184.215.14", "192.168.1.10"), ()):
        _leads(monkeypatch, *ips)
        with pytest.raises(guard.InsideHome):
            asyncio.run(guard.reachable("some.name", 443))


def test_a_public_name_gives_the_address_to_connect_to_ipv4_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "own_networks", lambda: [])
    _leads(monkeypatch, "2606:4700:4700::1111", "93.184.215.14")
    assert str(asyncio.run(guard.reachable("some.name", 443))) == "93.184.215.14"


def test_the_homes_own_public_network_counts_as_the_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {"eth0": [
        SimpleNamespace(family=socket.AF_INET, address="192.168.1.10", netmask="255.255.255.0"),
        SimpleNamespace(family=socket.AF_INET6, address="2606:4700:aa:bb::5%eth0", netmask=None),
        SimpleNamespace(family=-1, address="AA-BB-CC", netmask=None),
    ]})
    _leads(monkeypatch, "2606:4700:aa:bb::77")  # another device of the home, by its public IPv6 address
    with pytest.raises(guard.InsideHome):
        asyncio.run(guard.reachable("camera.name", 80))
    _leads(monkeypatch, "2606:4700:aa:cc::77")
    assert asyncio.run(guard.reachable("elsewhere.name", 80)).version == 6


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_this_computer_by_its_own_look_up_is_refused(host: str) -> None:
    with pytest.raises(guard.InsideHome):
        asyncio.run(guard.reachable(host, 80))
