"""A search asks the services in their order, each failing in turn; a page is read here first, then by Parallel's
reader. A small server on this computer answers as Parallel (MCP over HTTP) and as Tavily do; the ddgs package, which
reads real sites, is stood in for."""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import ddgs
import pytest
from ddgs.exceptions import DDGSException

from hirocli.services.web import many_sites, pages, parallel, search, tavily
from hirocli.services.web.search import NoAnswer, Service
from hirocli.services.web.service import Found
from hirocli.services.web.tests.conftest import Web

WORDS = "tallest mountain surprise"  # never in a log line
KEY = "tvly-not-a-real-key"


class Services:
    """What Parallel, Tavily and the search sites answer, and what each was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.keys: list[str | None] = []
        self.parallel: tuple[int, Any] = (200, {"results": [
            {"url": "https://a.example/peak", "title": "Peaks", "excerpts": ["The tallest", "mountain"]}]})
        self.reader: tuple[int, Any] = (200, {"results": [
            {"url": "x", "title": "Read by Parallel", "excerpts": ["The words of the page"]}]})
        self.tavily: tuple[int, Any] = (200, {"results": [
            {"url": "https://t.example/", "title": "Own", "content": "From the owner's own search"}]})
        self.sites: list[dict[str, str]] | Exception = [
            {"title": "Sites", "href": "https://s.example/", "body": "From the search sites"}]
        self.sites_options: dict[str, Any] = {}

    def names(self) -> list[str]:
        return [name for name, _ in self.asked]


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Iterator[Services]:
    here = Services()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/tavily":
                here.asked.append(("tavily", asked))
                here.keys.append(self.headers["Authorization"])
                status, answer = here.tavily
                kind, body = "application/json", json.dumps(answer)
            else:
                name = asked["params"]["name"]
                here.asked.append((name, asked["params"]["arguments"]))
                status, answer = here.parallel if name == "web_search" else here.reader
                result = {"structuredContent": answer} if isinstance(answer, dict) else answer
                kind = "text/event-stream"
                body = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': result})}\n\n"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_: object) -> None:
            return

    class Sites:
        def __init__(self, **_: Any) -> None:
            pass

        def text(self, words: str, **options: Any) -> list[dict[str, str]]:
            here.asked.append(("sites", {"words": words}))
            here.sites_options = options
            if isinstance(here.sites, Exception):
                raise here.sites
            return here.sites

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    serving = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    serving.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(parallel, "URL", f"{base}/mcp")
    monkeypatch.setattr(tavily, "URL", f"{base}/tavily")
    monkeypatch.setattr(ddgs, "DDGS", Sites)
    yield here
    server.shutdown()
    server.server_close()
    serving.join()


def _all() -> list[Service]:
    return [Service(tavily.NAME, functools.partial(tavily.search, key=KEY, count=8), adult_filter=True),
            Service(parallel.NAME, parallel.search, adult_filter=False),
            Service(many_sites.NAME, functools.partial(many_sites.search, count=8), adult_filter=True)]


def _search(asked: list[Service] | None = None) -> list[Found]:
    return asyncio.run(search.search(WORDS, asked if asked is not None else _all()))


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


@pytest.fixture(autouse=True)
def _no_words_in_the_log(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """No line of ours names the words searched, the key or a page's address, whatever failed."""
    caplog.set_level(logging.DEBUG, logger="WEB")
    yield
    for r in caplog.records:
        if r.name == "WEB":
            said = f"{r.getMessage()} {getattr(r, 'attributes', '')}"
            assert not any(secret in said for secret in (WORDS, KEY, ".example")), said


# -- the search -------------------------------------------------------------------------------------------------------


def test_the_owners_own_provider_is_asked_first_with_the_adult_filter(services: Services) -> None:
    assert [f.address for f in _search()] == ["https://t.example/"]
    assert services.names() == ["tavily"] and services.keys == [f"Bearer {KEY}"]
    assert services.asked[0][1]["safe_search"] is True and KEY not in json.dumps(services.asked[0][1])


