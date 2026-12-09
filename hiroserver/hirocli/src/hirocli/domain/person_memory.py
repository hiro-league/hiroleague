"""The two memories Hiro keeps of a person (Hiro Row 1 - Mind B): About you and short-term memory, in data.db.

- **About you:** the lasting facts Hiro knows about a person, in groups with free names (``about_groups``,
  ``about_facts``).
- **Short-term memory:** what is on a person's mind (``short_term_items``): each item happened, is coming or is going
  on, has a weight, and fades by itself.

Both are kept per person (their chat user) and character, as long-term memory is. **Memory extraction is their one
writer** (``services/memory/extraction.py``): it hands its edits to :func:`apply`, which checks each one, writes them
and moves the conversation's bookmark in one transaction; a question of the About you skill's that the person answered
or refused is ended there too (``domain/skill_records.py``). No turn of Hiro's writes here. **The owner corrects them**
on the admin's Memories page (``tools/person_memory.py``): a fact's words or group, a group's name or a merge into
another, an item's fields, and a fact or an item removed. A correction is the owner's word, not the person's: it
never moves the day a fact was said or an item was last spoken of.

**An item's life is code** (:func:`state_of`): the AI judges the day an item stops mattering, and the dates settle the
rest. An item is live until the person says it is over (closed) or the day it stops mattering passes (expired); one
with a date of its own is "outcome not known" once that date has passed, until the person tells how it went or gives
it a new date. Only ``closed`` is stored. Closed and expired items are never read back (:func:`items`), and the daily
sweep removes them (:func:`sweep`).

**A person's short-term memory is held to a size** (:func:`leaving`): past it, the items the person has not spoken of
for the longest time leave, the lightest first among those of one day.

Every day here is the house's, as text (``YYYY-MM-DD``), so days compare as text. Synchronous over short connections:
call it off the loop.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date as Date
from pathlib import Path
from typing import Literal

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from pydantic import BaseModel, Field

from .data_store import data_db_path, ensure_data_db

Kind = Literal["happened", "coming", "going_on"]
Weight = Literal["minor", "normal", "major"]
# Lightest first: the order items of one day leave in
WEIGHTS: tuple[str, ...] = ("minor", "normal", "major")
KINDS: tuple[str, ...] = ("happened", "coming", "going_on")

LIVE, OUTCOME_NOT_KNOWN, CLOSED, EXPIRED = "live", "outcome_not_known", "closed", "expired"

# The longest a group's name, a fact and an item may be: a line each, never a paragraph
MOST_NAME, MOST_FACT, MOST_ITEM = 60, 300, 300

# What became of an edit, as its extraction run keeps it
FACT_ADDED, FACT_CHANGED = "fact_added", "fact_changed"
ITEM_ADDED, ITEM_CHANGED, ITEM_CLOSED, ITEM_LEFT = "item_added", "item_changed", "item_closed", "item_left"
# A question of the About you skill's, ended by what the person said (``domain/skill_records.py``)
ASK_ANSWERED, ASK_REFUSED = "ask_answered", "ask_refused"
NOT_APPLIED = "not_applied"
SHORT_TERM = "Short-term"
ASKED = "Questions asked"


class PersonMemoryError(ValueError):
    """A correction that can't be kept, in words for the person who made it."""


class NotThere(PersonMemoryError):
    """The fact, group or item isn't this person's, or is gone."""


class Fact(BaseModel):
    """One lasting fact about a person."""

    id: int
    fact: str
    said_on: str = ""


class Group(BaseModel):
    """One group of a person's facts, in its place in their list."""

    id: int
    name: str
    facts: list[Fact] = Field(default_factory=list)


class Item(BaseModel):
    """One thing on a person's mind, with its state as of the day it was read."""

    id: int
    kind: Kind
    what: str
    weight: Weight = "normal"
    said_on: str = ""
    last_spoken_of: str = ""
    own_date: str = ""
    matters_until: str = ""
    state: str = LIVE


