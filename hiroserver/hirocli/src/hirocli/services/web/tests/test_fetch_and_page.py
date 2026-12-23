"""The core reads a page itself: through the guard at every hop, within its limits, and what comes out of it."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest

from hirocli.services.web import fetch, guard, page
from hirocli.services.web.fetch import Fetched, NotRead
from hirocli.services.web.tests.conftest import Web

TEXT = "The mountain rises above the valley, and its summit is covered in snow for the whole of the year. " * 6
HTML = f"<html><head><title>A mountain</title></head><body><article><h1>A mountain</h1><p>{TEXT}</p></article></body></html>"


def _fetch(address: str) -> Fetched:
    return asyncio.run(fetch.fetch(address))


def _read(html: str) -> page.Page:
    return page.read(Fetched("https://a.example/x", "text/html", "utf-8", html.encode(), cut=False))


def test_a_page_is_fetched_by_the_address_checked_with_nothing_of_the_persons(web: Web) -> None:
    web.page("/x?q=1", HTML)
    got = _fetch("https://a.example/x?q=1")
    assert got.body == HTML.encode() and not got.cut and got.kind == "text/html"
    assert web.asked == [("a.example", "/x?q=1")]
    assert set(web.headers[0]) <= {"host", "user-agent", "accept", "accept-encoding", "connection"}


def test_a_redirect_to_a_public_page_is_followed(web: Web) -> None:
    web.redirect("/old", "https://b.example/new")
    web.page("/new", HTML)
    assert _fetch("https://a.example/old").address == "https://b.example/new"


@pytest.mark.parametrize("to", [
    "http://192.168.1.10/", "http://127.0.0.1:7900/", "http://[::1]/", "http://camera.example/snap", "//10.0.0.1/x",
])
def test_a_redirect_inside_the_home_is_refused_and_never_asked(web: Web, to: str) -> None:
    web.leads["camera.example"] = ["192.168.1.20"]
    web.redirect("/x", to)
    with pytest.raises(guard.InsideHome):
        _fetch("https://a.example/x")
    assert web.asked == [("a.example", "/x")]


def test_a_redirect_to_something_else_than_the_web_or_without_end_is_not_read(web: Web) -> None:
    web.redirect("/file", "file:///etc/passwd")
    web.redirect("/round", "/round")
    for path in ("/file", "/round"):
        with pytest.raises(NotRead):
            _fetch(f"https://a.example{path}")
    assert len(web.asked) == 1 + fetch.REDIRECTS + 1


def test_an_answer_that_is_no_page_is_not_read(web: Web) -> None:
    web.page("/pic", "x", kind="image/png")
    web.page("/no", "x", status=403)
    for path, why in (("/pic", "image/png"), ("/no", "403"), ("/missing", "404")):
        with pytest.raises(NotRead) as refused:
            _fetch(f"https://a.example{path}")
        assert why in refused.value.why and "a.example" not in refused.value.why


def test_a_big_page_and_one_that_unpacks_to_a_big_one_stop_at_the_limit(web: Web) -> None:
    ten_kb = replace(fetch.PAGE, size_limit=10_000)
    web.page("/big", "a" * 50_000)
    web.packed("/packed", b"b" * 5_000_000)
    for path in ("/big", "/packed"):
        got = asyncio.run(fetch.fetch(f"https://a.example{path}", ten_kb))
        assert got.cut and len(got.body) == 10_000


def test_a_page_that_takes_too_long_is_not_read(web: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(_host: str, _port: int) -> guard.Ip:
        await asyncio.sleep(5)
        raise AssertionError("not reached")

    monkeypatch.setattr(guard, "reachable", slow)
    monkeypatch.setattr(fetch, "TIME_LIMIT_S", 0.05)
    with pytest.raises(NotRead, match="no whole page"):
        _fetch("https://a.example/x")


def test_a_page_gives_its_title_its_facts_and_its_text() -> None:
    data = {"@context": "https://schema.org", "@graph": [
        {"@type": "BreadcrumbList", "itemListElement": [{"name": "Home"}]},
        {"@type": "Movie", "name": "The Valley", "datePublished": "2024-05-01", "url": "https://a.example/x",
         "aggregateRating": {"@type": "AggregateRating", "ratingValue": 8.4, "ratingCount": 120},
         "review": [{"reviewBody": "Loved it"}]},
    ]}
    got = _read(HTML.replace("</head>", (
        f'<script type="application/ld+json">{json.dumps(data)}</script>'
        '<script type="application/ld+json">{broken</script>'
        '<meta property="og:title" content="The Valley (2024)"><meta name="author" content="A. Writer"></head>'
    )).replace("<article>", '<article><b itemprop="ratingValue">8.4</b><b itemprop="price">12 EGP</b>'))
    assert got.title == "The Valley (2024)"
    assert {"type: Movie", "name: The Valley", "datePublished: 2024-05-01", "aggregateRating.ratingValue: 8.4",
            "author: A. Writer", "price: 12 EGP"} <= set(got.facts)
    assert not [f for f in got.facts if "Home" in f or "Loved" in f or "https" in f or f == "ratingValue: 8.4"]
    assert "covered in snow" in got.text and not got.says_little


def test_a_page_written_by_scripts_says_little() -> None:
    got = _read('<html><head><title>App</title></head><body><div id="root"></div></body></html>')
    assert got.says_little and got.empty and got.title == "App"


def test_a_long_text_is_cut_at_a_whole_word_and_says_so() -> None:
    text, cut = page.cut_text("word " * 5_000)
    assert cut and len(text) <= page.TEXT_CHARS and text.endswith("word")
    assert page.cut_text("short") == ("short", False)
    assert page.cut_text("short", cut=True) == ("short", True)


def test_the_page_reader_library_writes_no_line_with_the_address(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    _read("<html></html>")
    assert not [r for r in caplog.records if "a.example" in r.getMessage()]
