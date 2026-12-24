"""The kinds of message Hiro sends a person, declared once, and the one mark each kept message carries (Ground B,
phase 8).

Every message Hiro sends goes through the one way to speak (``runtime/speak.py``), which keeps it in the person's
conversation with one mark in its metadata (:data:`SAID_KEY`: its kind, who asked, what about, Mind B's stamp). A new
kind of message is one entry in :data:`KINDS`: no code branches on a kind's name. The readers of the chat read the
mark through the helpers below: the turn's history and memory (:func:`in_history`, :func:`label_of`), the permission
gate's count of what Hiro started (:data:`STARTED_KINDS`), and the pages that show a chat (:data:`ON_PAGES_SQL`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .reply_delivery import REFUSED

# The one mark on every message Hiro sends: {"kind", "by", "about", "why", "stamp", "code"}
SAID_KEY = "said"

# Who asks Hiro to speak
BY_TURN = "turn"  # the conversation turn: Hiro's reply
BY_HIRO = "hiro"  # Hiro, on his own: a reminder, a check-in, a conversation he starts
BY_HOUSE = "house"  # the house: notices, a reply that never ran
BY_OWNER = "owner"  # the owner, from the admin
# An app asks by its own name ("HomeHiro")

# Ways out
WRITTEN_ON = "written_on"  # the channel the person wrote on, through its send line (a reply)
APP = "app"  # the device app's chat
WHATSAPP = "whatsapp"

# Which WhatsApp number a kind goes to
TO_CHOSEN = "chosen"  # the person's, when they chose to have reminders on WhatsApp
TO_ALWAYS = "always"  # the person's, whatever that choice

# The AI uses a kind's wording is spent under
USE_STARTED = "hiro_started"  # the permission gate's most-spent limit reads it back
USE_NOTIFY = "notify"

_STARTED_WRITE_AS = (
    "Write a short message to {name}, started by you (they did not just write to you). {instruction}\n\n"
    # Seen with real AI: told the reminder's notes, the character recited them (how long it stays worth saying, what
    # done looks like) in a long list. The notes are for understanding; the message says what matters, briefly.
    "Say it the way a friend would, in a sentence or two for each thing. A reminder's notes are there for you to "
    "understand it: never repeat what they say about timing, what done looks like or how important it is. Add no "
    "fact."
)
# Its last sentence when the character answers in plain words; with its feelings on the call carries the answer's
# form instead (Hiro Row 1 - Body), and the two would contradict
_STARTED_PLAIN_ENDING = "Reply with the message only."
# An app's facts, the character's words
_APP_WRITE_AS = (
    "Write a short WhatsApp message to {name} that tells them the following, in your own "
    "voice and words. Keep every fact and add none. Reply with the message only.\n\n"
    "What to tell: {instruction}"
)


@dataclass(frozen=True)
class Kind:
    """A kind of message Hiro sends, declared once.

    ``label`` is how Hiro's history names one that wasn't a reply ("a reminder"); ``in_history`` whether the turn's
    history and memory show it (the house's notices don't); ``started`` whether it counts as something Hiro started
    (the permission gate's limits count those); ``write_as`` the wording asked of the character ("" = never worded);
    ``ways`` its ways out; ``whatsapp_to`` which number; ``waits`` whether a WhatsApp copy that couldn't go now waits
    for WhatsApp to be back (else it ends not sent); ``cards`` whether the first link in its words arrives as a card
    (what Hiro says himself); ``feels`` whether its wording names a feeling beside the words
    while the character's feelings are on (Hiro Row 1 - Body), and ``plain_ending`` the sentence that closes its
    wording when the character answers in plain words; ``whatsapp_mark`` what its WhatsApp copy starts with, so nobody
    takes it for Hiro's words; ``on_pages`` whether the pages that show the chat list it (its row is kept either way:
    it holds the WhatsApp copy that waits)."""

    name: str
    label: str
    by: str
    in_history: bool
    ways: tuple[str, ...]
    started: bool = False
    write_as: str = ""
    use: str = ""
    whatsapp_to: str = TO_ALWAYS
    waits: bool = False
    feels: bool = False
    plain_ending: str = ""
    cards: bool = False
    whatsapp_mark: str = ""
    on_pages: bool = True


REPLY = Kind("reply", "", BY_TURN, in_history=True, ways=(WRITTEN_ON,), cards=True)
NEVER_RAN = Kind("never_ran", "a reply that never ran", BY_HOUSE, in_history=False, ways=(WRITTEN_ON,))
MISSED_NOTICE = Kind("missed_notice", "the missed-messages notice", BY_HOUSE, in_history=False, ways=(WRITTEN_ON,))
REMINDER = Kind("reminder", "a reminder", BY_HIRO, in_history=True, ways=(APP, WHATSAPP), started=True,
                write_as=_STARTED_WRITE_AS, use=USE_STARTED, whatsapp_to=TO_CHOSEN, waits=True, feels=True,
                plain_ending=_STARTED_PLAIN_ENDING, cards=True)
CHECK_IN = Kind("check_in", "a check-in", BY_HIRO, in_history=True, ways=(APP, WHATSAPP), started=True,
                write_as=_STARTED_WRITE_AS, use=USE_STARTED, whatsapp_to=TO_CHOSEN, waits=True, feels=True,
                plain_ending=_STARTED_PLAIN_ENDING, cards=True)
# Mind B: it arrives written, with its stamp
STARTED = Kind("started", "I started this", BY_HIRO, in_history=True, ways=(APP, WHATSAPP), started=True,
               whatsapp_to=TO_CHOSEN, waits=True, cards=True)
# Hiro didn't say it, so it is no message in a chat: the pages show what is wrong as a warning (runtime/problems.py),
# and WhatsApp, which has no page, gets the message (Michel, Dec 25, 2026; until there is a way to notify elsewhere)
PART_STATE = Kind("part_state", "a part's state", BY_HOUSE, in_history=False, ways=(WHATSAPP,),
                  whatsapp_mark="System message: ", on_pages=False)
APP_MESSAGE = Kind("app_message", "sent for {by}", "", in_history=True, ways=(WHATSAPP,), write_as=_APP_WRITE_AS,
                   use=USE_NOTIFY)
VOICE_TRY = Kind("voice_try", "the owner's voice try", BY_OWNER, in_history=False, ways=(WHATSAPP,))

KINDS: dict[str, Kind] = {k.name: k for k in (REPLY, NEVER_RAN, MISSED_NOTICE, REMINDER, CHECK_IN, STARTED,
                                               PART_STATE, APP_MESSAGE, VOICE_TRY)}
STARTED_KINDS = tuple(k.name for k in KINDS.values() if k.started)

# The rows of ``messages`` a page that shows a chat lists: all but the kinds kept off the pages
ON_PAGES_SQL = ("coalesce(CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.said.kind') END, '') NOT IN ("
                + ", ".join(f"'{k.name}'" for k in KINDS.values() if not k.on_pages) + ")")


def said_of(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    """A row's mark ({} for a person's message, or a message of Hiro's kept before phase 8 with none)."""
    said = (metadata or {}).get(SAID_KEY)
    return said if isinstance(said, dict) else {}