class FactEdit(BaseModel):
    """Memory extraction's edit of a fact: a new one (no id), or one that changes (its id)."""

    id: int | None = Field(default=None, description="The id of the fact this changes; null for a new fact")
    group: str = Field(description="The heading the fact belongs under: one that fits, or a new one")
    fact: str = Field(description="The fact, in one short line")


class ItemEdit(BaseModel):
    """Memory extraction's edit of an item: a new one (no id), or one that changes (its id), given whole."""

    id: int | None = Field(default=None, description="The id of the item this changes; null for a new item")
    kind: Kind = Field(description="happened, coming or going_on")
    what: str = Field(description="The item, in one short line")
    weight: Weight = Field(default="normal", description="How much it weighs on the person: minor, normal or major")
    own_date: str = Field(default="", description="The item's own day, YYYY-MM-DD, when it has one; else empty")
    matters_until: str = Field(description="The day a close friend would stop bringing it up, YYYY-MM-DD")


class AskEdit(BaseModel):
    """Memory extraction's edit of a question the character asked the person about themselves (an entry of the About
    you skill's record): how it ended. One of the questions listed (its id), or one asked in the exchanges read
    that isn't listed (no id, the question in a few words)."""

    id: int | None = Field(default=None, description="The id of the question, when it is one of the questions "
                                                     "listed; null for a question asked in these exchanges")
    question: str = Field(default="", description="For a question with no id: what was asked, in a few words")
    ended: Literal["answered", "refused"] = Field(description="answered, or refused (they declined or dodged it)")


class Edits(BaseModel):
    """What memory extraction returns: edits only. Nothing new means no edits."""

    facts: list[FactEdit] = Field(default_factory=list, description="Facts to add or change")
    items: list[ItemEdit] = Field(default_factory=list, description="Items to add or change")
    closed_items: list[int] = Field(default_factory=list, description="The ids of the items the person says are over")
    asks: list[AskEdit] = Field(default_factory=list, description="Questions the character asked the person about "
                                                                  "themselves that they answered or refused")


@dataclass(frozen=True)
class Bookmark:
    """Where memory extraction has read a conversation to: moved with the edits, in their transaction."""

    channel_id: int
    last_read_id: str
    last_read_at: str


# -- the rules (pure) ---------------------------------------------------------------------------------------------------


def a_day(value: str) -> str:
    """``value`` as a day (YYYY-MM-DD), "" when it isn't a real one."""
    value = (value or "").strip()
    try:
        return Date.fromisoformat(value).isoformat() if len(value) == 10 else ""
    except ValueError:
        return ""


def state_of(*, closed: bool, own_date: str, matters_until: str, today: str) -> str:
    """An item's state on ``today``. Closed stays closed; the day it stops mattering passed, it is expired; its own
    date passed, its outcome isn't known; else it is live."""
    if closed:
        return CLOSED
    if matters_until and matters_until < today:
        return EXPIRED
    if own_date and own_date < today:
        return OUTCOME_NOT_KNOWN
    return LIVE


def leaving(items: Sequence[Item], size: int) -> list[Item]:
    """The items that leave so that ``items`` (the ones still shown) are within ``size``: those the person has not
    spoken of for the longest time, the lightest first among those of one day, the oldest first among equals."""
    over = len(items) - max(0, size)
    if over <= 0:
        return []
    order = sorted(items, key=lambda i: (i.last_spoken_of, WEIGHTS.index(i.weight), i.id))
    return order[:over]


def _one_line(text: str, most: int) -> str:
    return " ".join((text or "").split())[:most].strip()


# -- reading -----------------------------------------------------------------------------------------------------------


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")  # a group that goes takes its facts (the cascade)
        yield conn


