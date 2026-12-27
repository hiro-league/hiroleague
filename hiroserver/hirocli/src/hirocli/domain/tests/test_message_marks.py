"""What people put on a message: one emoji from each side, the message it replies to, the ids WhatsApp gave it, and
the message Hiro quotes, found by its words. Every text is made up."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from hirocli.domain import message_marks as marks
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain.emoji import one_emoji
from hirocli.domain.message_marks import Marked, quoted_among

LAUGH, HEART = "😂", "❤️"


@pytest.mark.parametrize("text", ["😂", "❤️", "❤", "👍🏽", "👨‍👩‍👧", "🇪🇬", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "1️⃣", " 🎉 "])
def test_one_emoji_is_kept_as_it_is(text: str) -> None:
    assert one_emoji(text) == text.strip()


@pytest.mark.parametrize("text", ["", None, "ok", "😂😂", "😂 ok", "1", ":)", "<b>", "→", 7])
def test_anything_but_one_emoji_is_none(text: object) -> None:
    assert one_emoji(text) == ""


@pytest.fixture
def chat(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    with sqlite3.connect(data_db_path(tmp_path)) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        columns = {row[1]: row for row in conn.execute("PRAGMA table_info(messages)")}
        for ext, channel, by, body in (("p-1", 1, "user", "The duck sat on Karim's shoe"), ("h-1", 1, "agent", "Brave duck!"),
                                       ("p-2", 1, "user", "The bakery is closed"), ("other", 2, "user", "Another chat")):
            row = {"external_id": ext, "channel_id": channel, "sender_type": by, "body": body, "metadata": '{"kept": 1}',
                   "created_at": "2026-12-27T10:00:00Z"}
            # Whatever else the table asks for, as an empty value
            row |= {name: "" for name, c in columns.items() if c[3] and c[4] is None and not c[5] and name not in row}
            conn.execute(f"INSERT INTO messages ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    return tmp_path


def _metadata(chat: Path, ext: str) -> dict:
    with sqlite3.connect(data_db_path(chat)) as conn:
        return json.loads(conn.execute("SELECT metadata FROM messages WHERE external_id = ?", (ext,)).fetchone()[0])


def test_each_side_has_one_emoji_a_new_one_replaces_it_and_an_empty_one_takes_it_off(chat: Path) -> None:
    found = marks.find(chat, 1, "p-1")
    assert found is not None and (found.by, found.words) == ("person", "The duck sat on Karim's shoe")
    assert marks.set_emoji(chat, found.row_id, "hiro", LAUGH) == {"hiro": LAUGH}
    assert marks.set_emoji(chat, found.row_id, "person", HEART) == {"person": HEART, "hiro": LAUGH}
    assert marks.set_emoji(chat, found.row_id, "person", LAUGH) == {"person": LAUGH, "hiro": LAUGH}
    assert marks.set_emoji(chat, found.row_id, "person", "") == {"hiro": LAUGH}
    assert _metadata(chat, "p-1") == {"kept": 1, "emojis": {"hiro": LAUGH}}


def test_a_message_is_found_by_the_ids_whatsapp_gave_it_in_its_own_chat_only(chat: Path) -> None:
    assert marks.add_sent_as(chat, "h-1", ["wa-V"]) and marks.add_sent_as(chat, "h-1", ["wa-T"])
    assert _metadata(chat, "h-1")["sent_as"] == ["wa-V", "wa-T"]
    for named in ("h-1", "wa-V", "wa-T"):
        found = marks.find(chat, 1, named)
        assert found is not None and (found.message_id, found.by) == ("h-1", "hiro")
    assert marks.find(chat, 2, "wa-V") is None and marks.find(chat, 1, "other") is None and marks.find(chat, 1, "") is None
    assert not marks.add_sent_as(chat, "p-1", ["wa-X"]) and not marks.add_sent_as(chat, "nobody", ["wa-X"])


def test_the_chats_own_copy_of_a_replied_message_wins_over_what_came_with_it(chat: Path) -> None:
    said = {"id": "p-1", "by": "hiro", "words": "words nobody wrote"}
    assert marks.answered_to(chat, 1, said, channel_words=True) == {
        "id": "p-1", "by": "person", "words": "The duck sat on Karim's shoe"}
    # One from before Hiro: WhatsApp's own copy, and nothing from anywhere else
    old = {"id": "wa-OLD", "by": "person", "words": "see  you\nat six"}
    assert marks.answered_to(chat, 1, old, channel_words=True) == {"id": "wa-OLD", "by": "person", "words": "see you at six"}
    assert marks.answered_to(chat, 1, old, channel_words=False) is None
    assert marks.answered_to(chat, 1, {**old, "words": ""}, channel_words=True) is None
    assert marks.answered_to(chat, 1, "other", channel_words=False) is None


def test_a_long_message_is_cut_in_its_quote() -> None:
    kept = marks.quote_of("m", "person", "word " * 100)["words"]
    assert len(kept) <= marks.WORDS_KEPT and kept.endswith("…")


# -- the message Hiro quotes -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("quote", ["the duck sat on karim's shoe", "duck  sat on", "«The duck sat» 😂", "The duck sat on Karim’s shoe!"])
def test_a_quote_is_found_whatever_its_spacing_marks_and_emojis(chat: Path, quote: str) -> None:
    found = marks.quoted(chat, 1, "p-2", quote)
    assert found is not None and found.message_id == "p-1"


def test_hiro_quotes_his_own_message_too_with_the_id_whatsapp_gave_it_unless_it_is_right_above(chat: Path) -> None:
    assert marks.quoted(chat, 1, "p-2", "brave duck") is None  # nothing stands between the two
    marks.add_sent_as(chat, "h-1", ["wa-T", "wa-V"])
    with sqlite3.connect(data_db_path(chat)) as conn:  # p-1, h-1, p-2 and now p-3
        columns = [row[1] for row in conn.execute("PRAGMA table_info(messages)") if not row[5]]
        kept = ", ".join("'p-3'" if name == "external_id" else name for name in columns)
        conn.execute(f"INSERT INTO messages ({', '.join(columns)}) SELECT {kept} FROM messages WHERE external_id = 'p-2'")
    found = marks.quoted(chat, 1, "p-3", "Brave duck")
    assert found is not None and (found.message_id, found.by, found.sent_as) == ("h-1", "hiro", "wa-T")
    said = marks.quoted(chat, 1, "p-3", "The duck sat")
    assert said is not None and (said.message_id, said.by, said.sent_as) == ("p-1", "person", "")


def test_no_quote_for_words_nobody_said_for_the_answered_message_or_a_later_one(chat: Path) -> None:
    assert marks.quoted(chat, 1, "p-2", "the cat") is None
    assert marks.quoted(chat, 1, "p-2", "bakery is closed") is None
    assert marks.quoted(chat, 1, "p-1", "bakery is closed") is None
    assert marks.quoted(chat, 1, "p-2", "Another chat") is None and marks.quoted(chat, 1, "p-2", " 😂 ") is None


def test_several_messages_that_hold_the_words_give_none_unless_one_says_just_that() -> None:
    both = [Marked(1, "a", "person", "the pool is open"), Marked(2, "b", "person", "is the pool open?")]
    assert quoted_among(both, "the pool") is None
    assert quoted_among([*both, Marked(3, "c", "person", "The pool!")], "the pool") == Marked(3, "c", "person", "The pool!")
    assert quoted_among([Marked(1, "a", "person", "poolside")], "pool") is None  # whole words only
    assert quoted_among([Marked(1, "a", "person", "المَطْعَم فاتح")], "المطعم فاتح") is not None  # with and without vowel marks