def in_history(metadata: Mapping[str, Any] | None) -> bool:
    """Whether a message of Hiro's shows in his history and memory: what Hiro says does, the house's notices don't, nor
    a message that was never sent anywhere. A row with no mark (a reply from before phase 8) does."""
    places = (metadata or {}).get("places")
    if isinstance(places, dict) and places and not (metadata or {}).get("sent_to") and all(
            isinstance(p, dict) and p.get("state") == REFUSED for p in places.values()):
        return False  # it never left: Hiro didn't say it
    name = said_of(metadata).get("kind")
    kind = KINDS.get(str(name)) if name else None
    return kind is None or kind.in_history


def label_of(metadata: Mapping[str, Any] | None) -> str:
    """How Hiro's history names a message of his that wasn't a reply ("a reminder", "sent for HomeHiro"); "" for a
    reply."""
    said = said_of(metadata)
    kind = KINDS.get(str(said.get("kind") or ""))
    if kind is None or not kind.label:
        return ""
    return kind.label.format(by=said.get("by") or "an app")


# The marks messages carried before phase 8, each moved once into the one mark (a start-time step of data.db:
# ``data_store.ensure_data_db``, so the deploy's trial runs it on a copy). Only the metadata changes: no row is added or
# removed. Each is (what the row had, the mark it gets), in SQL; a row with a mark already is left as it is.
_HAS = "json_valid(metadata) AND json_extract(metadata, '$.said') IS NULL"
_OLD_MARKS: tuple[tuple[str, str, str], ...] = (
    # A message Hiro started (Mind A): its event kind, why and what about
    ("started_by_hiro",
     "json_extract(metadata, '$.started_by_hiro') IS NOT NULL",
     "json_object('kind', CASE json_extract(metadata, '$.started_by_hiro.kind') WHEN 'due_reminder' THEN 'reminder' "
     "WHEN 'reminder_check_in' THEN 'check_in' ELSE 'started' END, 'by', 'hiro', 'started', json('true'), "
     "'why', coalesce(json_extract(metadata, '$.started_by_hiro.why'), ''), "
     "'about', coalesce(json_extract(metadata, '$.started_by_hiro.about'), ''))"),
    # An app's message to the owner
    ("sent_for",
     "json_extract(metadata, '$.sent_for') IS NOT NULL",
     "json_object('kind', 'app_message', 'by', coalesce(json_extract(metadata, '$.sent_for.extension'), ''))"),
    # The missed-messages notice
    ("notice",
     "json_extract(metadata, '$.notice') IS NOT NULL",
     "json_object('kind', 'missed_notice', 'by', 'house', 'code', json_extract(metadata, '$.notice'))"),
    # A reply that never ran (its code, or true)
    ("never_ran",
     "json_extract(metadata, '$.never_ran') IS NOT NULL",
     "json_object('kind', 'never_ran', 'by', 'house', 'code', CASE json_type(metadata, '$.never_ran') "
     "WHEN 'text' THEN json_extract(metadata, '$.never_ran') ELSE '' END)"),
)
# Hiro's reply (it names its message), and a part's notice (Delivery kept it with where it reached, and no other mark)
_REPLY = ("sender_type = 'agent' AND json_extract(metadata, '$.in_reply_to') IS NOT NULL",
          "json_object('kind', 'reply', 'by', 'turn')")