def _about(conn: sqlite3.Connection, user_id: int, character_id: str) -> list[Group]:
    groups = [Group(id=r["id"], name=r["name"]) for r in conn.execute(
        "SELECT id, name FROM about_groups WHERE user_id = ? AND character_id = ? ORDER BY place, id",
        (user_id, character_id))]
    by_id = {g.id: g for g in groups}
    for r in conn.execute(
            "SELECT f.id, f.group_id, f.fact, f.said_on FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
            "WHERE g.user_id = ? AND g.character_id = ? ORDER BY f.id", (user_id, character_id)):
        by_id[r["group_id"]].facts.append(Fact(id=r["id"], fact=r["fact"], said_on=r["said_on"]))
    return groups


def about(workspace_path: Path, user_id: int, character_id: str) -> list[Group]:
    """What Hiro knows about a person: their groups in order, each with its facts."""
    with _connect(workspace_path) as conn:
        return _about(conn, int(user_id), character_id)


def _items(conn: sqlite3.Connection, user_id: int, character_id: str, today: str) -> list[Item]:
    found = []
    for r in conn.execute(
            "SELECT * FROM short_term_items WHERE user_id = ? AND character_id = ? AND closed = 0 "
            "ORDER BY last_spoken_of DESC, id DESC", (user_id, character_id)):
        state = state_of(closed=False, own_date=r["own_date"], matters_until=r["matters_until"], today=today)
        if state != EXPIRED:
            found.append(Item(id=r["id"], kind=r["kind"], what=r["what"], weight=r["weight"], said_on=r["said_on"],
                              last_spoken_of=r["last_spoken_of"], own_date=r["own_date"],
                              matters_until=r["matters_until"], state=state))
    return found


def items(workspace_path: Path, user_id: int, character_id: str, today: str) -> list[Item]:
    """What is on a person's mind on ``today``: the items that are live or whose outcome isn't known, the last spoken
    of first. A closed or expired item is never among them."""
    with _connect(workspace_path) as conn:
        return _items(conn, int(user_id), character_id, today)


# -- writing: memory extraction's edits --------------------------------------------------------------------------------


def _done(kind: str, where: str, what: str, before: str = "", why: str = "") -> dict[str, str]:
    """One edit as its extraction run keeps it: what became of it, where, what it says now and what it said before."""
    return {"kind": kind, "where": where, "what": what, "before": before, "why": why}


def _group_id(conn: sqlite3.Connection, user_id: int, character_id: str, name: str, now: str) -> int:
    """The person's group called ``name`` (whatever its case), made at the end of their list when they have none."""
    row = conn.execute(
        "SELECT id FROM about_groups WHERE user_id = ? AND character_id = ? AND name = ? COLLATE NOCASE",
        (user_id, character_id, name)).fetchone()
    if row is not None:
        return int(row["id"])
    place = conn.execute("SELECT COALESCE(MAX(place), 0) + 1 FROM about_groups WHERE user_id = ? AND character_id = ?",
                         (user_id, character_id)).fetchone()[0]
    return int(conn.execute(
        "INSERT INTO about_groups (user_id, character_id, name, place, created_at) VALUES (?,?,?,?,?)",
        (user_id, character_id, name, place, now)).lastrowid or 0)


def _drop_empty_groups(conn: sqlite3.Connection, user_id: int, character_id: str) -> None:
    """A group is kept while it holds a fact: one a change emptied goes."""
    conn.execute("DELETE FROM about_groups WHERE user_id = ? AND character_id = ? AND id NOT IN "
                 "(SELECT group_id FROM about_facts)", (user_id, character_id))


