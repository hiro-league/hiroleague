"""What people put on a message, beside its words: the earlier message it replies to, and an emoji.

Both are kept in the message's metadata, a person's message and Hiro's alike:

- :data:`REPLY_TO_KEY`: ``{"id", "by", "words"}``, the message this one replies to: its id, who wrote it
  (:data:`BY_PERSON` or :data:`BY_HIRO`), and its words, cut to :data:`WORDS_KEPT`. The words are a copy, so the quote
  still reads when its message is gone. When Hiro quotes a message of his own, ``sent_as`` beside them is the id
  WhatsApp gave it.
- :data:`EMOJIS_KEY`: ``{"person": "❤️", "hiro": "😂"}``, one from each side, each key only while there is one.
- :data:`SENT_AS_KEY`: the ids WhatsApp gave a message of Hiro's (its words, its voice note), so a person's reply to it
  or an emoji on it finds it.

They are no words of anyone's: memory reads a message's body only, and a turn's history adds them as notes
(``runtime/agent_graph/chat_history.py``).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_channel_sdk.constants import METADATA_REPLY_TO
from hiro_commons.sqlite import opened

from .data_store import data_db_path, ensure_data_db, writing

REPLY_TO_KEY = METADATA_REPLY_TO
EMOJIS_KEY = "emojis"
SENT_AS_KEY = "sent_as"
BY_PERSON, BY_HIRO = "person", "hiro"
SIDES = (BY_PERSON, BY_HIRO)
# How much of a message's words its quote keeps
WORDS_KEPT = 200
# How far back the words Hiro quotes are looked for: the messages a turn's history could have shown
_QUOTED_FROM = 400
# The messages with emojis a phone that was away is told of
_EMOJIS_LATELY = 200


@dataclass(frozen=True)
class Marked:
    """A kept message that something is put on, or that another replies to."""

    row_id: int
    message_id: str
    by: str
    words: str
    sent_as: str = ""


def words_kept(words: str) -> str:
    """A message's words as its quote keeps them: on one line, cut at :data:`WORDS_KEPT`. Pure."""
    line = " ".join(words.split())
    return line if len(line) <= WORDS_KEPT else f"{line[:WORDS_KEPT - 1].rstrip()}…"


def quote_of(message_id: str, by: str, words: str) -> dict[str, str]:
    """The message another replies to, as it is kept on that other. Pure."""
    return {"id": message_id, "by": by, "words": words_kept(words)}


def reply_to_in(metadata: Mapping[str, Any] | None) -> dict[str, str] | None:
    """The message a kept one replies to; None for none, or one that can't be read. Pure."""
    kept = (metadata or {}).get(REPLY_TO_KEY)
    if not isinstance(kept, Mapping) or not kept.get("id") or kept.get("by") not in SIDES:
        return None
    return {"id": str(kept["id"]), "by": str(kept["by"]), "words": str(kept.get("words") or "")}


def emojis_in(metadata: Mapping[str, Any] | None) -> dict[str, str]:
    """The emojis on a kept message, by who put each. Pure."""
    kept = (metadata or {}).get(EMOJIS_KEY)
    return {side: str(kept[side]) for side in SIDES if kept.get(side)} if isinstance(kept, Mapping) else {}


def find(workspace_path: Path, conversation_id: int, message_id: str) -> Marked | None:
    """The message of a conversation with this id, its own or one WhatsApp gave it (blocking)."""
    if not message_id:
        return None
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        row = conn.execute(
            "SELECT id, external_id, sender_type, body FROM messages WHERE channel_id = ? AND external_id = ?",
            (conversation_id, message_id)).fetchone() or conn.execute(
            "SELECT id, external_id, sender_type, body FROM messages WHERE channel_id = ? AND sender_type = 'agent' "
            "AND EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(metadata) THEN metadata ELSE '{}' END, "
            f"'$.{SENT_AS_KEY}') WHERE value = ?) ORDER BY id DESC LIMIT 1", (conversation_id, message_id)).fetchone()
    if row is None:
        return None
    return Marked(row_id=int(row[0]), message_id=str(row[1]), by=BY_PERSON if row[2] == "user" else BY_HIRO,
                  words=str(row[3] or ""))


def answered_to(workspace_path: Path, conversation_id: int, given: Any, *, channel_words: bool) -> dict[str, str] | None:
    """The message a person's new one replies to, from what came with it: its id, or a channel's ``{id, by, words}``.
    The conversation's own copy of it wins; one the conversation doesn't hold keeps the words its channel gave
    (``channel_words``), and is None without them (blocking)."""
    named = given if isinstance(given, Mapping) else {"id": given}
    found = find(workspace_path, conversation_id, str(named.get("id") or ""))
    if found is not None:
        return quote_of(found.message_id, found.by, found.words)
    kept = reply_to_in({REPLY_TO_KEY: named}) if channel_words else None
    return quote_of(kept["id"], kept["by"], kept["words"]) if kept is not None and kept["words"].strip() else None


