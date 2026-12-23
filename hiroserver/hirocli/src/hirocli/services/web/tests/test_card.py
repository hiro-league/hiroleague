"""The card of a link Hiro sends: which link gets one, what fills it, its small picture, and nothing inside the home."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from pathlib import Path

import pytest
from PIL import Image

from hirocli.domain.data_store import get_default_user_id
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.message_store import _sync_save
from hirocli.services.web import card, fetch, shown
from hirocli.services.web.card import Card, Link, Picture
from hirocli.services.web.fetch import Fetched
from hirocli.services.web.page import Shared, shared
from hirocli.services.web.shown import Found, TurnWeb
from hirocli.services.web.tests.conftest import Answer, Web

PAGE = "https://films.example/arrival"
FULL = """<html><head><title>Arrival - films</title>
<meta property="og:title" content="Arrival">
<meta property="og:description" content="A linguist   meets &amp; reads the visitors.">
<meta property="og:image" content="/poster.jpg"></head><body>Words</body></html>"""


def _picture(size: tuple[int, int] = (1200, 630), kind: str = "JPEG", mode: str = "RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 0)).save(out, format=kind)
    return out.getvalue()


@pytest.fixture
def chat(tmp_path: Path) -> TurnWeb:
    conversation = person_conversation(tmp_path, get_default_user_id(tmp_path))
    return TurnWeb(tmp_path, int(conversation.id))


def _says(chat: TurnWeb, words: str, kept: dict | None = None, msg_id: str = "m1") -> None:
    """A message of the person's, with what a tool of its turn kept."""
    _sync_save(chat.workspace_path, external_id=msg_id, channel_id=chat.channel_id, user_id=None, sender_type="user",
               sender_id="phone", content_type="text", body=words,
               metadata={"agent": {"tools": [{"kept": kept}]}} if kept else {}, created_at=None)


def _made(chat: TurnWeb, address: str = PAGE) -> Card | None:
    return asyncio.run(card.make(Link(address, address), chat))


# -- which link ------------------------------------------------------------------------------------------------------

def test_the_first_link_as_it_stands_in_the_message(chat: TurnWeb) -> None:
    chat.show({PAGE, "https://other.example/"}, public=True)
    assert card.link_of(f"The trailer ({PAGE}). And https://other.example/", chat) == Link(PAGE, PAGE)
    assert card.link_of(f"Read [more]({PAGE}), it is short", chat) == Link(PAGE, PAGE)
    assert card.link_of("https://Other.example", chat) == Link("https://Other.example", "https://other.example/")


def test_one_shown_on_an_earlier_day_or_written_by_the_person(chat: TurnWeb) -> None:
    _says(chat, "find it", shown.record([PAGE], public=True))
    assert card.link_of(f"Here: {PAGE}", chat) == Link(PAGE, PAGE)
    _says(chat, "what is https://mine.example/a?", msg_id="m2")
    assert card.link_of("It is https://mine.example/a", chat) is not None


def test_no_card_for_a_link_only_hiro_wrote_nor_for_a_name_with_a_dot(chat: TurnWeb) -> None:
    chat.show({PAGE, "https://main.py/"}, public=True)
    assert card.link_of("Read https://films.example/arrival?who=maro", chat) is None
    # A message has one card, its first link's: the second isn't taken instead
    assert card.link_of(f"https://made.example/up or {PAGE}", chat) is None
    assert card.link_of("Run main.py first", chat) is None
    assert card.link_of("No link here", chat) is None


# -- what fills it ---------------------------------------------------------------------------------------------------

def test_a_full_page_gives_its_title_its_line_and_a_small_copy_of_its_picture(web: Web, chat: TurnWeb) -> None:
    web.page("/arrival", FULL)
    web.pages["/poster.jpg"] = Answer(body=_picture((3000, 1500)), kind="image/jpeg")
    chat.show({PAGE}, public=True, found={PAGE: Found("What the search said", "Its line")})
    made = _made(chat)
    assert made is not None
    assert (made.url, made.title, made.line) == (PAGE, "Arrival", "A linguist meets & reads the visitors.")
    assert isinstance(made.picture, Picture)
    with Image.open(io.BytesIO(made.picture.jpeg)) as copy:
        assert (copy.format, copy.size) == ("JPEG", (made.picture.width, made.picture.height)) == ("JPEG", (600, 300))
    assert len(made.picture.jpeg) <= card.PICTURE_BYTES
    assert [path for _, path in web.asked] == ["/arrival", "/poster.jpg"]
    assert all("cookie" not in h and "referer" not in h for h in web.headers)


def test_a_page_with_no_picture_gives_a_card_without_one(web: Web, chat: TurnWeb) -> None:
    web.page("/arrival", '<meta name="twitter:title" content="Arrival">')
    assert _made(chat) == Card(PAGE, "Arrival")


@pytest.mark.parametrize("answer", [
    Answer(status=403), Answer(body=b"%PDF", kind="application/pdf"), Answer(body=b"<title>Films</title>"),
    Answer(status=302, headers={"Location": "https://films.example/sign-in"})])
def test_one_that_refuses_says_nothing_or_sends_on_takes_the_searchs_title_alone(web: Web, chat: TurnWeb,
                                                                                answer: Answer) -> None:
    web.pages["/arrival"] = answer
    web.page("/sign-in", FULL)
    assert _made(chat) is None  # with neither, the link is sent alone
    chat.show({PAGE}, public=True, found={PAGE: Found("Arrival (2016)", "This website uses cookies")})
    assert _made(chat) == Card(PAGE, "Arrival (2016)")