def _apply_fact(conn: sqlite3.Connection, user_id: int, character_id: str, edit: FactEdit, day: str,
                now: str) -> dict[str, str]:
    name, fact = _one_line(edit.group, MOST_NAME), _one_line(edit.fact, MOST_FACT)
    if not name or not fact:
        return _done(NOT_APPLIED, name, fact, why="a fact needs its words and a group")
    if edit.id is None:
        group = _group_id(conn, user_id, character_id, name, now)
        same = conn.execute("SELECT 1 FROM about_facts WHERE group_id = ? AND fact = ? COLLATE NOCASE",
                            (group, fact)).fetchone()
        if same is not None:
            return _done(NOT_APPLIED, name, fact, why="already known")
        conn.execute("INSERT INTO about_facts (group_id, fact, said_on, created_at, updated_at) VALUES (?,?,?,?,?)",
                     (group, fact, day, now, now))
        return _done(FACT_ADDED, name, fact)
    row = conn.execute(
        "SELECT f.fact, g.name FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
        "WHERE f.id = ? AND g.user_id = ? AND g.character_id = ?", (edit.id, user_id, character_id)).fetchone()
    if row is None:
        return _done(NOT_APPLIED, name, fact, why=f"no fact {edit.id} of this person's")
    group = _group_id(conn, user_id, character_id, name, now)
    conn.execute("UPDATE about_facts SET group_id = ?, fact = ?, said_on = ?, updated_at = ? WHERE id = ?",
                 (group, fact, day, now, edit.id))
    before = row["fact"] if row["name"].lower() == name.lower() else f'{row["name"]}: {row["fact"]}'
    return _done(FACT_CHANGED, name, fact, before=before)


def _item_line(kind: str, weight: str, what: str, own_date: str, matters_until: str) -> str:
    """An item in one line, for its run's record."""
    dated = f"{own_date} · " if own_date else ""
    return f"{dated}{kind} · {weight} · {what} (until {matters_until})"


def _apply_item(conn: sqlite3.Connection, user_id: int, character_id: str, edit: ItemEdit, day: str, today: str,
                now: str) -> dict[str, str]:
    what = _one_line(edit.what, MOST_ITEM)
    own, until = a_day(edit.own_date), a_day(edit.matters_until)
    if not what:
        return _done(NOT_APPLIED, SHORT_TERM, what, why="an item needs its words")
    if (edit.own_date or "").strip() and not own:
        return _done(NOT_APPLIED, SHORT_TERM, what, why=f"its own date isn't a day: {edit.own_date!r}")
    if not until:
        return _done(NOT_APPLIED, SHORT_TERM, what, why=f"the day it stops mattering isn't a day: "
                                                        f"{edit.matters_until!r}")
    # An item matters at least until its own day: before it, nothing could be asked about how it went
    until = max(until, own)
    if until < today:
        return _done(NOT_APPLIED, SHORT_TERM, what, why=f"it stopped mattering {until}")
    line = _item_line(edit.kind, edit.weight, what, own, until)
    if edit.id is None:
        conn.execute(
            "INSERT INTO short_term_items (user_id, character_id, kind, what, weight, said_on, last_spoken_of, "
            "own_date, matters_until, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, character_id, edit.kind, what, edit.weight, day, day, own, until, now, now))
        return _done(ITEM_ADDED, SHORT_TERM, line)
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ?",
                       (edit.id, user_id, character_id)).fetchone()
    if row is None or state_of(closed=bool(row["closed"]), own_date=row["own_date"],
                               matters_until=row["matters_until"], today=today) in (CLOSED, EXPIRED):
        return _done(NOT_APPLIED, SHORT_TERM, line, why=f"no item {edit.id} on this person's mind")
    # Changed in place: the same item with its new date, words, weight or last day. The person spoke of it today.
    conn.execute(
        "UPDATE short_term_items SET kind = ?, what = ?, weight = ?, own_date = ?, matters_until = ?, "
        "last_spoken_of = ?, updated_at = ? WHERE id = ?", (edit.kind, what, edit.weight, own, until, day, now, edit.id))
    return _done(ITEM_CHANGED, SHORT_TERM, line,
                 before=_item_line(row["kind"], row["weight"], row["what"], row["own_date"], row["matters_until"]))


