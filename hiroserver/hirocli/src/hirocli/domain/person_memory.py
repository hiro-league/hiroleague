"""The two memories Hiro keeps of a person (Hiro Row 1 - Mind B): About you and short-term memory, in data.db.

- **What Hiro knows:** the lasting facts about a person, in groups with free names, each group under one skill
  (``about_groups``, ``about_facts``). A fact is kept once, under the skill it fits, and under About you when it fits
  no other. A skill whose file is taken away leaves its facts here, for the owner.
- **Short-term memory:** what is on a person's mind (``short_term_items``): each item happened, is coming or is going
  on, has a weight, and fades by itself.

Both are kept per person (their chat user) and character, as long-term memory is. **Every remembered thing keeps both
voices** (Mind B, phase 9): for the person and for the character, the first day either spoke of it, the last, and on
how many days (:func:`counted`). Days are counted, not messages, and neither voice clears the other. A turn reads
both on the thing's own line (:func:`spoken_words`) and judges for itself: no counter or rule here decides what Hiro
brings up. **Memory extraction is their one writer** (``services/memory/extraction.py``): it hands its edits to
:func:`apply`, which checks each one, writes them and moves the conversation's bookmark in one transaction; a question
a skill asked is kept or ended there too (``domain/skill_records.py``), and so is the line on where a skill's use
stands (``domain/skill_uses.py``). No turn of Hiro's writes here. **The owner corrects them**
on the admin's Memories page (``tools/person_memory.py``): a fact's words, skill or group, a group's name, skill or a
merge into another, an item's fields, and a fact or an item removed. A correction is the owner's word, not the person's: it
never moves either voice's days.

**An item's life is code** (:func:`state_of`): the AI judges the day an item stops mattering, except for one that
happened, which code settles from its weight (:func:`happened_until`); the dates settle the rest. An item is live
until the person says it is over (closed) or the day it stops mattering passes (expired); one that was coming is
"outcome not known" once its own date has passed, until the person tells how it went or gives it a new date. One that
happened, or is going on, has no outcome to wait for: it stays live. Only
``closed`` (with its day) and ``left_on`` are stored. **An item that is over is kept, never read in a turn:** closed,
expired, or left past the size limit, it is out of what Hiro has in mind (:func:`items`) and stays for the owner to
see on the Memories page (:func:`over`), for the owner's ``memory.person.over_kept_days`` after its end; then the
daily sweep removes it (:func:`sweep`). **Memory extraction is shown it too, marked over:** when the person says more
about it, its edit changes that item and puts it back on their mind. An item the owner deletes goes at once.

**A person's short-term memory is held to a size** (:func:`leaving`): past it, the items the person has not spoken of
for the longest time leave, the lightest first among those of one day. One that leaves is kept as left.

Every day here is the house's, as text (``YYYY-MM-DD``), so days compare as text. Synchronous over short connections:
call it off the loop.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date as Date
from datetime import timedelta
from pathlib import Path
from typing import Literal

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from pydantic import BaseModel, Field

from .data_store import data_db_path, ensure_data_db
from .skill_records import ABOUT_YOU

Kind = Literal["happened", "coming", "going_on"]
Weight = Literal["minor", "normal", "major"]
# Lightest first: the order items of one day leave in
WEIGHTS: tuple[str, ...] = ("minor", "normal", "major")
KINDS: tuple[str, ...] = ("happened", "coming", "going_on")

LIVE, OUTCOME_NOT_KNOWN, CLOSED, EXPIRED, LEFT = "live", "outcome_not_known", "closed", "expired", "left"
# The states of an item that is over: out of Hiro's mind, kept for the owner to see and for memory extraction to update
OVER = (CLOSED, EXPIRED, LEFT)

# The longest a group's name, a fact and an item may be: a line each, never a paragraph
MOST_NAME, MOST_FACT, MOST_ITEM = 60, 300, 300

# What became of an edit, as its extraction run keeps it
FACT_ADDED, FACT_CHANGED = "fact_added", "fact_changed"
ITEM_ADDED, ITEM_CHANGED, ITEM_CLOSED, ITEM_LEFT = "item_added", "item_changed", "item_closed", "item_left"
# A question a skill asked: ended by what the person said, or kept as waiting (``domain/skill_records.py``)
ASK_ANSWERED, ASK_REFUSED, ASK_WAITING = "ask_answered", "ask_refused", "ask_waiting"
# The line on where a skill's use stands (``domain/skill_uses.py``)
SKILL_STANDS = "skill_stands"
# Who spoke of a thing the store holds, with nothing new to keep (Mind B, phase 9)
PERSON_SPOKE_OF, CHARACTER_SPOKE_OF = "person_spoke_of", "character_spoke_of"
NOT_APPLIED = "not_applied"
SHORT_TERM = "Short-term"
ASKED = "Questions asked"
SKILLS = "Skills used"

# The two voices on a remembered thing
PERSON, CHARACTER = "person", "character"
Voice = Literal["person", "character"]

# How long something that happened stays on a person's mind, by its weight, from the day they spoke of it: a rule in
# code, so one event is kept as long in every run (the real-AI test kept one a week twice and three weeks once)
HAPPENED_DAYS: dict[str, int] = {"minor": 3, "normal": 7, "major": 21}


class PersonMemoryError(ValueError):
    """A correction that can't be kept, in words for the person who made it."""


