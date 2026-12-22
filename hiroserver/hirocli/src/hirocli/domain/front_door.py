"""The front door's whole configuration (docs/site-names-design.md): pure, built from the names the core serves.

The front door is Caddy, a service of its own set up by ``hiro service install`` (hirocli/front_door_setup.py). The
core never writes a Caddy file or runs a reload: at its start and on every change to a name it loads this whole
configuration through Caddy's admin API (runtime/site_names.py). Each load replaces everything Caddy has, its admin
listener included, so every load carries the same admin block: a load without one moves the API to Caddy's default
``localhost:2019`` (seen Nov 25, 2026), where another Caddy may listen.

**Https** (the Https for the house names design) is a second port beside http, with the certificates the core signs
(domain/https_certificates.py) handed over inside this configuration. By http, every name answers the same whether
https is on, off or absent.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from typing import Any

from hiro_channel_sdk.constants import CORE_EXTENSIONS_PATH

from .https_certificates import NamePair
from .site_names import DEFAULT_DOMAIN, Site, is_address

# What `hiro service install` gives the core's service (HIRO_FRONT_DOOR): Caddy's admin address as Caddy writes it.
# A unix socket on every system, in a folder only Caddy's and the core's accounts open: a loopback port would be open
# to every program on the machine, which could point hiro.local at itself. Caddy takes a socket on Windows too, and
# the core reaches it there through runtime/unix_socket.py.
ENV_FRONT_DOOR = "HIRO_FRONT_DOOR"
# Set beside it on Windows by an install that opened the firewall for https (TCP 443): without it, that port is closed
# to the house, and only the install, as an administrator, may open it.
ENV_FRONT_DOOR_HTTPS = "HIRO_FRONT_DOOR_HTTPS"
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


# The page at the name of an app the owner switched off (Caddy answers an empty 502 when nothing listens).
_OFF_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} is off</title></head>
<body style="font-family: system-ui, sans-serif; max-width: 32rem; margin: 4rem auto; padding: 0 1rem">
<h1 style="font-size: 1.4rem">{title} is off</h1>
<p>It is switched off in <a href="http://{domain}{page}">Hiro League's Extensions</a>.</p>
</body></html>"""


_HTML = "text/html; charset=utf-8"


@dataclass(frozen=True)
class Https:
    """How https is served: each name's certificate, and whether https opens the sites (``on``) or sends on to http
    (off, the certificate kept). No ``Https`` at all: nothing listens for it."""

    on: bool
    pairs: tuple[NamePair, ...]
    port: int = 443


def https_names(sites: list[Site]) -> list[str]:
    """The names that can open at https: those the front door itself serves. A name only announced is another
    program's, and no certificate covers the machine's address."""
    return sorted(s.name for s in sites if s.upstream and not is_address(s.name))


def _proxy(upstream: str) -> dict[str, Any]:
    # flush_interval -1: live updates (SSE) pass through at once
    return {"handler": "reverse_proxy", "flush_interval": -1, "upstreams": [{"dial": upstream}]}


def _plain(text: str) -> str:
    """An app's own words inside a page Caddy serves: no HTML, and no ``{...}``, which Caddy fills in itself (an app
    named ``{env.X}`` would show the front door's environment)."""
    return html.escape(text).replace("{", "&#123;").replace("}", "&#125;")


def _site_route(site: Site, domain: str) -> dict[str, Any]:
    """One name's route, the same by http and by https: every path, or only the site's own (the rest answers 404); or
    the page that says its app is switched off."""
    if site.switched_off:
        page = _OFF_PAGE.format(title=_plain(site.switched_off), domain=domain, page=CORE_EXTENSIONS_PATH)
        return {"match": [{"host": [site.name]}], "terminal": True, "handle": [
            {"handler": "static_response", "status_code": 503, "body": page,
             "headers": {"Content-Type": [_HTML], "Cache-Control": ["no-store"]}}]}
    inner: list[dict[str, Any]] = [{"handle": [_proxy(site.upstream)]}]
    if site.paths:
        inner = [{"match": [{"path": list(site.paths)}], "handle": inner[0]["handle"], "terminal": True},
                 {"handle": [{"handler": "static_response", "status_code": 404}]}]
    return {"match": [{"host": [site.name]}], "handle": [{"handler": "subroute", "routes": inner}], "terminal": True}


def _unknown_route(domain: str) -> dict[str, Any]:
    return {"handle": [{"handler": "static_response", "status_code": 404, "headers": {"Content-Type": [_HTML]},
                        "body": _UNKNOWN_PAGE.format(domain=domain)}]}


def _to_http_route(http_port: int) -> dict[str, Any]:
    """Https while it is off: on to the same page at http. Temporary (307), so no browser remembers it and saved
    https links open at https again once it is back on."""
    port = "" if http_port == 80 else f":{http_port}"
    return {"handle": [{"handler": "static_response", "status_code": 307,
                        "headers": {"Location": [f"http://{{http.request.host}}{port}{{http.request.uri}}"]}}]}


def render(sites: list[Site], admin: AdminAddress, *, http_port: int = 80, bind: str = "",
           domain: str = DEFAULT_DOMAIN, https: Https | None = None) -> str:
    """Caddy's whole configuration, in its own JSON (a Caddyfile can't take a certificate as text): the admin block,
    one route per proxied name (an announced-only name has none), and the page for any other name; with ``https``, the
    second port too, with each name's certificate. Names are sorted, so the same names give the same text (the core
    loads only what changed). ``http_port`` and ``bind`` change where it listens: port 80 on every address unless a
    test or an environment on the PC asks for another. ``domain`` is the core's: the page links its admin.

    Caddy's automatic https is off everywhere: it makes no certificate, redirects nobody and adds nothing to this
    machine's trusted list. Nothing here sends Strict-Transport-Security: no browser is told to remember https."""
    proxied = [s for s in sorted(sites, key=lambda s: s.name) if s.upstream]
    servers: dict[str, Any] = {
        "http": {
            "listen": [f"{bind}:{http_port}"],
            "automatic_https": {"disable": True},
            "routes": [*(_site_route(s, domain) for s in proxied), _unknown_route(domain)],
        },
    }
    apps: dict[str, Any] = {"http": {"servers": servers}}
    if https is not None:
        with_https = set(https_names(sites))
        routes = ([*(_site_route(s, domain) for s in proxied if s.name in with_https), _unknown_route(domain)] if https.on
                  else [_to_http_route(http_port)])
        servers["https"] = {
            "listen": [f"{bind}:{https.port}"],
            "automatic_https": {"disable": True},
            "protocols": ["h1", "h2"],  # no HTTP/3: one firewall rule (TCP) opens https
            "tls_connection_policies": [{}],
            "routes": routes,
        }
        apps["tls"] = {"certificates": {"load_pem": [
            {"certificate": p.certificate, "key": p.key} for p in https.pairs]}}
        if http_port != 80:
            apps["http"]["http_port"] = http_port
    return json.dumps({"admin": {"listen": admin.caddy}, "apps": apps}, indent=1) + "\n"


def initial_config(admin: AdminAddress) -> str:
    """What Caddy starts with before the core's first load (and after a lost autosave): the admin API only, so it
    binds no port 80 until the core says what to serve. JSON, Caddy's own format (no adapter needed)."""
    return json.dumps({"admin": {"listen": admin.caddy}}, indent=2) + "\n"