def _close_item(conn: sqlite3.Connection, user_id: int, character_id: str, item_id: int, now: str) -> dict[str, str]:
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ? "
                       "AND closed = 0", (item_id, user_id, character_id)).fetchone()
    if row is None:
        return _done(NOT_APPLIED, SHORT_TERM, f"close item {item_id}", why=f"no open item {item_id} of this person's")
    conn.execute("UPDATE short_term_items SET closed = 1, updated_at = ? WHERE id = ?", (now, item_id))
    return _done(ITEM_CLOSED, SHORT_TERM, row["what"])


def _apply_ask(conn: sqlite3.Connection, user_id: int, character_id: str, edit: AskEdit, now: str) -> dict[str, str]:
    """End a question of the About you skill's as the person answered or refused it: the open entry it names, or one
    kept whole for a question asked and ended in the exchanges read."""
    from . import skill_records

    kind = ASK_ANSWERED if edit.ended == skill_records.ANSWERED else ASK_REFUSED
    if edit.id is not None:
        what = skill_records.end_in(conn, user_id, character_id, skill_records.ABOUT_YOU, int(edit.id), edit.ended, now)
        if what is None:
            return _done(NOT_APPLIED, ASKED, f"close question {edit.id}",
                         why=f"no open question {edit.id} of this person's")
        return _done(kind, ASKED, what)
    question = _one_line(edit.question, MOST_ITEM)
    if not question:
        return _done(NOT_APPLIED, ASKED, "a question with no id", why="it doesn't say what was asked")
    if not skill_records.keep_ended_in(conn, user_id, character_id, skill_records.ABOUT_YOU, question, edit.ended, now):
        return _done(NOT_APPLIED, ASKED, question, why="it is kept already")
    return _done(kind, ASKED, question)


def apply(workspace_path: Path, user_id: int, character_id: str, edits: Edits, *, day: str, today: str, size: int,
          most_new: int, bookmark: Bookmark | None = None) -> list[dict[str, str]]:
    """Write memory extraction's edits for one person and character, and move the conversation's ``bookmark``, in one
    transaction. Answers what became of each edit, for the run's record.

    ``day`` is the day of the exchanges the edits come from: a new or changed item was last spoken of then, and a
    fact was said then. ``today`` settles each item's state. An edit that can't be applied (an id that isn't this
    person's, a day that isn't one) is left out with its reason, and the others are applied. A run's new items are
    held to ``most_new``, the heaviest kept; then the person's short-term memory is held to ``size``
    (:func:`leaving`). A question of the About you skill's that the person answered or refused is ended in the same
    transaction as the facts it gave (:func:`_apply_ask`)."""
    user_id, now = int(user_id), utc_iso(utc_now())
    done: list[dict[str, str]] = []
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for fact in edits.facts:
            done.append(_apply_fact(conn, user_id, character_id, fact, day, now))
        _drop_empty_groups(conn, user_id, character_id)
        # The new items a run may add: the heaviest, in the order given among equals
        new = sorted((i for i, e in enumerate(edits.items) if e.id is None),
                     key=lambda i: -WEIGHTS.index(edits.items[i].weight))
        past = set(new[max(0, most_new):])
        for index, item in enumerate(edits.items):
            if index in past:
                done.append(_done(NOT_APPLIED, SHORT_TERM, _one_line(item.what, MOST_ITEM),
                                  why=f"past the {most_new} new items of one run"))
                continue
            done.append(_apply_item(conn, user_id, character_id, item, day, today, now))
        for item_id in edits.closed_items:
            done.append(_close_item(conn, user_id, character_id, int(item_id), now))
        for ask in edits.asks:
            done.append(_apply_ask(conn, user_id, character_id, ask, now))
        for gone in leaving(_items(conn, user_id, character_id, today), size):
            conn.execute("DELETE FROM short_term_items WHERE id = ?", (gone.id,))
            done.append(_done(ITEM_LEFT, SHORT_TERM, gone.what, why=f"short-term memory holds {size} items"))
        if bookmark is not None:
            from .memory_ingest_cursor import read_to_in

            read_to_in(conn, bookmark.channel_id, last_read_id=bookmark.last_read_id,
                       last_read_at=bookmark.last_read_at)
        conn.commit()
    return done


