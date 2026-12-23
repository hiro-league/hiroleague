"""Whether an address may be reached: nothing inside the home (Hiro Harness, "The web").

A page Hiro opens is asked by the core, which sits inside the home: without this, a page could send Hiro to the
router, a camera or Home Assistant. The host's name is looked up, and every address it leads to must be a public one
(:func:`is_public`); the caller then connects to the address checked, never by looking the name up again, which could
answer otherwise the second time. Each redirect is checked the same way (``fetch.py``).

The networks this machine is on count as the home too: a home's IPv6 addresses are public ones. Known limit: the
home's own public IPv4 address, which the router holds, isn't known here.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket

import psutil

Ip = ipaddress.IPv4Address | ipaddress.IPv6Address
Network = ipaddress.IPv4Network | ipaddress.IPv6Network

# IPv6 addresses that carry an IPv4 one inside (NAT64): the one inside decides
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
# A home's IPv6 network, where the system doesn't say its size
_HOME_V6 = 64


class InsideHome(Exception):
    """The address leads inside the home, or nowhere public: it is never reached."""


def _inner(ip: Ip) -> list[Ip]:
    """The IPv4 addresses an IPv6 one carries."""
    if not isinstance(ip, ipaddress.IPv6Address):
        return []
    found: list[Ip | None] = [ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())]
    if ip in _NAT64:
        found.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return [i for i in found if i is not None]


def is_public(ip: Ip) -> bool:
    """Whether an address is one of the internet's: not private, this machine's, a link's, shared, a group's or kept
    aside; and so for any address it carries inside."""
    inner = _inner(ip)
    if inner:
        return all(is_public(i) for i in inner)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback
                                 or ip.is_link_local or ip.is_private)


def own_networks() -> list[Network]:
    """The public networks this machine is on: its home's IPv6, or a public IPv4 of its own."""
    out: list[Network] = []
    for addresses in psutil.net_if_addrs().values():
        for a in addresses:
            if a.family not in (socket.AF_INET, socket.AF_INET6):
                continue
            try:
                ip = ipaddress.ip_address(a.address.split("%")[0])
                size = _HOME_V6 if ip.version == 6 else (a.netmask or "32")
                network = ipaddress.ip_network(f"{ip}/{size}", strict=False)
            except ValueError:  # an address the system writes its own way: it is no public one
                continue
            if is_public(ip):
                out.append(network)
    return out


async def look_up(host: str, port: int) -> list[Ip]:
    """Every address ``host`` leads to (a number leads to itself). OSError when the name leads nowhere."""
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(ipaddress.ip_address(str(f[4][0]).split("%")[0]) for f in found))


async def reachable(host: str, port: int) -> Ip:
    """The public address to connect to for ``host``; :class:`InsideHome` when any address it leads to isn't one."""
    found = await look_up(host, port)
    if not found or not all(is_public(ip) for ip in found):
        raise InsideHome
    home = await asyncio.to_thread(own_networks)
    if any(ip in network for ip in found for network in home):
        raise InsideHome
    # IPv4 first: a machine with no IPv6 of its own can't reach the others
    return min(found, key=lambda ip: ip.version)