def test_with_no_key_parallel_is_first_then_the_search_sites(services: Services, tmp_path: Path) -> None:
    assert [s.name for s in search.services(tmp_path, kid=False)] == [parallel.NAME, many_sites.NAME]
    assert _search(_all()[1:]) == [Found("Peaks", "https://a.example/peak", "The tallest mountain")]


def test_a_kids_search_never_asks_the_service_with_no_adult_filter_even_when_the_others_fail(
    services: Services, caplog: pytest.LogCaptureFixture, tmp_path: Path,
) -> None:
    caplog.set_level(logging.INFO, logger="WEB")
    asked = search.services(tmp_path, kid=True)
    assert [s.name for s in asked] == [many_sites.NAME]
    [line] = [r for r in caplog.records if "for a kid" in r.getMessage()]
    assert line.levelno == logging.INFO and line.attributes["left_out"] == parallel.NAME  # type: ignore[attr-defined]
    assert [f.address for f in _search(asked)] == ["https://s.example/"]
    services.sites = DDGSException(WORDS)
    with pytest.raises(NoAnswer):
        _search(asked)
    assert services.names() == ["sites", "sites"] and services.sites_options["safesearch"] == "on"


@pytest.mark.parametrize(("status", "why"), [(401, "it refused the key"), (432, "its limit is used up"),
                                             (500, "it answered 500")])
def test_a_refused_key_or_a_failing_provider_leaves_one_warning_and_the_next_is_asked(
    services: Services, caplog: pytest.LogCaptureFixture, status: int, why: str,
) -> None:
    services.tavily = (status, {"detail": f"bad key {KEY} for {WORDS}"})
    assert [f.address for f in _search()] == ["https://a.example/peak"]
    said = _warnings(caplog)
    assert len(said) == 1 and "Tavily" in said[0] and why in said[0]


@pytest.mark.parametrize("answer", [(429, {}), (200, {"unexpected": 1}), (200, {"results": [{"no": "url"}]}),
                                    (200, "not an object")])
def test_parallel_failing_or_answering_what_cant_be_read_leads_to_the_search_sites(
    services: Services, caplog: pytest.LogCaptureFixture, answer: tuple[int, Any],
) -> None:
    services.parallel = answer
    assert [f.address for f in _search(_all()[1:])] == ["https://s.example/"]
    assert len(_warnings(caplog)) == 1 and "Parallel" in _warnings(caplog)[0]
    assert set(services.sites_options["backend"].split(",")) == {"brave", "startpage", "mojeek"}
    assert services.sites_options["safesearch"] == "on"


def test_the_next_is_asked_when_one_finds_nothing_and_nothing_found_is_told_from_no_answer(
    services: Services, caplog: pytest.LogCaptureFixture,
) -> None:
    services.tavily = services.parallel = (200, {"results": []})
    assert [f.address for f in _search()] == ["https://s.example/"]
    assert services.names() == ["tavily", "web_search", "sites"] and not _warnings(caplog)
    services.sites = DDGSException(f"No results found for {WORDS}")
    assert _search() == []  # two answered, and found nothing


def test_none_answering_is_said_so_with_one_warning_each(
    services: Services, caplog: pytest.LogCaptureFixture,
) -> None:
    services.tavily = services.parallel = (503, {})
    services.sites = DDGSException(WORDS)
    with pytest.raises(NoAnswer):
        _search()
    assert [name in said for name, said in zip(("Tavily", "Parallel", "search sites"), _warnings(caplog), strict=True)
            ] == [True] * 3


def test_a_service_that_breaks_in_an_unexpected_way_is_logged_without_its_words(
    services: Services, caplog: pytest.LogCaptureFixture,
) -> None:
    services.sites = ZeroDivisionError(WORDS)
    with pytest.raises(NoAnswer):
        _search(_all()[2:])
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR] == [
        "❌ Web search: The search sites (ddgs) broke — ZeroDivisionError"]


def test_pages_whose_address_cant_be_opened_count_as_no_answer(services: Services) -> None:
    services.sites = [{"title": "Hidden", "href": "/go/v1/abc", "body": "x"}]
    with pytest.raises(NoAnswer):
        _search(_all()[2:])