# -- writing: the owner's corrections ----------------------------------------------------------------------------------


def _words(text: str, most: int, what: str) -> str:
    """The owner's words as one line; refused when empty or longer than ``most`` (never cut without a word)."""
    line = " ".join((text or "").split())
    if not line:
        raise PersonMemoryError(f"{what} needs its words.")
    if len(line) > most:
        raise PersonMemoryError(f"{what} is one line of at most {most} characters.")
    return line


def _fact_of(conn: sqlite3.Connection, user_id: int, character_id: str, fact_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT f.id, f.group_id, f.fact FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
        "WHERE f.id = ? AND g.user_id = ? AND g.character_id = ?", (fact_id, user_id, character_id)).fetchone()
    if row is None:
        raise NotThere("This fact is no longer there.")
    return row


def _group_of(conn: sqlite3.Connection, user_id: int, character_id: str, group_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT id, name FROM about_groups WHERE id = ? AND user_id = ? AND character_id = ?",
                       (group_id, user_id, character_id)).fetchone()
    if row is None:
        raise NotThere("This group is no longer there.")
    return row


def correct_fact(workspace_path: Path, user_id: int, character_id: str, fact_id: int, *, fact: str,
                 group: str) -> None:
    """The owner's correction of one fact: its words, and the group it belongs to (made when the person has none of
    that name). The group it left goes when that emptied it."""
    user_id, now = int(user_id), utc_iso(utc_now())
    words, name = _words(fact, MOST_FACT, "A fact"), _words(group, MOST_NAME, "A group's name")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _fact_of(conn, user_id, character_id, fact_id)
        to = _group_id(conn, user_id, character_id, name, now)
        same = conn.execute("SELECT 1 FROM about_facts WHERE group_id = ? AND fact = ? COLLATE NOCASE AND id != ?",
                            (to, words, fact_id)).fetchone()
        if same is not None:
            raise PersonMemoryError(f"{name} already holds this fact.")
        conn.execute("UPDATE about_facts SET group_id = ?, fact = ?, updated_at = ? WHERE id = ?",
                     (to, words, now, fact_id))
        _drop_empty_groups(conn, user_id, character_id)
        conn.commit()


def remove_fact(workspace_path: Path, user_id: int, character_id: str, fact_id: int) -> None:
    """Remove one fact: Hiro no longer knows it. Its group goes when that emptied it."""
    user_id = int(user_id)
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _fact_of(conn, user_id, character_id, fact_id)
        conn.execute("DELETE FROM about_facts WHERE id = ?", (fact_id,))
        _drop_empty_groups(conn, user_id, character_id)
        conn.commit()


def rename_group(workspace_path: Path, user_id: int, character_id: str, group_id: int, name: str) -> None:
    """Give one of the person's groups another name. A name another group of theirs has is refused: that is a merge."""
    user_id, name = int(user_id), _words(name, MOST_NAME, "A group's name")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _group_of(conn, user_id, character_id, group_id)
        taken = conn.execute(
            "SELECT 1 FROM about_groups WHERE user_id = ? AND character_id = ? AND name = ? COLLATE NOCASE AND id != ?",
            (user_id, character_id, name, group_id)).fetchone()
        if taken is not None:
            raise PersonMemoryError(f"There is already a group called {name}: merge into it instead.")
        conn.execute("UPDATE about_groups SET name = ? WHERE id = ?", (name, group_id))
        conn.commit()


