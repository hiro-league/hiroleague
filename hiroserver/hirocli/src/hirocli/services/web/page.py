"""A page as Hiro reads it: its title, the facts it states about itself and its main text (Hiro Harness, "The web").
Pure, and blocking (parsing a big page takes a moment): run it off the loop.

The facts are the ones a page writes for machines, whatever they are about: its JSON-LD first, then its meta tags,
then the values marked in its text (``itemprop``). They are given as the page names them ("aggregateRating.ratingValue:
8.4"), a bounded number of them, with no list of the sites or the subjects they come from.
"""

from __future__ import annotations

import json
import logging
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from bs4 import BeautifulSoup
from bs4.dammit import UnicodeDammit

from .fetch import Fetched
from .marks import one_line

# trafilatura's own lines name the page's address and hold its words, which no log keeps. Whether anything came out of the
# page is said here (``pages.py``).
logging.getLogger("trafilatura").setLevel(logging.CRITICAL)

# How much of a page Hiro reads
TEXT_CHARS = 12_000
TITLE_CHARS = 200
LINE_CHARS = 200  # what a page says of itself in one line, on a link's card
FACTS = 40
_FACT_CHARS = 200
# Under this, almost nothing came out: a page that writes itself with scripts, or one that shows a notice instead
LITTLE_CHARS = 200
# The parts of a page's own data that are about the site or its pictures, not about what the page is about
_NOT_ABOUT_IT = frozenset({"BreadcrumbList", "ImageObject", "SearchAction", "SiteNavigationElement", "WebSite",
                           "WPHeader", "WPFooter", "ListItem", "ReadAction"})
_META = ("article:", "book:", "event:", "music:", "og:description", "og:type", "place:", "product:", "video:")
_META_NAMES = ("author", "date", "description")
# Other people's words on the page, not a fact it states
_OTHERS_WORDS = frozenset({"comment", "review", "reviews"})
# What a page states for a shared link, each in the order it is taken
_TITLE_TAGS = ("og:title", "twitter:title")
_LINE_TAGS = ("og:description", "twitter:description")
_PICTURE_TAGS = ("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src")
_DEEP = 4  # a fact's place in the page's data: "offers.priceSpecification.price"
_OF_A_LIST = 5


@dataclass(frozen=True)
class Page:
    title: str
    text: str
    facts: tuple[str, ...] = field(default=())
    cut: bool = False

    @property
    def says_little(self) -> bool:
        return len(self.text) < LITTLE_CHARS

    @property
    def empty(self) -> bool:
        return not self.text and not self.facts


@dataclass(frozen=True)
class Shared:
    """What a page states about itself for where its link is shared; ``picture``: the picture's address."""

    title: str = ""
    line: str = ""
    picture: str = ""


def cut_text(text: str, cut: bool = False) -> tuple[str, bool]:
    """The text up to what Hiro reads of a page, ending at a whole word (never in the middle of an address), and
    whether any of it was left out."""
    text = text.strip()
    if len(text) <= TEXT_CHARS:
        return text, cut
    kept = text[: TEXT_CHARS + 1]
    end = max(kept.rfind(" "), kept.rfind("\n"))
    return kept[: end if end > 0 else TEXT_CHARS].rstrip(), True


def read(fetched: Fetched) -> Page:
    """The page, from what was fetched. Blocking."""
    written = _written(fetched)
    if fetched.kind.startswith("text/") and fetched.kind != "text/html":
        text, cut = cut_text(written, fetched.cut)
        return Page(title="", text=text, cut=cut)
    soup = BeautifulSoup(written, "lxml")
    text, cut = cut_text(_main_text(written, fetched.address), fetched.cut)
    return Page(title=_title(soup), text=text, facts=tuple(_facts(soup)), cut=cut)