class NotThere(PersonMemoryError):
    """The fact, group or item isn't this person's, or is gone."""


class Fact(BaseModel):
    """One lasting fact about a person, with both voices: the person's first day (``said_on``), last day and count of
    days, and the character's."""

    id: int
    fact: str
    said_on: str = ""
    last_spoken_of: str = ""
    person_days: int = 0
    hiro_first: str = ""
    hiro_last: str = ""
    hiro_days: int = 0


class Group(BaseModel):
    """One group of a person's facts, under one skill (its id), in its place in their list."""

    id: int
    name: str
    skill: str = ABOUT_YOU
    facts: list[Fact] = Field(default_factory=list)


class Item(BaseModel):
    """One thing on a person's mind, with its state as of the day it was read, and both voices as a fact has them."""

    id: int
    kind: Kind
    what: str
    weight: Weight = "normal"
    said_on: str = ""
    last_spoken_of: str = ""
    person_days: int = 0
    hiro_first: str = ""
    hiro_last: str = ""
    hiro_days: int = 0
    own_date: str = ""
    matters_until: str = ""
    state: str = LIVE
    # The day it was over (closed, left, or the last day it mattered when it expired); "" while it is on their mind
    ended_on: str = ""


class FactEdit(BaseModel):
    """Memory extraction's edit of a fact: a new one (no id), or one that changes (its id)."""

    id: int | None = Field(default=None, description="The id of the fact this changes; null for a new fact")
    skill: str = Field(description="The skill the fact belongs under, one of those listed")
    group: str = Field(description="The heading the fact belongs under: one that fits, or a new one")
    fact: str = Field(description="The fact, in one short line")
    character_too: bool = Field(default=False, description="True when the character spoke of it too in these "
                                                           "exchanges")


class ItemEdit(BaseModel):
    """Memory extraction's edit of an item: a new one (no id), or one that changes (its id), given whole."""

    id: int | None = Field(default=None, description="The id of the item this changes; null for a new item")
    kind: Kind = Field(description="happened, coming or going_on")
    what: str = Field(description="The item, in one short line")
    weight: Weight = Field(default="normal", description="How much it weighs on the person: minor, normal or major")
    own_date: str = Field(default="", description="The item's own day, YYYY-MM-DD, when it has one; else empty")
    matters_until: str = Field(default="", description="The day a close friend would stop bringing it up, "
                                                       "YYYY-MM-DD; empty for an item that happened")
    character_too: bool = Field(default=False, description="True when the character spoke of it too in these "
                                                           "exchanges")


class AskEdit(BaseModel):
    """Memory extraction's edit of a question the character asked the person about themselves (an entry of a skill's
    record): how it stands. One of the questions listed (its id), answered or refused; or one asked in the exchanges
    read that isn't listed (no id, the question in a few words and its skill)."""

    id: int | None = Field(default=None, description="The id of the question, when it is one of the questions "
                                                     "listed; null for a question asked in these exchanges")
    skill: str = Field(default="", description="For a question with no id: the skill it was asked for, one of those "
                                               "listed")
    question: str = Field(default="", description="For a question with no id: what was asked, in a few words")
    ended: Literal["answered", "refused", "waiting"] = Field(
        description="answered or refused for a question listed; waiting or refused for one with no id")


class Stands(BaseModel):
    """Memory extraction's line on where a use of a skill stands, by the use's id."""

    id: int = Field(description="The id it is listed with")
    where: str = Field(description="One line: what the character was doing or asking, and what is left")


class SpokeOf(BaseModel):
    """Memory extraction's note that one voice spoke of a fact or an item the notes hold, by its id."""

    thing: Literal["fact", "item"] = Field(description="fact or item")
    id: int = Field(description="The id of the fact or the item")
    who: Voice = Field(description="person or character")
    on: str = Field(default="", description="The day of the line that speaks of it, YYYY-MM-DD")


class Edits(BaseModel):
    """What memory extraction returns: edits only. Nothing new means no edits."""

    facts: list[FactEdit] = Field(default_factory=list, description="Facts to add or change")
    items: list[ItemEdit] = Field(default_factory=list, description="Items to add or change")
    closed_items: list[int] = Field(default_factory=list, description="The ids of the items that are called off "
                                                                        "or no longer matter to the person")
    asks: list[AskEdit] = Field(default_factory=list, description="Questions the character asked the person about "
                                                                  "themselves: listed ones they answered or refused, "
                                                                  "and new ones that wait for an answer or that they "
                                                                  "refused")
    stands: list[Stands] = Field(default_factory=list, description="Where each skill used stands, for one that goes on "
                                                                   "or went quiet")
    spoke_of: list[SpokeOf] = Field(default_factory=list, description="Who spoke of which fact or item, with nothing "
                                                                      "to add or change")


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


