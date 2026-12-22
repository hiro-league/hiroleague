"""One form per address, and the addresses a text holds."""

from __future__ import annotations

import pytest

from hirocli.services.web.addresses import names_a_page, one_form, written_in


@pytest.mark.parametrize(("written", "form"), [
    ("https://BBC.com", "https://bbc.com/"),
    ("bbc.com/news", "https://bbc.com/news"),
    ("HTTP://bbc.com:80/News#top", "http://bbc.com/News"),
    ("https://bbc.com:8443/a?b=c d".replace(" ", "%20"), "https://bbc.com:8443/a?b=c%20d"),
    ("https://ar.wikipedia.org/wiki/مصر", "https://ar.wikipedia.org/wiki/%D9%85%D8%B5%D8%B1"),
    ("https://bücher.de/x", "https://xn--bcher-kva.de/x"),
    ("https://bbc.com./", "https://bbc.com/"),
])
def test_ways_of_writing_one_address_are_one(written: str, form: str) -> None:
    assert one_form(written) == form
    assert one_form(form) == form


@pytest.mark.parametrize("written", [
    "", "ftp://bbc.com", "file:///etc/passwd", "javascript:alert(1)", "https://me:secret@bbc.com/", "https://",
    "https://bbc.com:port/", "https://bbc.com\\@192.168.1.1/", "https://bbc.com/a b", "https://[::1",
    "https://bbc.com/" + "a" * 3000,
])
def test_what_is_no_web_address_has_no_form(written: str) -> None:
    assert one_form(written) is None


def test_a_word_added_to_an_address_makes_another() -> None:
    assert one_form("https://bbc.com/a?name=Joe") != one_form("https://bbc.com/a")


def test_a_text_gives_its_addresses_whatever_stands_around_them() -> None:
    held = written_in("Look (https://bbc.com/news), or bbc.com/sport. [Wiki](https://en.wikipedia.org/wiki/A_(b)) انظر https://a.eg/x؟")
    assert {"https://bbc.com/news", "https://bbc.com/sport", "http://bbc.com/sport",
            "https://en.wikipedia.org/wiki/A_(b)", "https://a.eg/x"} <= held


def test_a_markdown_links_bracket_is_not_the_addresss() -> None:
    assert written_in("Read [more](https://bbc.com/a) and (https://bbc.com/b(c))") == {
        "https://bbc.com/a", "https://bbc.com/b(c)"}


def test_words_and_mail_addresses_are_no_address() -> None:
    assert written_in("Write to joe@bbc.com at 5.30, version 1.2, e.g. now") == set()


def test_a_page_is_told_from_a_site() -> None:
    assert not names_a_page("https://bbc.com/")
    assert names_a_page("https://bbc.com/news") and names_a_page("https://bbc.com/?key=1")