def test_a_page_with_a_line_and_a_picture_but_no_title_keeps_them_under_the_searchs_title(
        web: Web, chat: TurnWeb) -> None:
    web.page("/arrival", '<meta property="og:description" content="Its own line">'
                         '<meta property="og:image" content="/poster.jpg">')
    web.pages["/poster.jpg"] = Answer(body=_picture(), kind="image/jpeg")
    chat.show({PAGE}, public=True, found={PAGE: Found("Arrival (2016)", "This website uses cookies")})
    made = _made(chat)
    assert made is not None and (made.title, made.line) == ("Arrival (2016)", "Its own line")
    assert made.picture is not None


def test_what_the_search_said_on_an_earlier_day(web: Web, chat: TurnWeb) -> None:
    web.pages["/arrival"] = Answer(status=404)
    _says(chat, "a film?", shown.record([PAGE], public=True, found={PAGE: Found("Arrival (2016)", "A film.")}))
    _says(chat, "and now?", shown.record([PAGE], public=True), msg_id="m2")  # a page opened since showed it again
    assert _made(chat) == Card(PAGE, "Arrival (2016)")


def test_the_same_page_written_another_way_is_not_another_page(web: Web, chat: TurnWeb) -> None:
    web.redirect("/arrival", "https://www.films.example/arrival/")
    web.page("/arrival/", FULL.replace("/poster.jpg", ""))
    made = _made(chat, "http://films.example/arrival")
    assert made == Card("http://films.example/arrival", "Arrival", "A linguist meets & reads the visitors.")


@pytest.mark.parametrize("answer", [
    Answer(status=404), Answer(body=b"<svg/>", kind="image/svg+xml"), Answer(body=b"not one", kind="image/png"),
    Answer(body=_picture((40, 40)), kind="image/jpeg")])
def test_a_picture_that_cant_be_had_leaves_the_card_without_it(web: Web, chat: TurnWeb, answer: Answer) -> None:
    web.page("/arrival", FULL)
    web.pages["/poster.jpg"] = answer
    assert _made(chat) == Card(PAGE, "Arrival", "A linguist meets & reads the visitors.")


def test_a_see_through_picture_lands_on_white() -> None:
    with Image.open(io.BytesIO(card.small(_picture((300, 300), "PNG", "RGBA")).jpeg)) as copy:
        assert min(copy.convert("RGB").getpixel((150, 150))) > 250  # type: ignore[type-var]


def test_a_picture_too_heavy_is_left_out(web: Web, chat: TurnWeb, monkeypatch: pytest.MonkeyPatch) -> None:
    web.page("/arrival", FULL)
    web.pages["/poster.jpg"] = Answer(body=_picture(), kind="image/jpeg")
    monkeypatch.setattr(fetch, "PICTURE", fetch.Wanted("picture", "image/*", ("image/jpeg",), 100))
    assert _made(chat) == Card(PAGE, "Arrival", "A linguist meets & reads the visitors.")


def test_a_page_that_states_a_picture_but_no_title_gives_the_one_it_carries() -> None:
    body = b'<title>Arrival</title><meta property="og:image" content="https://films.example/a.jpg">'
    assert shared(Fetched(PAGE, "text/html", "utf-8", body, False)) == Shared("Arrival", "",
                                                                              "https://films.example/a.jpg")
    assert shared(Fetched(PAGE, "text/plain", "utf-8", body, False)) == Shared()


# -- inside the home -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("address", ["http://192.168.1.1/arrival", "https://router.example/arrival"])
def test_a_link_inside_the_home_gets_no_card_whatever_a_search_said(web: Web, chat: TurnWeb, address: str) -> None:
    web.leads["router.example"] = ["192.168.1.1"]
    chat.show({address}, public=True, found={address: Found("A title", "A line")})
    assert _made(chat, address) is None
    assert web.asked == []


def test_a_page_that_sends_on_to_the_home_gets_no_card(web: Web, chat: TurnWeb,
                                                       caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    web.redirect("/arrival", "http://192.168.1.10/admin")
    chat.show({PAGE}, public=True, found={PAGE: Found("A title", "A line")})
    assert _made(chat) is None
    assert [r.levelno for r in caplog.records if "inside the home" in r.getMessage()] == [logging.WARNING]
    assert not any("films.example" in r.getMessage() or "192.168" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("picture", ["http://192.168.1.20/snapshot.jpg", "https://camera.example/now.jpg", "/on"])
def test_a_card_whose_picture_is_inside_the_home_goes_without_it(web: Web, chat: TurnWeb, picture: str,
                                                                 caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    web.leads["camera.example"] = ["192.168.1.20"]
    web.redirect("/on", "http://192.168.1.20/snapshot.jpg")
    web.page("/arrival", FULL.replace("/poster.jpg", picture))
    assert _made(chat) == Card(PAGE, "Arrival", "A linguist meets & reads the visitors.")
    assert any("picture refused" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_a_search_keeps_what_it_said_of_each_page_with_its_address() -> None:
    kept = shown.record([PAGE], public=True, found={PAGE: Found("Arrival", "A film.")})
    assert json.loads(json.dumps(kept)) == {"addresses": [PAGE], "found": {PAGE: ["Arrival", "A film."]}}
    assert shown.record([PAGE], public=False) == {"addresses": [PAGE], "only_the_persons": True}