def state_of(*, kind: str, closed: bool, own_date: str, matters_until: str, today: str, left: bool = False) -> str:
    """An item's state on ``today``. Closed stays closed; one that left past the size limit stays left; the day it
    stops mattering passed, it is expired; one that was coming and whose own date passed, its outcome isn't known; else
    it is live. A fix: one the person told of as happened read "outcome not known" too, and Hiro asked how it went."""
    if closed:
        return CLOSED
    if left:
        return LEFT
    if matters_until and matters_until < today:
        return EXPIRED
    if kind == "coming" and own_date and own_date < today:
        return OUTCOME_NOT_KNOWN
    return LIVE


def counted(first: str, last: str, days: int, day: str) -> tuple[str, str, int]:
    """One voice's first day, last day and count of days once it spoke of a thing on ``day``. Days are counted, not
    messages: a day already counted, or one before the last, changes nothing."""
    if not day or (last and day <= last):
        return first, last, days
    return first or day, day, days + 1


def happened_until(day: str, weight: str) -> str:
    """The day something that happened stops mattering: ``HAPPENED_DAYS`` of its weight after ``day``, the day the
    person spoke of it."""
    from datetime import timedelta

    return (Date.fromisoformat(day) + timedelta(days=HAPPENED_DAYS.get(weight, HAPPENED_DAYS["normal"]))).isoformat()


def short_day(day: str, today: Date) -> str:
    """A stored day as a short date: "Dec 13", with the year when it isn't this one."""
    try:
        when = Date.fromisoformat(day)
    except ValueError:
        return day
    return f"{when.strftime('%b')} {when.day}" + ("" if when.year == today.year else f", {when.year}")


def _voice_words(days: int, first: str, last: str, today: Date) -> str:
    """One voice's days in words: "on 1 day (Dec 13)", "on 4 days, last Dec 17"."""
    if days <= 0 or not last:
        return ""
    if days == 1:
        return f"on 1 day ({short_day(last, today)})"
    return f"on {days} days, last {short_day(last, today)}"


def spoken_days(thing: Fact | Item, voice: Voice, today: Date) -> str:
    """One voice's days on a thing, as a table's cell reads them: "1 day (Dec 13)", "4 days, last Dec 17"; "" when
    that voice never spoke of it on a day counted. Pure."""
    if voice == PERSON:
        return _voice_words(thing.person_days, thing.said_on, thing.last_spoken_of, today).removeprefix("on ")
    return _voice_words(thing.hiro_days, thing.hiro_first, thing.hiro_last, today).removeprefix("on ")


def spoken_words(thing: Fact | Item, *, person: str, character: str, today: Date, short: bool = False) -> str:
    """Who spoke of a thing and when, as a turn reads it on the thing's own line: "Sherif spoke of it on 1 day (Dec 13)
    · you on 4 days, last Dec 17", or, ``short`` (a fact), "Sherif: 2 days, last Dec 17 · you: 2 days, last Dec 17".
    ``person`` and ``character`` name the two voices ("you" when the character reads it). "" when neither spoke of it
    on a day counted. Pure."""
    said = _voice_words(thing.person_days, thing.said_on, thing.last_spoken_of, today)
    hiro = _voice_words(thing.hiro_days, thing.hiro_first, thing.hiro_last, today)
    if not said and not hiro:
        return ""
    if short:
        def part(who: str, words: str) -> str:
            return f"{who}: {words.removeprefix('on ')}" if words else f"{who}: not yet"
        return f"{part(person, said)} · {part(character, hiro)}"
    first = f"{person} spoke of it {said}" if said else f"{person} hasn't spoken of it"
    return f"{first} · {character} {hiro or 'not yet'}"


def leaving(items: Sequence[Item], size: int) -> list[Item]:
    """The items that leave so that ``items`` (the ones still shown) are within ``size``: those the person has not
    spoken of for the longest time, the lightest first among those of one day, the oldest first among equals."""
    over = len(items) - max(0, size)
    if over <= 0:
        return []
    order = sorted(items, key=lambda i: (i.last_spoken_of, WEIGHTS.index(i.weight), i.id))
    return order[:over]


def placed(skill: str, group: str, names: Mapping[str, str]) -> str:
    """Where a fact is, in words: "Media / Films"; the group alone for a skill whose name isn't among ``names``. Pure."""
    return f"{names[skill]} / {group}" if skill in names else group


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
    groups = [Group(id=r["id"], name=r["name"], skill=r["skill"]) for r in conn.execute(
        "SELECT id, name, skill FROM about_groups WHERE user_id = ? AND character_id = ? ORDER BY place, id",
        (user_id, character_id))]
    by_id = {g.id: g for g in groups}
    for r in conn.execute(
            "SELECT f.* FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
            "WHERE g.user_id = ? AND g.character_id = ? ORDER BY f.id", (user_id, character_id)):
        by_id[r["group_id"]].facts.append(Fact(
            id=r["id"], fact=r["fact"], said_on=r["said_on"], last_spoken_of=r["last_spoken_of"],
            person_days=r["person_days"], hiro_first=r["hiro_first"], hiro_last=r["hiro_last"],
            hiro_days=r["hiro_days"]))
    return groups