def shared(fetched: Fetched) -> Shared:
    """What the page states for a shared link: its Open Graph tags, else the same ones named for X. A page that states
    some of it but no title gives the title it carries. Blocking."""
    if fetched.kind.startswith("text/") and fetched.kind != "text/html":
        return Shared()
    soup = BeautifulSoup(_written(fetched), "lxml")
    states: dict[str, str] = {}
    for meta in soup.find_all("meta"):
        name = str(meta.get("property") or meta.get("name") or "").strip().lower()
        value = str(meta.get("content") or "").strip()
        if value and name.startswith(("og:", "twitter:")):
            states.setdefault(name, value)
    title, line, picture = (next((states[n] for n in names if n in states), "")
                            for names in (_TITLE_TAGS, _LINE_TAGS, _PICTURE_TAGS))
    if not title and (line or picture):
        title = _title(soup)
    return Shared(title=one_line(title, TITLE_CHARS), line=one_line(line, LINE_CHARS), picture=picture)


def _written(fetched: Fetched) -> str:
    """The page's text as it was written, by the letters it says it uses."""
    return UnicodeDammit(fetched.body, known_definite_encodings=[fetched.charset] if fetched.charset else [],
                         is_html=fetched.kind.endswith(("html", "xml"))).unicode_markup or ""


def _main_text(html: str, address: str) -> str:
    """The page's main text with its links, without its menus and banners; "" when there is none."""
    with warnings.catch_warnings():
        # trafilatura's own downloader, which isn't used, warns on import that it has no SOCKS support
        warnings.simplefilter("ignore")
        import trafilatura

    return trafilatura.extract(html, url=address, output_format="markdown", include_links=True, include_tables=True,
                               include_comments=False, favor_recall=True) or ""


def _title(soup: BeautifulSoup) -> str:
    named = soup.find("meta", attrs={"property": "og:title"})
    title = str(named.get("content") or "") if named else ""
    if not title and soup.title:
        title = soup.title.get_text()
    return one_line(title, TITLE_CHARS)


def _facts(soup: BeautifulSoup) -> list[str]:
    seen: dict[str, None] = {}  # each fact once, in the order found
    for name, value in _all_facts(soup):
        said = one_line(value, _FACT_CHARS)
        if said and not said.lower().startswith(("http://", "https://", "//", "data:")):
            seen.setdefault(f"{one_line(name, 80)}: {said}")
        if len(seen) >= FACTS:
            break
    return list(seen)


def _all_facts(soup: BeautifulSoup) -> Iterator[tuple[str, str]]:
    in_data: set[tuple[str, str]] = set()
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.get_text(), strict=False)
        except (ValueError, RecursionError):  # the page wrote it wrong: its other facts still count
            continue
        for fact in _of_data(data):
            in_data.add((fact[0].rsplit(".", 1)[-1], one_line(fact[1], _FACT_CHARS)))
            yield fact
    for meta in soup.find_all("meta"):
        name = str(meta.get("property") or meta.get("name") or "").lower()
        if name in _META_NAMES or name.startswith(_META):
            yield name, str(meta.get("content") or "")
    for tag in soup.find_all(attrs={"itemprop": True}):
        if tag.find(attrs={"itemprop": True}) is None:  # the innermost: one that holds others repeats them
            name, value = str(tag["itemprop"]), str(tag.get("content") or tag.get("datetime") or tag.get_text())
            if (name, one_line(value, _FACT_CHARS)) not in in_data:  # else its data said the same already
                yield name, value


def _of_data(data: Any, place: str = "", deep: int = 0) -> Iterator[tuple[str, str]]:
    """The plain values in a page's data, each with its place in it."""
    if deep > _DEEP:
        return
    if isinstance(data, list):
        for item in data if not place else data[:_OF_A_LIST]:
            yield from _of_data(item, place, deep)
    elif isinstance(data, dict):
        kinds = data.get("@type")
        if _NOT_ABOUT_IT.intersection(kinds if isinstance(kinds, list) else [str(kinds)]):
            return
        if not place and isinstance(kinds, str):
            yield "type", kinds
        for key, value in data.items():
            if key == "@graph":
                yield from _of_data(value, "", deep + 1)
            elif not str(key).startswith("@") and key not in _OTHERS_WORDS:
                yield from _of_data(value, f"{place}.{key}" if place else str(key), deep + 1)
    elif isinstance(data, (str, int, float)) and not isinstance(data, bool) and len(str(data)) <= 1000:
        yield place, str(data)
