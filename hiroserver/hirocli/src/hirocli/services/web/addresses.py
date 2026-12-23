"""A web address in one form, and the addresses a text holds. Pure.

Hiro opens an address only when it stands in the chat exactly as asked (``shown.py``): the one form takes out what
doesn't change where an address leads (the case of the host, a default port, a fragment, how a letter is encoded),
and nothing else, so an address with one word added to it is another address.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import quote, urlsplit

# Characters that stay as they are in a path or a query; "%" too, so what is already encoded isn't encoded twice
_PATH = "/%:@!$&'()*+,;=~-._"
_QUERY = _PATH + "?[]|"
_DEFAULT_PORTS = {"http": 80, "https": 443}
_LONGEST = 2048

# An address as people and pages write one: with its scheme, or bare ("bbc.com/news", "192.168.1.1")
_WRITTEN = re.compile(
    r"https?://[^\s<>\"]+"
    r"|(?<![\w@./-])(?:(?:[\w-]+\.)+[^\W\d_]{2,}|\d{1,3}(?:\.\d{1,3}){3})(?![\w@])(?::\d+)?(?:[/?#][^\s<>\"]*)?",
    re.IGNORECASE,
)
# What a sentence puts after an address, never the address's own last letter for sure: both readings are kept
_AFTER = ".,;:!?)]}'*_>»”’…،؛؟。"


def one_form(address: str) -> str | None:
    """The address in its one form; None when it isn't a web address (another scheme, a user name in it, a host or a
    port that can't be). One written without a scheme reads as https."""
    text = (address or "").strip()
    if not text or len(text) > _LONGEST or "\\" in text or any(c.isspace() or ord(c) < 32 for c in text):
        return None
    if "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        port = parts.port
        host = (parts.hostname or "").rstrip(".")
        if not host.isascii():
            host = host.encode("idna").decode("ascii")
    except (ValueError, UnicodeError):  # a port that is no number, a bracket left open, a name IDNA refuses
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not host or "%" in host or parts.username is not None:
        return None
    where = f"[{host}]" if ":" in host else host.lower()
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        where = f"{where}:{port}"
    query = f"?{quote(parts.query, safe=_QUERY)}" if parts.query else ""
    return f"{scheme}://{where}{quote(parts.path, safe=_PATH) or '/'}{query}"


def same_page(one: str, other: str) -> bool:
    """Whether two addresses (in their one form) are one page written two ways: its scheme, a "www." or a last slash
    may differ, nothing else."""
    a, b = urlsplit(one), urlsplit(other)
    return (a.netloc.removeprefix("www."), a.path.rstrip("/"), a.query) == (
        b.netloc.removeprefix("www."), b.path.rstrip("/"), b.query)


def host_of(address: str) -> str:
    return urlsplit(address).hostname or ""


def names_a_page(address: str) -> bool:
    """Whether an address says more than a site: a path or a query (which can hold a private link's key)."""
    parts = urlsplit(address)
    return bool(parts.query) or parts.path not in ("", "/")


def spans(text: str) -> Iterator[tuple[str, frozenset[str]]]:
    """Each address as it stands in ``text``, with every form it can be read as: with or without the punctuation after
    it, and either scheme when it was written bare."""
    for found in _WRITTEN.finditer(text or ""):
        written = raw = found.group(0)
        forms: set[str] = set()
        while raw:
            # A bracket closed and never opened is the sentence's, or a markdown link's: "[more](https://bbc.com/a)"
            if not (raw[-1] == ")" and raw.count(")") > raw.count("(")):
                for reading in ([raw] if "://" in raw else [f"https://{raw}", f"http://{raw}"]):
                    form = one_form(reading)
                    if form is not None:
                        forms.add(form)
            if raw[-1] not in _AFTER or (raw[-1] == ")" and raw.count(")") == raw.count("(")):
                break
            raw = raw[:-1]
        if forms:
            yield written, frozenset(forms)


def written_in(text: str) -> set[str]:
    """Every address ``text`` holds, in the one form."""
    return {form for _, forms in spans(text) for form in forms}