def about(workspace_path: Path, user_id: int, character_id: str) -> list[Group]:
    """What Hiro knows about a person: their groups in order, whatever their skill, each with its facts."""
    with _connect(workspace_path) as conn:
        return _about(conn, int(user_id), character_id)


def _row_state(row: sqlite3.Row, today: str) -> str:
    return state_of(kind=row["kind"], closed=bool(row["closed"]), own_date=row["own_date"],
                    matters_until=row["matters_until"], today=today, left=bool(row["left_on"]))


def _ended_on(row: sqlite3.Row, state: str) -> str:
    """The day an item that is over ended: the day it was closed (an item closed before that day was kept: the day
    of its last change), the day it left, or the last day it mattered."""
    if state == CLOSED:
        return row["closed_on"] or (row["updated_at"] or "")[:10]
    if state == LEFT:
        return row["left_on"]
    return row["matters_until"] if state == EXPIRED else ""


def _item(row: sqlite3.Row, state: str) -> Item:
    return Item(id=row["id"], kind=row["kind"], what=row["what"], weight=row["weight"], said_on=row["said_on"],
                last_spoken_of=row["last_spoken_of"], person_days=row["person_days"], hiro_first=row["hiro_first"],
                hiro_last=row["hiro_last"], hiro_days=row["hiro_days"], own_date=row["own_date"],
                matters_until=row["matters_until"], state=state, ended_on=_ended_on(row, state))


def _items(conn: sqlite3.Connection, user_id: int, character_id: str, today: str) -> list[Item]:
    found = []
    for r in conn.execute(
            "SELECT * FROM short_term_items WHERE user_id = ? AND character_id = ? AND closed = 0 AND left_on = '' "
            "ORDER BY last_spoken_of DESC, id DESC", (user_id, character_id)):
        state = _row_state(r, today)
        if state != EXPIRED:
            found.append(_item(r, state))
    return found


def items(workspace_path: Path, user_id: int, character_id: str, today: str) -> list[Item]:
    """What is on a person's mind on ``today``: the items that are live or whose outcome isn't known, the last spoken
    of first. An item that is over (closed, expired or left) is never among them: this is what every turn reads."""
    with _connect(workspace_path) as conn:
        return _items(conn, int(user_id), character_id, today)


def over(workspace_path: Path, user_id: int, character_id: str, today: str) -> list[Item]:
    """The person's items that are over on ``today`` (closed, expired or left past the size limit), the last ended
    first: kept for the owner to see and for memory extraction to update, never read in a turn."""
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM short_term_items WHERE user_id = ? AND character_id = ?",
                            (int(user_id), character_id)).fetchall()
    found = [_item(r, s) for r in rows if (s := _row_state(r, today)) in OVER]
    return sorted(found, key=lambda i: (i.ended_on, i.id), reverse=True)


# -- writing: memory extraction's edits --------------------------------------------------------------------------------


def _done(kind: str, where: str, what: str, before: str = "", why: str = "") -> dict[str, str]:
    """One edit as its extraction run keeps it: what became of it, where, what it says now and what it said before."""
    return {"kind": kind, "where": where, "what": what, "before": before, "why": why}


# The columns of each voice: its first day, last day and count of days
_VOICE_COLUMNS = {PERSON: ("said_on", "last_spoken_of", "person_days"),
                  CHARACTER: ("hiro_first", "hiro_last", "hiro_days")}
_TABLES = {"fact": "about_facts", "item": "short_term_items"}


def _spoke(conn: sqlite3.Connection, thing: str, row_id: int, who: str, day: str) -> None:
    """Count ``day`` for one voice on one fact or item (:func:`counted`)."""
    table, (first_col, last_col, days_col) = _TABLES[thing], _VOICE_COLUMNS[who]
    row = conn.execute(f"SELECT {first_col}, {last_col}, {days_col} FROM {table} WHERE id = ?",  # noqa: S608 (fixed names)
                       (row_id,)).fetchone()
    if row is None:
        return
    first, last, days = counted(row[0], row[1], int(row[2]), day)
    conn.execute(f"UPDATE {table} SET {first_col} = ?, {last_col} = ?, {days_col} = ? WHERE id = ?",  # noqa: S608
                 (first, last, days, row_id))


