"""The marks around the web's words, so Hiro can tell them from the person's (the approved prompts' ``web_results`` and
``web_page``). A page can't close its own mark: one written inside the web's words is broken. Pure."""

from __future__ import annotations

import re

RESULTS = "web_results"
PAGE = "web_page"

_A_MARK = re.compile(rf"<(\s*/?\s*(?:{RESULTS}|{PAGE}))", re.IGNORECASE)


def words(text: str) -> str:
    """The web's words with any of the marks in them broken."""
    return _A_MARK.sub(r"‹\1", text)


def one_line(text: str, longest: int) -> str:
    """The web's words on one line, cut at ``longest`` characters."""
    line = " ".join(words(text or "").split())
    return line if len(line) <= longest else f"{line[: longest - 1].rstrip()}…"
