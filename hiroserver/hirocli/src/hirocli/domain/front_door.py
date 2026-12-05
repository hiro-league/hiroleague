"""The front door's whole configuration (docs/site-names-design.md): pure, built from the names the core serves.

The front door is Caddy, a service of its own set up by ``hiro service install`` (hirocli/front_door_setup.py). The
core never writes a Caddy file or runs a reload: at its start and on every change to a name it loads this whole
configuration through Caddy's admin API (runtime/site_names.py). Each load replaces everything Caddy has, its admin
listener included, so every load carries the same admin block: a load without one moves the API to Caddy's default
``localhost:2019`` (seen Nov 25, 2026), where another Caddy may listen.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .site_names import DEFAULT_DOMAIN, Site

# What `hiro service install` gives the core's service (HIRO_FRONT_DOOR): Caddy's admin address as Caddy writes it.
# A unix socket on every system, in a folder only Caddy's and the core's accounts open: a loopback port would be open
# to every program on the machine, which could point hiro.local at itself. Caddy takes a socket on Windows too, and
# the core reaches it there through runtime/unix_socket.py.
ENV_FRONT_DOOR = "HIRO_FRONT_DOOR"
_UNIX = "unix/"
# An absolute path: /run/... (Linux, Mac) or C:/... (Windows, written with forward slashes)
_ABSOLUTE = re.compile(r"^(/.|[A-Za-z]:/.)")


class FrontDoorAddressError(ValueError):
    """``HIRO_FRONT_DOOR`` isn't an address the core can reach Caddy's admin API on."""


@dataclass(frozen=True)
class AdminAddress:
    """Where Caddy's admin API listens: ``caddy`` as its admin block writes it, and ``socket`` the path the core
    connects to."""

    caddy: str
    socket: str


def parse_admin(text: str) -> AdminAddress:
    """``unix//run/hiro-caddy/admin.sock|0660`` or ``unix/C:/ProgramData/HiroLeague/caddy/run/admin.sock``; anything
    else raises FrontDoorAddressError."""
    value = (text or "").strip()
    if value.startswith(_UNIX):
        path = value[len(_UNIX):].split("|", 1)[0]
        if _ABSOLUTE.match(path):
            return AdminAddress(caddy=value, socket=path)
    raise FrontDoorAddressError(
        f"The front door's address “{text}” isn't a unix socket (unix//path, or unix/C:/path on Windows). "
        "Run `hiro service install` again."
    )


# The page for a name nobody serves (Caddy answered an empty 200 without one: phase 1, Nov 24, 2026).
_UNKNOWN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>No app here</title></head>
<body style="font-family: system-ui, sans-serif; max-width: 32rem; margin: 4rem auto; padding: 0 1rem">
<h1 style="font-size: 1.4rem">No app answers to this name</h1>
<p>This server runs Hiro League, but no app uses this name. The apps and their names are in
<a href="http://{domain}">Hiro League's admin</a>.</p>
</body></html>"""


def _proxy(upstream: str, indent: str) -> list[str]:
    return [
        f"{indent}reverse_proxy {upstream} {{",
        f"{indent}\tflush_interval -1 # pass live updates (SSE) through at once",
        f"{indent}}}",
    ]


def render(sites: list[Site], admin: AdminAddress, *, http_port: int = 80, bind: str = "",
           domain: str = DEFAULT_DOMAIN) -> str:
    """Caddy's whole configuration, as a Caddyfile: the admin block, one block per proxied name (an announced-only
    name has none), and the page for any other name. Names are sorted, so the same names give the same text (the
    core loads only what changed). ``http_port`` and ``bind`` change where it listens: port 80 on every address
    unless a test or an environment on the PC asks for another. ``domain`` is the core's: the page links its admin."""
    lines = [
        "# Loaded by Hiro League through Caddy's admin API (docs/site-names-design.md): the whole configuration, built",
        "# from the names the core serves. Change names with `hiro sites`; the core loads this again on each change.",
        "{",
        # Quoted: the Mac's socket is under "Application Support", and an unquoted space splits the address.
        f'\tadmin "{admin.caddy}"',
        "\tauto_https off",
    ]
    if http_port != 80:
        lines.append(f"\thttp_port {http_port}")
    if bind:
        lines.append(f"\tdefault_bind {bind}")
    lines.append("}")
    for s in sorted(sites, key=lambda s: s.name):
        if not s.upstream:
            continue
        lines += ["", f"http://{s.name} {{"]
        if s.paths:
            lines += [f"\t@paths path {' '.join(s.paths)}", "\thandle @paths {", *_proxy(s.upstream, "\t\t"), "\t}",
                      "\trespond 404"]
        else:
            lines += _proxy(s.upstream, "\t")
        lines.append("}")
    lines += [
        "",
        "# Any other name.",
        "http:// {",
        '\theader Content-Type "text/html; charset=utf-8"',
        "\trespond <<PAGE",
        *[f"\t\t{line}" for line in _UNKNOWN_PAGE.format(domain=domain).splitlines()],
        "\t\tPAGE 404",
        "}",
    ]
    return "\n".join(lines) + "\n"


def initial_config(admin: AdminAddress) -> str:
    """What Caddy starts with before the core's first load (and after a lost autosave): the admin API only, so it
    binds no port 80 until the core says what to serve. JSON, Caddy's own format (no adapter needed)."""
    return json.dumps({"admin": {"listen": admin.caddy}}, indent=2) + "\n"