def count_old_days(conn: sqlite3.Connection) -> int:
    """The facts and items kept before the person's days were counted get their count, once (start-up, in data.db's
    own steps): a fact said on one day, an item on one day or on two when it was spoken of again. Answers how many."""
    facts = conn.execute("UPDATE about_facts SET last_spoken_of = said_on, person_days = 1 "
                         "WHERE person_days = 0 AND said_on != ''").rowcount
    items = conn.execute("UPDATE short_term_items SET last_spoken_of = CASE WHEN last_spoken_of = '' THEN said_on "
                         "ELSE last_spoken_of END, person_days = CASE WHEN last_spoken_of IN ('', said_on) THEN 1 "
                         "ELSE 2 END WHERE person_days = 0 AND said_on != ''").rowcount
    return int(facts) + int(items)


def _group_id(conn: sqlite3.Connection, user_id: int, character_id: str, skill: str, name: str, now: str) -> int:
    """The person's group called ``name`` (whatever its case) under ``skill``, made at the end of their list when the
    skill has none."""
    row = conn.execute(
        "SELECT id FROM about_groups WHERE user_id = ? AND character_id = ? AND skill = ? AND name = ? COLLATE NOCASE",
        (user_id, character_id, skill, name)).fetchone()
    if row is not None:
        return int(row["id"])
    place = conn.execute("SELECT COALESCE(MAX(place), 0) + 1 FROM about_groups WHERE user_id = ? AND character_id = ?",
                         (user_id, character_id)).fetchone()[0]
    return int(conn.execute(
        "INSERT INTO about_groups (user_id, character_id, skill, name, place, created_at) VALUES (?,?,?,?,?,?)",
        (user_id, character_id, skill, name, place, now)).lastrowid or 0)


def _drop_empty_groups(conn: sqlite3.Connection, user_id: int, character_id: str) -> None:
    """A group is kept while it holds a fact: one a change emptied goes."""
    conn.execute("DELETE FROM about_groups WHERE user_id = ? AND character_id = ? AND id NOT IN "
                 "(SELECT group_id FROM about_facts)", (user_id, character_id))


def _apply_fact(conn: sqlite3.Connection, user_id: int, character_id: str, edit: FactEdit, day: str, now: str, *,
                fact_skill: Callable[[str, str], str], names: Mapping[str, str]) -> dict[str, str]:
    """A fact added under the skill it fits, or changed by its id, moved to another skill or group included. One whose
    skill is switched off isn't kept."""
    name, fact = _one_line(edit.group, MOST_NAME), _one_line(edit.fact, MOST_FACT)
    if not name or not fact:
        return _done(NOT_APPLIED, name, fact, why="a fact needs its words and a group")
    off = "the skill it would be kept for is switched off"
    if edit.id is None:
        skill = fact_skill(edit.skill, ABOUT_YOU)
        if not skill:
            return _done(NOT_APPLIED, name, fact, why=off)
        where = placed(skill, name, names)
        group = _group_id(conn, user_id, character_id, skill, name, now)
        same = conn.execute("SELECT 1 FROM about_facts WHERE group_id = ? AND fact = ? COLLATE NOCASE",
                            (group, fact)).fetchone()
        if same is not None:
            return _done(NOT_APPLIED, where, fact, why="already known")
        new_id = int(conn.execute(
            "INSERT INTO about_facts (group_id, fact, said_on, last_spoken_of, person_days, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)", (group, fact, day, day, 1 if day else 0, now, now)).lastrowid or 0)
        if edit.character_too:
            _spoke(conn, "fact", new_id, CHARACTER, day)
        return _done(FACT_ADDED, where, fact)
    row = conn.execute(
        "SELECT f.fact, g.name, g.skill FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
        "WHERE f.id = ? AND g.user_id = ? AND g.character_id = ?", (edit.id, user_id, character_id)).fetchone()
    if row is None:
        return _done(NOT_APPLIED, name, fact, why=f"no fact {edit.id} of this person's")
    # A skill it doesn't name, or names wrongly, moves nothing: the fact stays under its own
    skill = fact_skill(edit.skill, row["skill"])
    if not skill:
        return _done(NOT_APPLIED, name, fact, why=off)
    group = _group_id(conn, user_id, character_id, skill, name, now)
    # The person spoke of it: their day is counted, and the first day it was said stays
    conn.execute("UPDATE about_facts SET group_id = ?, fact = ?, updated_at = ? WHERE id = ?",
                 (group, fact, now, edit.id))
    _spoke(conn, "fact", edit.id, PERSON, day)
    if edit.character_too:
        _spoke(conn, "fact", edit.id, CHARACTER, day)
    stayed = (row["skill"], row["name"].lower()) == (skill, name.lower())
    before = row["fact"] if stayed else f'{placed(row["skill"], row["name"], names)}: {row["fact"]}'
    return _done(FACT_CHANGED, placed(skill, name, names), fact, before=before)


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
    if edit.kind == "happened" and a_day(day):
        # Fix: how long something that happened matters varied between runs; a rule in code settles it
        until = happened_until(day, edit.weight)
    if not until:
        return _done(NOT_APPLIED, SHORT_TERM, what, why=f"the day it stops mattering isn't a day: "
                                                        f"{edit.matters_until!r}")
    # An item matters at least until its own day: before it, nothing could be asked about how it went
    until = max(until, own)
    if until < today:
        return _done(NOT_APPLIED, SHORT_TERM, what, why=f"it stopped mattering {until}")
    line = _item_line(edit.kind, edit.weight, what, own, until)
    if edit.id is None:
        new_id = int(conn.execute(
            "INSERT INTO short_term_items (user_id, character_id, kind, what, weight, said_on, last_spoken_of, "
            "person_days, own_date, matters_until, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, character_id, edit.kind, what, edit.weight, day, day, 1 if day else 0, own, until, now,
             now)).lastrowid or 0)
        if edit.character_too:
            _spoke(conn, "item", new_id, CHARACTER, day)
        return _done(ITEM_ADDED, SHORT_TERM, line)
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ?",
                       (edit.id, user_id, character_id)).fetchone()
    if row is None:
        return _done(NOT_APPLIED, SHORT_TERM, line, why=f"no item {edit.id} of this person's")
    # Changed in place: the same item with its new date, words, weight or last day. The person spoke of it that day.
    # One that was over is back on their mind (a fix: a trip told about once it was over became a second item, dated
    # the day it was told).
    conn.execute(
        "UPDATE short_term_items SET kind = ?, what = ?, weight = ?, own_date = ?, matters_until = ?, closed = 0, "
        "closed_on = '', left_on = '', updated_at = ? WHERE id = ?",
        (edit.kind, what, edit.weight, own, until, now, edit.id))
    _spoke(conn, "item", edit.id, PERSON, day)
    if edit.character_too:
        _spoke(conn, "item", edit.id, CHARACTER, day)
    return _done(ITEM_CHANGED, SHORT_TERM, line,
                 before=_item_line(row["kind"], row["weight"], row["what"], row["own_date"], row["matters_until"]))