_PART_STATE = ("sender_type = 'agent' AND json_extract(metadata, '$.in_reply_to') IS NULL "
               "AND json_extract(metadata, '$.sent_to') IS NOT NULL",
               "json_object('kind', 'part_state', 'by', 'house')")


def move_old_marks(conn: Any) -> int:
    """Move the marks from before phase 8 into the one mark, once (idempotent); answers the rows moved. The caller
    commits."""
    moved = 0
    for old, where, said in _OLD_MARKS:
        moved += conn.execute(
            f"UPDATE messages SET metadata = json_remove(json_set(metadata, '$.{SAID_KEY}', json({said})), "  # noqa: S608
            f"'$.{old}') WHERE sender_type = 'agent' AND {_HAS} AND {where}").rowcount
    for where, said in (_REPLY, _PART_STATE):
        moved += conn.execute(
            f"UPDATE messages SET metadata = json_set(metadata, '$.{SAID_KEY}', json({said})) "  # noqa: S608
            f"WHERE {_HAS} AND {where}").rowcount
    return moved


def undo_mark_move(conn: Any) -> int:
    """The reverse step: each moved mark back to the one it was (a reply's and a part notice's mark are only removed).
    The caller commits."""
    back = (
        ("started_by_hiro", "kind IN ('reminder', 'check_in', 'started')",
         "json_object('kind', CASE kind WHEN 'reminder' THEN 'due_reminder' WHEN 'check_in' THEN 'reminder_check_in' "
         "ELSE kind END, 'why', why, 'about', about)"),
        ("sent_for", "kind = 'app_message'", "json_object('extension', by, 'channel', 'whatsapp')"),
        ("notice", "kind = 'missed_notice'", "json_quote(code)"),
        ("never_ran", "kind = 'never_ran'", "CASE WHEN code = '' THEN json('true') ELSE json_quote(code) END"),
    )
    done = 0
    for old, which, value in back:
        sel = (f"(SELECT json_extract(metadata, '$.{SAID_KEY}.kind') AS kind, json_extract(metadata, "
               f"'$.{SAID_KEY}.by') AS by, coalesce(json_extract(metadata, '$.{SAID_KEY}.why'), '') AS why, "
               f"coalesce(json_extract(metadata, '$.{SAID_KEY}.about'), '') AS about, "
               f"coalesce(json_extract(metadata, '$.{SAID_KEY}.code'), '') AS code)")
        done += conn.execute(
            f"UPDATE messages SET metadata = json_set(json_remove(metadata, '$.{SAID_KEY}'), '$.{old}', "  # noqa: S608
            f"(SELECT {value} FROM {sel})) WHERE json_valid(metadata) AND "
            f"(SELECT {which} FROM {sel})").rowcount
    done += conn.execute(f"UPDATE messages SET metadata = json_remove(metadata, '$.{SAID_KEY}') "  # noqa: S608
                         f"WHERE json_valid(metadata) AND json_extract(metadata, '$.{SAID_KEY}') IS NOT NULL").rowcount
    return done

