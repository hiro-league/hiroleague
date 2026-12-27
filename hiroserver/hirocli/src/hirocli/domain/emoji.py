"""What an emoji is, for everything that reads one: the one put on a message, and the ones in a reply said aloud. Pure."""

from __future__ import annotations

import re

# An emoji with what changes it (a skin tone, a variation), as a pattern to build others with
ONE = ("(?:[\U0001F1E6-\U0001F1FF]{2}|[0-9#*]\ufe0f?\u20e3|"
       "[\U0001F000-\U0001FAFF\u203c\u2049\u2190-\u21ff\u231a-\u23ff\u25aa-\u25fe\u2600-\u27bf\u2934\u2935"
       "\u2b05-\u2b55\u3030\u303d]"
       "[\ufe0e\ufe0f\U0001F3FB-\U0001F3FF]*)")
# The arrows in ONE's range that are letters of a text, not emoji
_PLAIN_ARROW = "[\u2190-\u2193\u219a-\u21a8\u21ab-\u21ff]"
# One emoji as a keyboard gives it: with the tags of a flag (England), or several joined into one (a family)
_SINGLE = re.compile(f"(?!{_PLAIN_ARROW})(?:{ONE}|[\u00a9\u00ae\u2122]\ufe0f?)[\U000E0020-\U000E007F]*"
                     f"(?:\u200d{ONE})*")


def one_emoji(text: object) -> str:
    """``text`` when it is one emoji, with the spaces around it gone; "" for anything else (none, two, a word)."""
    found = text.strip() if isinstance(text, str) else ""
    return found if _SINGLE.fullmatch(found) else ""


__all__ = ["ONE", "one_emoji"]