def _close_item(conn: sqlite3.Connection, user_id: int, character_id: str, item_id: int, today: str,
                now: str) -> dict[str, str]:
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ?",
                       (item_id, user_id, character_id)).fetchone()
    # One that is over keeps the day it ended: closed again, it would be kept, and shown, from today
    if row is None or _row_state(row, today) in OVER:
        return _done(NOT_APPLIED, SHORT_TERM, f"close item {item_id}", why=f"no open item {item_id} of this person's")
    conn.execute("UPDATE short_term_items SET closed = 1, closed_on = ?, updated_at = ? WHERE id = ?",
                 (today, now, item_id))
    return _done(ITEM_CLOSED, SHORT_TERM, row["what"])


def _own_or_about_you(_named: str, otherwise: str) -> str:
    return otherwise


def _apply_ask(conn: sqlite3.Connection, user_id: int, character_id: str, edit: AskEdit, now: str, *,
               ask_skill: Callable[[str, str], str], asked_at: str) -> dict[str, str]:
    """A question a skill asked: end the open entry it names, as the person answered or refused it, or keep one asked
    in the exchanges read under the skill it names, ended or still waiting."""
    from . import skill_records

    kinds = {skill_records.ANSWERED: ASK_ANSWERED, skill_records.REFUSED: ASK_REFUSED, skill_records.WAITING: ASK_WAITING}
    if edit.id is not None:
        if edit.ended == skill_records.WAITING:
            return _done(NOT_APPLIED, ASKED, f"question {edit.id}", why="it waits already")
        what = skill_records.end_in(conn, user_id, character_id, int(edit.id), edit.ended, now)
        if what is None:
            return _done(NOT_APPLIED, ASKED, f"close question {edit.id}",
                         why=f"no open question {edit.id} of this person's")
        return _done(kinds[edit.ended], ASKED, what)
    question = _one_line(edit.question, MOST_ITEM)
    if not question:
        return _done(NOT_APPLIED, ASKED, "a question with no id", why="it doesn't say what was asked")
    skill = ask_skill(edit.skill, ABOUT_YOU)
    if not skill:
        return _done(NOT_APPLIED, ASKED, question, why="the skill it would be kept for is switched off")
    if edit.ended == skill_records.WAITING:
        kept = skill_records.keep_waiting_in(conn, user_id, character_id, skill, question, asked_at)
    else:
        kept = skill_records.keep_ended_in(conn, user_id, character_id, skill, question, edit.ended, now)
    if not kept:
        return _done(NOT_APPLIED, ASKED, question, why="it is kept already")
    return _done(kinds[edit.ended], ASKED, question)


def _apply_stands(conn: sqlite3.Connection, user_id: int, character_id: str, edit: Stands) -> dict[str, str]:
    """Where a use of a skill stands. One Hiro left keeps Hiro's own note (a fix: a run that read the exchanges
    before Hiro left the skill, and wrote after, would have put its line over it)."""
    from . import skill_uses

    where = " ".join(edit.where.split())
    if not where:
        return _done(NOT_APPLIED, SKILLS, f"use {edit.id}", why="it doesn't say where it stopped")
    if skill_uses.stands_in(conn, user_id, character_id, edit.id, where) is None:
        return _done(NOT_APPLIED, SKILLS, where, why=f"no use {edit.id} of this person's, or the character left it")
    return _done(SKILL_STANDS, SKILLS, where)