def set_emoji(workspace_path: Path, row_id: int, by: str, emoji: str) -> dict[str, str]:
    """Put ``by``'s emoji on a message, in the place of the one they had; "" takes it off. Answers the message's emojis
    (blocking). One statement, so an emoji from each side at once keeps both."""
    if by not in SIDES:
        raise ValueError(f"An emoji is put by one of {SIDES}, not {by!r}")
    base = "CASE WHEN json_valid(metadata) THEN metadata ELSE '{}' END"
    path = f"$.{EMOJIS_KEY}"
    with writing(workspace_path) as conn:
        # json_patch takes a key out where its value is null
        conn.execute(f"UPDATE messages SET metadata = json_set({base}, ?, "  # noqa: S608 (fixed names)
                     f"json(json_patch(coalesce(json_extract({base}, ?), '{{}}'), ?))) WHERE id = ?",
                     (path, path, json.dumps({by: emoji or None}, ensure_ascii=False), row_id))
        row = conn.execute("SELECT metadata FROM messages WHERE id = ?", (row_id,)).fetchone()
        conn.commit()
    return emojis_in(json.loads(row[0])) if row else {}


def emojis_lately(workspace_path: Path, conversation_id: int) -> dict[str, dict[str, str]]:
    """The emojis of the conversation's latest messages that have or had any, by the message's id: one whose emojis were
    all taken off is there with none (blocking)."""
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        rows = conn.execute(
            "SELECT external_id, metadata FROM messages WHERE channel_id = ? AND json_valid(metadata) "
            f"AND json_type(metadata, '$.{EMOJIS_KEY}') = 'object' ORDER BY id DESC LIMIT ?",
            (conversation_id, _EMOJIS_LATELY)).fetchall()
    return {str(row[0]): emojis_in(json.loads(row[1])) for row in rows}


def add_sent_as(workspace_path: Path, message_id: str, ids: Iterable[str]) -> bool:
    """Add the ids WhatsApp gave a message of Hiro's to the ones it has; False when no such message is kept
    (blocking)."""
    path = f"$.{SENT_AS_KEY}"
    found = False
    with writing(workspace_path) as conn:
        for one in ids:
            found = conn.execute(
                "UPDATE messages SET metadata = json_set(metadata, ?, json_insert(coalesce(json_extract(metadata, ?), "
                "json('[]')), '$[#]', ?)) WHERE external_id = ? AND sender_type = 'agent' AND json_valid(metadata)",
                (path, path, one, message_id)).rowcount > 0
        conn.commit()
    return found


# -- the message Hiro quotes, by its words ---------------------------------------------------------------------------


def _plain(text: str) -> str:
    """The letters and digits of ``text`` alone, a space between its words: two copies of the same words that differ in
    spacing, case, punctuation, emojis or vowel marks come out the same. Pure."""
    letters = "".join(ch for ch in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[^\W_]+", letters))


def quoted_among(messages: Sequence[Marked], quote: str) -> Marked | None:
    """The one message ``quote`` is a few words of: the one that says just that, or else the one that holds it. None
    when no message does, or several do as well. Pure."""
    wanted = _plain(quote)
    if not wanted:
        return None
    said = [(message, _plain(message.words)) for message in messages]
    same = [message for message, words in said if words == wanted]
    holding = same or [message for message, words in said if f" {wanted} " in f" {words} "]
    return holding[0] if len(holding) == 1 else None


def quoted(workspace_path: Path, conversation_id: int, answered_id: str, quote: str) -> Marked | None:
    """The earlier message of this conversation, the person's or his own, that Hiro quotes in his answer to
    ``answered_id`` (blocking). None when it can't be told which, for the message he answers (a reply to the last
    message shows none), and for his own right above it: it is still in sight."""
    if not _plain(quote):
        return None
    ensure_data_db(workspace_path)
    with opened(str(data_db_path(workspace_path))) as conn:
        # A message that came after the one he answers waits its own turn: he hasn't read it
        rows = conn.execute(
            "SELECT id, external_id, sender_type, body, CASE WHEN json_valid(metadata) THEN "
            f"json_extract(metadata, '$.{SENT_AS_KEY}[0]') END FROM messages WHERE channel_id = ? AND id <= "
            "coalesce((SELECT id FROM messages WHERE channel_id = ? AND external_id = ?), 9223372036854775807) "
            "ORDER BY id DESC LIMIT ?", (conversation_id, conversation_id, answered_id, _QUOTED_FROM)).fetchall()
    said = [Marked(int(r[0]), str(r[1]), BY_PERSON if r[2] == "user" else BY_HIRO, str(r[3] or ""), str(r[4] or ""))
            for r in rows]
    found = quoted_among(said, quote)
    if found is None or found.message_id == answered_id:
        return None
    in_sight = len(said) > 1 and said[0].message_id == answered_id and found is said[1] and found.by == BY_HIRO
    return None if in_sight else found


__all__ = ["BY_HIRO", "BY_PERSON", "EMOJIS_KEY", "Marked", "REPLY_TO_KEY", "SENT_AS_KEY", "WORDS_KEPT", "add_sent_as",
           "answered_to", "emojis_in", "emojis_lately", "find", "quote_of", "quoted", "quoted_among", "reply_to_in", "set_emoji", "words_kept"]
