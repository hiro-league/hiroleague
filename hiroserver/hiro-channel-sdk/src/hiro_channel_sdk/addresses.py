"""An address for a person's browser, at http or at https as the page it is for was opened (the https design, §8 "How
a link is written"). The core, the backend kit and an app with a link of its own all ask here, so there is one rule:

- the front door says how a request came, in ``X-Forwarded-Proto``; it is believed from this machine alone, and with
  no word from it the request came by http;
- a request that came by https gets a house name (``http://home.hiro.local``) at https; every other address stays as
  it is: one with a port or a number, Home Assistant's, one outside ``.local`` (Hiro's certificate covers none of them);
- nobody is moved to https: a request by http, or no request at all (a link in a message), changes nothing.

A request is anything shaped like Starlette's (its ASGI ``scope``, ``client``, ``headers``): the SDK needs no web server.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

THIS_MACHINE = ("127.0.0.1", "::1")


def over_https(request: Any | None) -> bool:
    """Whether the browser opened this at https. Uvicorn reads the front door's header itself and then says the
    browser's address as the client, so its word (the scheme) counts; the header is read here for a server that
    doesn't."""
    if request is None:
        return False
    if request.scope.get("scheme") == "https":
        return True
    peer = request.client.host if request.client else ""
    said = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return peer in THIS_MACHINE and said == "https"


def at_https(url: str) -> str:
    """The same address at https, when it is a house name the front door can serve there; else as it is. Pure."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return url
    if parts.scheme != "http" or port is not None or parts.username or not (parts.hostname or "").endswith(".local"):
        return url
    return parts._replace(scheme="https").geturl()


def same_way(url: str, request: Any | None) -> str:
    """``url`` as a link on the page this request is for: at https when that page was opened at https."""
    return at_https(url) if over_https(request) else url