def _apply_spoke_of(conn: sqlite3.Connection, user_id: int, character_id: str, edit: SpokeOf, day: str,
                    today: str, names: Mapping[str, str]) -> dict[str, str]:
    """Count the day one voice spoke of a fact or an item of this person's, with nothing new to keep."""
    kind = PERSON_SPOKE_OF if edit.who == PERSON else CHARACTER_SPOKE_OF
    if edit.thing == "fact":
        row = conn.execute(
            "SELECT f.fact AS what, g.name AS place, g.skill FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
            "WHERE f.id = ? AND g.user_id = ? AND g.character_id = ?", (edit.id, user_id, character_id)).fetchone()
        if row is None:
            return _done(NOT_APPLIED, "", f"fact {edit.id}", why=f"no fact {edit.id} of this person's")
        where = placed(row["skill"], row["place"], names)
    else:
        row = conn.execute("SELECT kind, what, closed, left_on, own_date, matters_until FROM short_term_items "
                           "WHERE id = ? AND user_id = ? AND character_id = ?",
                           (edit.id, user_id, character_id)).fetchone()
        if row is None or _row_state(row, today) in OVER:
            return _done(NOT_APPLIED, SHORT_TERM, f"item {edit.id}", why=f"no item {edit.id} on this person's mind")
        where = SHORT_TERM
    _spoke(conn, edit.thing, edit.id, edit.who, day)
    return _done(kind, where, row["what"])


def spoken_on(on: str, *, since: str, day: str) -> str:
    """The day a mention is counted on: the day of its line, when it is a day within the exchanges read (``since``
    to ``day``); else ``day``, the last of them. Pure."""
    when = a_day(on)
    return when if when and (not since or since <= when) and when <= day else day


def apply(workspace_path: Path, user_id: int, character_id: str, edits: Edits, *, day: str, today: str, size: int,
          most_new: int, bookmark: Bookmark | None = None, since: str = "",
          fact_skill: Callable[[str, str], str] = _own_or_about_you,
          ask_skill: Callable[[str, str], str] = _own_or_about_you, names: Mapping[str, str] | None = None,
          asked_at: str = "") -> list[dict[str, str]]:
    """Write memory extraction's edits for one person and character, and move the conversation's ``bookmark``, in one
    transaction. Answers what became of each edit, for the run's record.

    ``day`` is the day of the exchanges the edits come from (the last of them, ``since`` the first): a fact or an
    item added or changed was spoken of by the person then, and each ``spoke_of`` counts the day of its own line
    (:func:`spoken_on`, :func:`counted`). ``today`` settles each item's
    state. An edit that can't be applied (an id that isn't this person's, a day that isn't one) is left out with its
    reason, and the others are applied. A run's new items are held to ``most_new``, the heaviest kept; then the
    person's short-term memory is held to ``size``
    (:func:`leaving`). A question a skill asked is kept or ended in the same transaction as the facts it gave
    (:func:`_apply_ask`), and so is where a skill's use stands; ``asked_at`` is when a new one that waits was asked.

    ``fact_skill`` (a fact) and ``ask_skill`` (a question) answer the id of the skill a name the run gave stands for,
    else the one handed beside it (About you for something new, its own for a fact kept already), "" for one switched
    off: nothing is kept under it. ``names`` are the skills' names by id, for the record of each edit."""
    user_id, now = int(user_id), utc_iso(utc_now())
    names = names or {}
    done: list[dict[str, str]] = []
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for fact in edits.facts:
            done.append(_apply_fact(conn, user_id, character_id, fact, day, now, fact_skill=fact_skill, names=names))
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
            done.append(_close_item(conn, user_id, character_id, int(item_id), today, now))
        for ask in edits.asks:
            done.append(_apply_ask(conn, user_id, character_id, ask, now, ask_skill=ask_skill,
                                   asked_at=asked_at or now))
        for stands in edits.stands:
            done.append(_apply_stands(conn, user_id, character_id, stands))
        # Before the size rule: the person speaking of an item again keeps it. Each mention counts on its own line's
        # day (a start on Monday and another on Tuesday are two days, read together on Thursday), the earliest first
        spoken = sorted(edits.spoke_of, key=lambda s: spoken_on(s.on, since=since, day=day))
        for spoke in spoken:
            done.append(_apply_spoke_of(conn, user_id, character_id, spoke, spoken_on(spoke.on, since=since, day=day),
                                        today, names))
        for gone in leaving(_items(conn, user_id, character_id, today), size):
            # Kept as left, out of Hiro's mind: the owner sees what the size limit took
            conn.execute("UPDATE short_term_items SET left_on = ?, updated_at = ? WHERE id = ?", (today, now, gone.id))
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
        "SELECT f.id, f.group_id, f.fact, g.skill FROM about_facts f JOIN about_groups g ON g.id = f.group_id "
        "WHERE f.id = ? AND g.user_id = ? AND g.character_id = ?", (fact_id, user_id, character_id)).fetchone()
    if row is None:
        raise NotThere("This fact is no longer there.")
    return row