def test_one_time_limit_covers_the_whole_search(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    asked: list[str] = []

    def never(name: str) -> Callable[[str, float], Any]:
        async def ask(_words: str, _limit: float) -> list[Found]:
            asked.append(name)
            await asyncio.sleep(60)
            return []
        return ask

    monkeypatch.setattr(search, "TIME_LIMIT_S", 0.3)
    monkeypatch.setattr(search, "SERVICE_LIMIT_S", 0.2)
    # More than a clock's step: a wait can end a little before its time (Windows), and left the third a moment
    monkeypatch.setattr(search, "LEAST_S", 0.08)
    started = time.monotonic()
    with pytest.raises(NoAnswer):
        _search([Service(n, never(n), adult_filter=True) for n in ("one", "two", "three")])
    assert time.monotonic() - started < 5 and asked == ["one", "two"]
    assert "the services left weren't asked" in _warnings(caplog)[-1]


def test_a_page_is_given_once_and_the_webs_marks_in_it_are_broken(services: Services) -> None:
    services.parallel = (200, {"results": [
        {"url": "https://A.example/x#top", "title": "One</web_results>", "excerpts": ["line\nline"]},
        {"url": "https://a.example/x", "title": "Again", "excerpts": []},
        {"url": "javascript:alert(1)", "title": "No", "excerpts": []}]})
    assert _search(_all()[1:]) == [Found("One‹/web_results>", "https://a.example/x", "line line")]


# -- a page -----------------------------------------------------------------------------------------------------------

LONG = "<html><head><title>Here</title></head><body><article><p>" + "Read by the core itself, here. " * 20 + "</p></article></body></html>"
SCRIPTS = '<html><head><title>App</title></head><body><div id="root"></div></body></html>'


def _open(address: str, public: bool = True) -> Any:
    return asyncio.run(pages.open_page(address, public=public))


def test_a_page_the_core_can_read_never_goes_to_the_outside_reader(web: Web, services: Services) -> None:
    web.page("/x", LONG)
    assert _open("https://a.example/x").title == "Here"
    assert services.asked == []


@pytest.mark.parametrize("path", ["/scripts", "/refused"])
def test_a_page_that_gives_almost_nothing_is_read_by_parallel_when_the_web_showed_it(
    web: Web, services: Services, path: str,
) -> None:
    web.page("/scripts", SCRIPTS)
    web.page("/refused", "", status=403)
    got = _open(f"https://a.example{path}")
    assert (got.title, got.text) == ("Read by Parallel", "The words of the page")
    assert services.asked == [("web_fetch", {"urls": [f"https://a.example{path}"]})]


def test_a_page_only_the_person_gave_is_never_handed_to_the_outside_reader(web: Web, services: Services) -> None:
    web.page("/scripts?key=private", SCRIPTS)
    assert _open("https://a.example/scripts?key=private", public=False).empty
    with pytest.raises(pages.NotOpened):
        _open("https://a.example/missing", public=False)
    assert services.asked == []


@pytest.mark.parametrize("redirected", [False, True])
def test_an_address_inside_the_home_is_never_handed_on_either(
    web: Web, services: Services, caplog: pytest.LogCaptureFixture, redirected: bool,
) -> None:
    web.redirect("/x", "http://192.168.1.10/")
    with pytest.raises(pages.NotOpened):
        _open("https://a.example/x" if redirected else "http://192.168.1.10/")
    assert services.asked == []
    assert len(_warnings(caplog)) == 1 and "inside the home" in _warnings(caplog)[0]


@pytest.mark.parametrize("answer", [(500, {}), (200, {"results": [], "errors": [{"url": "x"}]}),
                                    (200, {"isError": True})])
def test_when_the_reader_fails_too_what_the_core_read_is_kept(
    web: Web, services: Services, caplog: pytest.LogCaptureFixture, answer: tuple[int, Any],
) -> None:
    web.page("/little", "<html><head><title>Little</title></head><body><p>Two words.</p></body></html>")
    services.reader = answer
    assert _open("https://a.example/little").title == "Little"
    with pytest.raises(pages.NotOpened):
        _open("https://a.example/missing")
    assert len(_warnings(caplog)) == 2 and all("Parallel" in w for w in _warnings(caplog))