def merge_group(workspace_path: Path, user_id: int, character_id: str, group_id: int, into_id: int) -> None:
    """Move every fact of one group into another of the person's, and remove the emptied group. A fact the other
    group already holds is kept once."""
    user_id, now = int(user_id), utc_iso(utc_now())
    if int(group_id) == int(into_id):
        raise PersonMemoryError("A group can't be merged into itself.")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _group_of(conn, user_id, character_id, group_id)
        _group_of(conn, user_id, character_id, into_id)
        conn.execute("DELETE FROM about_facts WHERE group_id = ? AND fact COLLATE NOCASE IN "
                     "(SELECT fact FROM about_facts WHERE group_id = ?)", (group_id, into_id))
        conn.execute("UPDATE about_facts SET group_id = ?, updated_at = ? WHERE group_id = ?",
                     (into_id, now, group_id))
        conn.execute("DELETE FROM about_groups WHERE id = ?", (group_id,))
        conn.commit()


def _item_of(conn: sqlite3.Connection, user_id: int, character_id: str, item_id: int, today: str) -> sqlite3.Row:
    """One of the items the person's list shows on ``today``: a closed or expired one is gone."""
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ?",
                       (item_id, user_id, character_id)).fetchone()
    if row is None or state_of(closed=bool(row["closed"]), own_date=row["own_date"],
                               matters_until=row["matters_until"], today=today) in (CLOSED, EXPIRED):
        raise NotThere("This item is no longer there.")
    return row


def correct_item(workspace_path: Path, user_id: int, character_id: str, item_id: int, *, kind: str, what: str,
                 weight: str, own_date: str, matters_until: str, today: str) -> None:
    """The owner's correction of one item: its words, kind, weight, its own date ("" for none) and the day it stops
    mattering. The day the person last spoke of it stays."""
    user_id, now = int(user_id), utc_iso(utc_now())
    words = _words(what, MOST_ITEM, "An item")
    if kind not in KINDS:
        raise PersonMemoryError("An item happened, is coming or is going on.")
    if weight not in WEIGHTS:
        raise PersonMemoryError("An item's weight is minor, normal or major.")
    own, until = a_day(own_date), a_day(matters_until)
    if (own_date or "").strip() and not own:
        raise PersonMemoryError("The item's date isn't a day.")
    if not until:
        raise PersonMemoryError("The day the item stops mattering isn't a day.")
    # As memory extraction's own items: it matters at least until its own day
    until = max(until, own)
    if until < today:
        raise PersonMemoryError("The day it stops mattering has passed: delete the item instead.")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _item_of(conn, user_id, character_id, item_id, today)
        conn.execute("UPDATE short_term_items SET kind = ?, what = ?, weight = ?, own_date = ?, matters_until = ?, "
                     "updated_at = ? WHERE id = ?", (kind, words, weight, own, until, now, item_id))
        conn.commit()


def remove_item(workspace_path: Path, user_id: int, character_id: str, item_id: int, today: str) -> None:
    """Remove one item: Hiro no longer has it in mind."""
    user_id = int(user_id)
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _item_of(conn, user_id, character_id, item_id, today)
        conn.execute("DELETE FROM short_term_items WHERE id = ?", (item_id,))
        conn.commit()


def sweep(workspace_path: Path, today: str) -> int:
    """Remove every closed item and every item whose day has passed, of every person; answers how many went."""
    with _connect(workspace_path) as conn:
        gone = conn.execute(
            "DELETE FROM short_term_items WHERE closed = 1 OR (matters_until != '' AND matters_until < ?)",
            (today,)).rowcount
        conn.commit()
    return int(gone)


__all__ = [
    "CLOSED", "EXPIRED", "FACT_ADDED", "FACT_CHANGED", "ITEM_ADDED", "ITEM_CHANGED", "ITEM_CLOSED", "ITEM_LEFT",
    "KINDS", "LIVE", "NOT_APPLIED", "OUTCOME_NOT_KNOWN", "WEIGHTS", "Bookmark", "Edits", "Fact", "FactEdit", "Group",
    "Item", "ItemEdit", "NotThere", "PersonMemoryError", "a_day", "about", "apply", "correct_fact", "correct_item",
    "items", "leaving", "merge_group", "remove_fact", "remove_item", "rename_group", "state_of", "sweep",
]