def _group_of(conn: sqlite3.Connection, user_id: int, character_id: str, group_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT id, name, skill FROM about_groups WHERE id = ? AND user_id = ? AND character_id = ?",
                       (group_id, user_id, character_id)).fetchone()
    if row is None:
        raise NotThere("This group is no longer there.")
    return row


def correct_fact(workspace_path: Path, user_id: int, character_id: str, fact_id: int, *, fact: str,
                 group: str, skill: str = "") -> None:
    """The owner's correction of one fact: its words, the skill it is under ("" keeps its own), and the group it
    belongs to there (made when that skill has none of that name). The group it left goes when that emptied it."""
    user_id, now = int(user_id), utc_iso(utc_now())
    words, name = _words(fact, MOST_FACT, "A fact"), _words(group, MOST_NAME, "A group's name")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        kept = _fact_of(conn, user_id, character_id, fact_id)
        to = _group_id(conn, user_id, character_id, skill or kept["skill"], name, now)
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


def rename_group(workspace_path: Path, user_id: int, character_id: str, group_id: int, name: str,
                 skill: str = "") -> None:
    """Give one of the person's groups another name, or move it whole to another skill ("" keeps its own). A name
    another group of that skill has is refused: that is a merge."""
    user_id, name = int(user_id), _words(name, MOST_NAME, "A group's name")
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        kept = _group_of(conn, user_id, character_id, group_id)
        skill = skill or kept["skill"]
        taken = conn.execute(
            "SELECT 1 FROM about_groups WHERE user_id = ? AND character_id = ? AND skill = ? AND name = ? COLLATE NOCASE "
            "AND id != ?", (user_id, character_id, skill, name, group_id)).fetchone()
        if taken is not None:
            raise PersonMemoryError(f"There is already a group called {name}: merge into it instead.")
        conn.execute("UPDATE about_groups SET name = ?, skill = ? WHERE id = ?", (name, skill, group_id))
        conn.commit()


def merge_group(workspace_path: Path, user_id: int, character_id: str, group_id: int, into_id: int) -> None:
    """Move every fact of one group into another of the person's, under any skill, and remove the emptied group. A fact the other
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
    """One of the items on the person's mind on ``today``: one that is over is kept to be seen, not corrected."""
    row = conn.execute("SELECT * FROM short_term_items WHERE id = ? AND user_id = ? AND character_id = ?",
                       (item_id, user_id, character_id)).fetchone()
    if row is None or _row_state(row, today) in OVER:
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


def sweep(workspace_path: Path, today: str, kept_days: int) -> int:
    """Remove the items of every person that have been over for more than ``kept_days`` (closed, left, or past the
    day they stopped mattering); answers how many went."""
    before = (Date.fromisoformat(today) - timedelta(days=max(0, kept_days))).isoformat()
    with _connect(workspace_path) as conn:
        # The day each item ended, as :func:`_ended_on` tells it: before ``before``, it goes. An item still on the
        # person's mind has no end day before it (its last day to matter is past ``before`` or it has none).
        gone = conn.execute(
            "DELETE FROM short_term_items WHERE id IN (SELECT id FROM (SELECT id, CASE "
            "WHEN closed = 1 THEN COALESCE(NULLIF(closed_on, ''), substr(updated_at, 1, 10)) "
            "WHEN left_on != '' THEN left_on ELSE matters_until END AS ended FROM short_term_items) "
            "WHERE ended != '' AND ended < ?)", (before,)).rowcount
        conn.commit()
    return int(gone)


__all__ = [
    "CHARACTER", "CHARACTER_SPOKE_OF", "HAPPENED_DAYS", "PERSON", "PERSON_SPOKE_OF", "SpokeOf", "count_old_days",
    "counted", "happened_until", "spoken_on", "spoken_words",
    "CLOSED", "EXPIRED", "LEFT", "OVER", "FACT_ADDED", "FACT_CHANGED", "ITEM_ADDED", "ITEM_CHANGED", "ITEM_CLOSED", "ITEM_LEFT",
    "KINDS", "LIVE", "NOT_APPLIED", "OUTCOME_NOT_KNOWN", "WEIGHTS", "Bookmark", "Edits", "Fact", "FactEdit", "Group",
    "Item", "ItemEdit", "NotThere", "PersonMemoryError", "a_day", "about", "apply", "correct_fact", "correct_item",
    "items", "leaving", "merge_group", "over", "placed", "remove_fact", "remove_item", "rename_group", "state_of", "sweep",
]
