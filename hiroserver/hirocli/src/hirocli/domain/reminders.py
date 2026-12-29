"""Each person's reminders and what happened to them (Hiro Row 1 - Mind A, plain reminders): the ``reminders`` and
``reminder_records`` tables of data.db.

A reminder is its words and its fields (the design's "What a reminder holds"). The words (``prompt``) are the
reminder agent's (``services/reminders/agent.py``); the fields are what code reads: its date, time, repeat, importance,
where it stands. The rest of the agent's judgment (how early it is worth raising, what "done" looks like, what time
does to it) stays in the words, so changing what the agent looks for changes its prompt, never this schema.

- A reminder is its person's: ``user_id`` is their chat user (``data_store.chat_user_id``), as their conversations.
- ``date`` and ``time`` are the house's wall clock ("Tuesday at 3 PM" as people mean it, across a clock change);
  ``next_look``, ``created_at``, ``updated_at`` and ``closed_at`` are UTC, ISO with ``Z``.
- A repeat is stored as one JSON object (:class:`Repeat`), "" for none; early alerts as minutes before its moment.
  A repeating reminder's ``date`` (and ``time``) is its next time: once that time is behind it (sent, done, skipped),
  code moves it to the one after (:func:`next_time`), as reminder apps do.
- Each change writes a record (``reminder_records``): what happened, who did it, and its moment for a sending.
- What became of each time it came round (done, missed, or nobody said) is read from those records (:func:`times_of`)
  and answered one time at a time (:func:`mark`).

All functions are synchronous over short connections (the CLI, the admin's threads, a tool run off the loop).
"""

from __future__ import annotations

import calendar
import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from datetime import date as Date
from itertools import count
from pathlib import Path
from typing import Any, Literal

from hiro_commons.log import Logger
from hiro_commons.logging_foundation import words
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now
from pydantic import BaseModel, Field, field_validator, model_validator

from . import wake_ups
from .data_store import data_db_path, ensure_data_db

log = Logger.get("REMINDERS")


def _named(r: "Reminder") -> str:
    """A reminder as a log line names it: its title is the family's words, so only while the owner keeps them
    (Ground B, phase 4); else its id."""
    return f'"{r.title}"' if words.kept() else f"reminder {r.id}"


Importance = Literal["weak", "medium", "strong"]
Status = Literal["open", "done", "dropped", "paused"]
PartOfDay = Literal["", "morning", "afternoon", "evening", "night"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
AskedBy = Literal["person", "hiro"]
# How a reminder is closed: done, or cancelled (dropped)
Closing = Literal["done", "dropped"]

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# One emoji: a flag, a number in a box, or a pictograph with what may follow it (its colour form, a skin tone, a
# region's letters), joined to others for a family or a job
_PICTOGRAPH = ("[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u24c2\u25aa-\u27bf\u2934\u2935\u2b05-\u2b55\u3030\u303d\u3297\u3299"
               "\U0001f004-\U0001f1ad\U0001f201-\U0001faff][\ufe0f\U0001f3fb-\U0001f3ff\U000e0020-\U000e007f]*")
_EMOJI = re.compile(f"[\U0001f1e6-\U0001f1ff]{{2}}|[0-9#*]\ufe0f?\u20e3|{_PICTOGRAPH}(?:\u200d{_PICTOGRAPH})*")


def _a_date(value: str) -> str:
    value = (value or "").strip()
    if value and (not _DATE.match(value) or not _real_date(value)):
        raise ValueError(f"{value!r} is not a date (YYYY-MM-DD)")
    return value


def _real_date(value: str) -> bool:
    try:
        Date.fromisoformat(value)
    except ValueError:
        return False
    return True


def house_to_utc(value: str) -> str:
    """A moment as UTC ISO ("" stays ""). A moment with no zone ("2026-12-08 08:00", as the reminder agent writes it)
    is the house's. ValueError when it isn't a moment."""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        return utc_iso(parse_iso8601_utc(value))
    except ValueError:
        return utc_iso(datetime.fromisoformat(value).astimezone())  # no zone: the server's own (the house's)


def utc_to_house(value: str) -> str:
    """A UTC ISO moment as the house's time, to the minute ("2026-12-08 08:00"), as the reminder agent reads and
    writes its moments ("" stays "")."""
    if not value:
        return ""
    return parse_iso8601_utc(value).astimezone().strftime("%Y-%m-%d %H:%M")


class Repeat(BaseModel):
    """How a reminder comes round again: every so many units, on chosen weekdays, a day of the month or a weekday of
    the month, a count in a week; counted from its date or from when it was done; with a start, an end (a date or a
    count) and the times skipped."""

    every: int = Field(default=1, ge=1, description="Every so many units")
    unit: Literal["hour", "day", "week", "month", "year"] = Field(description="The unit it repeats by")
    weekdays: list[Weekday] = Field(default_factory=list, description="Chosen weekdays, for a weekly repeat")
    month_day: int | None = Field(default=None, ge=-1, le=31, description="A day of the month; -1 = its last day")
    month_weekday: str = Field(default="", description='A weekday of the month: "1 fri" = the first Friday, "-1 mon" = '
                                                       "the last Monday")
    times_per_week: int | None = Field(default=None, ge=1, le=21, description="A count in a week")
    counted_from: Literal["date", "done"] = Field(default="date", description="Counted from its date, or from when "
                                                                              "it was done")
    starts: str = Field(default="", description="The date it starts (YYYY-MM-DD), empty = from its date")
    ends_on: str = Field(default="", description="The date it ends (YYYY-MM-DD), empty = never")
    ends_after: int | None = Field(default=None, ge=1, description="It ends after this many times")
    skip: list[str] = Field(default_factory=list, description="Dates skipped once (YYYY-MM-DD)")

    check_dates = field_validator("starts", "ends_on")(_a_date)

    @field_validator("skip")
    @classmethod
    def _skip_dates(cls, value: list[str]) -> list[str]:
        return [_a_date(v) for v in value if (v or "").strip()]


class Aspects(BaseModel):
    """The reminder agent's judgment of a reminder's five aspects, one short line each, so a person can read and judge
    them (they are also in its words). Code acts on none of these lines: on what follows from them, it acts through
    the fields (early alerts, ``stays_worth``, importance, ``asked_by``)."""

    how_early: str = Field(default="", description="How early it is worth raising, and why")
    done: str = Field(default="", description='What "done" looks like, or that it never finishes or ends by itself')
    time_does: str = Field(default="", description="What time does to it when its moment passes with nothing done")
    importance: str = Field(default="", description="How important it is: what missing it would cost")
    asked: str = Field(default="", description="Whether the person asked for it, agreed to it, or it is Hiro's idea")


class ReminderFields(BaseModel):
    """What one reminder holds, its words and its fields (the design's section 7), as the reminder agent writes it
    and the page edits it."""

    title: str = Field(min_length=1, max_length=200, description="A short title")
    emoji: str = Field(default="", description="One emoji that shows what it is about at a glance")
    prompt: str = Field(min_length=1, description="The reminder in words: the full story")
    about_person: str = Field(default="", description="The person it is about, as a name")
    place: str = Field(default="", description="A place, as a word")
    date: str = Field(default="", description="Its date, YYYY-MM-DD, the house's day; empty = none")
    time: str = Field(default="", description="Its time, HH:MM on a 24-hour clock; empty = none")
    part_of_day: PartOfDay = Field(default="", description="A part of the day, when it has no time")
    deadline: str = Field(default="", description="A deadline apart from its date, YYYY-MM-DD")
    early_alerts: list[int] = Field(default_factory=list, description="Early alerts, in minutes before its moment")
    repeat: Repeat | None = Field(default=None, description="How it repeats; none = once")
    importance: Importance = Field(default="medium", description="What missing it would cost")
    asked_by: AskedBy = Field(default="person", description="The person asked for it, or Hiro kept it")
    follow_up: bool = Field(default=True, description="Hiro follows up; off = a plain reminder")
    # Kept as UTC ISO; the agent writes the house's time, as its other moments (``_utc``)
    next_look: str = Field(default="", description="When it is read again, YYYY-MM-DD HH:MM in the house's time; "
                                                   "empty = none")
    stays_worth: int = Field(default=0, ge=0, description="How long after its time it is still worth saying, in "
                                                          "minutes (what time does to it); 0 = the house's default")
    aspects: Aspects = Field(default_factory=Aspects, description="Its five aspects, one short line each")

    check_dates = field_validator("date", "deadline")(_a_date)

    @model_validator(mode="after")
    def _month_day_from_date(self) -> ReminderFields:
        # A monthly repeat with no day of its own keeps its date's day: its date moves each month, and a 31st that
        # became the 30th must not stay the 30th. One counted from when it was done has no day of its own.
        rep = self.repeat
        if rep is not None and rep.unit == "month" and rep.month_day is None and not rep.month_weekday and self.date \
                and rep.counted_from == "date":
            rep.month_day = int(self.date[8:10])
        return self

    @field_validator("emoji")
    @classmethod
    def _one_emoji(cls, value: str) -> str:
        # Decoration, so what is no emoji is left out rather than refusing the whole reminder
        found = _EMOJI.search(value or "")
        return found.group() if found else ""

    @field_validator("time")
    @classmethod
    def _a_time(cls, value: str) -> str:
        value = (value or "").strip()
        if value and not _TIME.match(value):
            raise ValueError(f"{value!r} is not a time (HH:MM, 24-hour)")
        return value

    @field_validator("early_alerts")
    @classmethod
    def _alerts(cls, value: list[int]) -> list[int]:
        if any(v <= 0 for v in value):
            raise ValueError("an early alert is a number of minutes before, above 0")
        return sorted(set(value), reverse=True)

    @field_validator("next_look")
    @classmethod
    def _utc(cls, value: str) -> str:
        return house_to_utc(value)


class Reminder(ReminderFields):
    """A reminder as it is kept: its fields, whose it is and where it stands."""

    id: int
    user_id: int
    status: Status = "open"
    # A setting changed on the page that the words don't say yet: the reminder agent brings them in line
    words_behind: bool = False
    # A check-in the reminder agent planned at a next look: when (UTC ISO) and what it would say ("" = none)
    check_in_at: str = ""
    check_in_note: str = ""
    created_at: str = ""
    updated_at: str = ""
    closed_at: str = ""


class ReminderRecord(BaseModel):
    """One thing that happened to a reminder."""

    id: int
    reminder_id: int
    what: str
    moment: str = ""
    by_whom: str = ""
    detail: str = ""
    created_at: str = ""


class ReminderError(Exception):
    """An expected refusal, in words for a person (a reminder that isn't theirs, one already closed)."""


_COLUMNS = ("title", "emoji", "prompt", "about_person", "place", "date", "time", "part_of_day", "deadline", "early_alerts",
            "repeat", "importance", "asked_by", "follow_up", "next_look", "stays_worth", "aspects")


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")  # a deleted reminder takes its records (the cascade)
        yield conn


@contextmanager
def _writing(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    """A connection that holds the write from its first read. A fix: a look's plan read the reminders, a check-in's
    sending was recorded and planned the look, and the first plan then wrote what it had read over it, so the look came
    a day late. What reads and then writes on what it read uses this."""
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def _to_row(fields: ReminderFields) -> dict[str, Any]:
    row = fields.model_dump(include=set(_COLUMNS))
    row["early_alerts"] = json.dumps(fields.early_alerts)
    row["repeat"] = fields.repeat.model_dump_json() if fields.repeat else ""
    row["aspects"] = fields.aspects.model_dump_json() if any(fields.aspects.model_dump().values()) else ""
    row["follow_up"] = 1 if fields.follow_up else 0
    return row


def _rewritten(fields: ReminderFields) -> dict[str, Any]:
    """What the reminder agent's rewrite writes: its words are in line with its fields again. One it gave no emoji keeps
    the emoji it had."""
    row = {**_to_row(fields), "words_behind": 0}
    if not fields.emoji:
        del row["emoji"]
    return row


def _from_row(row: sqlite3.Row) -> Reminder:
    data = dict(row)
    data["early_alerts"] = json.loads(data["early_alerts"] or "[]")
    data["repeat"] = json.loads(data["repeat"]) if data["repeat"] else None
    data["aspects"] = json.loads(data["aspects"]) if data.get("aspects") else {}
    data["follow_up"] = bool(data["follow_up"])
    data["words_behind"] = bool(data.get("words_behind", 0))
    data["check_in_at"] = data.get("check_in_at") or ""
    data["check_in_note"] = data.get("check_in_note") or ""
    return Reminder.model_validate(data)


def _record(conn: sqlite3.Connection, reminder_id: int, what: str, by_whom: str, detail: str = "",
            moment: str = "") -> None:
    conn.execute(
        "INSERT INTO reminder_records (reminder_id, what, moment, by_whom, detail, created_at) VALUES (?,?,?,?,?,?)",
        (reminder_id, what, moment, by_whom, detail, utc_iso(utc_now())),
    )


# -- next looks: the reminder keeper's wake-ups ----------------------------------------------------------------------

# The scheduler's part that keeps the reminders (services/reminders/keeper.py), and the moments of the house's day a
# next look falls on, so the looks of one morning are read in one AI call (the reminder agent is told them).
KEEPER = "reminders"
LOOK_MOMENTS = ("08:00", "13:00", "19:00")


def look_purpose(user_id: int) -> str:
    """What a person's next-look wake-up is for: one per person, at their earliest next look."""
    return f"look:{user_id}"


def user_of_look(purpose: str) -> int | None:
    """The chat user a next-look wake-up is for, or None when ``purpose`` is not one."""
    kind, _, user = purpose.partition(":")
    return int(user) if kind == "look" and user.isdigit() else None


def next_moment(now: datetime) -> datetime:
    """The first of the look moments after ``now``, in the house's time (the server's own zone)."""
    local = now.astimezone()
    for days in (0, 1):
        day = local.date() + timedelta(days=days)
        for moment in LOOK_MOMENTS:
            hour, minute = (int(x) for x in moment.split(":"))
            at = datetime(day.year, day.month, day.day, hour, minute).astimezone()
            if at > local:
                return at
    raise AssertionError("a look moment is always found within a day")  # LOOK_MOMENTS is never empty


def _moment(value: str) -> datetime | None:
    return parse_iso8601_utc(value) if value else None


def _looks_in(conn: sqlite3.Connection, user_id: int) -> list[tuple[datetime, Reminder]]:
    """The person's open reminders Hiro follows up that have a next look, each with when it comes
    (:func:`_look_comes_in`), the earliest first."""
    rows = conn.execute("SELECT * FROM reminders WHERE user_id = ? AND status = 'open' AND follow_up = 1 "
                        "AND next_look != ''", (user_id,)).fetchall()
    return sorted(((_look_comes_in(conn, r), r) for r in map(_from_row, rows)), key=lambda look: look[0])


def _look_comes_in(conn: sqlite3.Connection, r: Reminder) -> datetime:
    """When a reminder's next look comes: not while its check-in is on its way (planned, held by the gate, or tried
    again). A fix: a look read it before the sending was recorded, and planned the same question again. What settles the
    check-in moves the look (:func:`_after_check_in`). One that nothing ever settles is read all the same, at the first
    look moment after the check-in lost its value, when it can't be sent any more."""
    look = parse_iso8601_utc(r.next_look)
    if not r.check_in_at:
        return look
    at = parse_iso8601_utc(r.check_in_at)
    if _marks_in(conn, r.id).get(stamp(at), set()) & set(_CHECK_IN_OVER):
        return look
    return max(look, next_moment(at + CHECK_IN_KEEPS_VALUE))


def _plan_look_in(conn: sqlite3.Connection, user_id: int) -> None:
    """Set the person's next-look wake-up at the earliest next look to come (:func:`_looks_in`), or remove it when they
    have none. Inside the transaction that changed their reminders, so the two never disagree."""
    looks = _looks_in(conn, user_id)
    if looks:
        wake_ups.set_in(conn, KEEPER, look_purpose(user_id), looks[0][0])
    else:
        wake_ups.remove_in(conn, KEEPER, look_purpose(user_id))


def plan_look(workspace_path: Path, user_id: int) -> None:
    """Set (or remove) a person's next-look wake-up from their reminders as they are now."""
    with _writing(workspace_path) as conn:
        _plan_look_in(conn, user_id)
        conn.commit()
    wake_ups.tell(workspace_path)


def plan_all_looks(workspace_path: Path) -> int:
    """Every person's next-look wake-up set again from their reminders (the keeper's start: reminders kept before the
    scheduler existed, or a list that drifted). Answers how many people have one."""
    with _writing(workspace_path) as conn:
        users = {int(r["user_id"]) for r in conn.execute("SELECT DISTINCT user_id FROM reminders").fetchall()}
        for row in conn.execute("SELECT purpose FROM wake_ups WHERE part = ?", (KEEPER,)).fetchall():
            user = user_of_look(row["purpose"])
            if user is not None:
                users.add(user)
        for user in sorted(users):
            _plan_look_in(conn, user)
        planned = conn.execute("SELECT COUNT(*) FROM wake_ups WHERE part = ? AND purpose LIKE 'look:%'",
                               (KEEPER,)).fetchone()[0]
        conn.commit()
    wake_ups.tell(workspace_path)
    return int(planned)


# -- sendings: the moments a reminder is brought up (Hiro Row 1 - Mind A, phase 6) ------------------------------------
#
# A reminder is brought up at its time and at each early alert before it (a due reminder: the person chose the time),
# and at a check-in the reminder agent planned at a next look (Hiro chose it). Each has a wake-up of the keeper:
# ``due:<id>`` at its earliest moment still to send, ``check_in:<id>`` at its check-in. They are written with every
# change to the reminder, in the same transaction, so they always follow its fields. A moment is settled once a record
# says what became of it (sent, failed, not sent, or held at the gate, which keeps it from then on); a moment that was
# already past when the reminder got its time is never sent.
#
# A repeating reminder (phase 7) is brought up the same way at its next time, its ``date``: once that time is behind it
# (settled, done, skipped, or already past when it got its time) the same write moves it to the one after
# (:func:`_roll_in`), recorded "next_time", and its wake-ups follow. One that counts from when it was done moves only
# when it is done. "Done" for a repeating reminder is done for this time ("done_once"); after its last time it ends.
# A reminder Hiro kept on its own (``asked_by`` hiro) is never brought up at its time: nobody asked for it, so it comes
# up only as a check-in the agent plans at a next look, held to the limits.

# The records that settle a moment, and the one that counts a failed try
SETTLED = ("sent", "failed", "not_sent", "held")
TRIED = "tried"
# What ends a check-in: it was sent, or it never will be. One the gate holds isn't over: its review settles it
_CHECK_IN_OVER = ("sent", "failed", "not_sent")
# A repeating reminder's records: moved to its next time, ended after its last
NEXT_TIME = "next_time"
ENDED = "ended"
# The answer to one of its times, at most one record for each (:func:`_answer_in`): done, missed, or the answer it had
# taken back
DONE_ONCE = "done_once"
MISSED_ONCE = "missed_once"
UNMARKED = "unmarked"
ANSWERS = (DONE_ONCE, MISSED_ONCE, UNMARKED)
# How long a moment stays worth sending when it couldn't go at its time (Hiro was off, or the gate held it).
# A due reminder sent this long after its moment is not sent at all, unless the reminder says how long it stays worth
# saying (``stays_worth``, the agent's reading of "what time does to it")
DUE_KEEPS_VALUE = timedelta(hours=12)
# A check-in that couldn't reach the person within this of its moment is dropped
CHECK_IN_KEEPS_VALUE = timedelta(hours=24)


def due_purpose(reminder_id: int) -> str:
    return f"due:{reminder_id}"


def check_in_purpose(reminder_id: int) -> str:
    return f"check_in:{reminder_id}"


def sending_of(purpose: str) -> tuple[str, int] | None:
    """("due" or "check_in", the reminder's id) for a sending's wake-up, or None when ``purpose`` is not one."""
    kind, _, rid = purpose.partition(":")
    return (kind, int(rid)) if kind in ("due", "check_in") and rid.isdigit() else None


def stamp(moment: datetime) -> str:
    """A moment as a sending's record keeps it (UTC, to the second): with the reminder, a sending's id."""
    return wake_ups.stamp(moment)


def sending_id(prefix: str, ids: list[int], at: str) -> str:
    """One sending id for a message about reminders: one reminder's (``reminder:12:<moment>``), or several at one
    moment's (``reminder:12+15:<moment>``), so the same group sent again after a stop is the same message."""
    return f"{prefix}:{'+'.join(str(i) for i in sorted(ids))}:{at}"


def is_sending_of(sent: str, reminder_id: int, at: str) -> bool:
    """Whether a message's sending id (:func:`sending_id`) is a reminder's own at its moment ``at``, alone or with
    others."""
    _, _, rest = sent.partition(":")
    ids, _, moment = rest.partition(":")
    return moment == at and str(reminder_id) in ids.split("+")


class Moment(BaseModel):
    """One moment a reminder is brought up at: ``at`` (UTC), and how many minutes before its time (0 = its time)."""

    at: datetime
    alert_min: int = 0


def _parts_of_day(workspace_path: Path) -> dict[str, str]:
    """When each part of the day starts, as the owner set it (``prefs.reminders.parts_of_day``)."""
    from ..runtime.preferences_runtime import preferences_runtime_for

    return preferences_runtime_for(workspace_path).current.reminders.parts_of_day.model_dump()


def keeps_value(r: ReminderFields) -> timedelta:
    """How long after its time a due reminder is still worth saying: its own reading, else the house's default."""
    return timedelta(minutes=r.stays_worth) if r.stays_worth else DUE_KEEPS_VALUE


def _clock(r: ReminderFields, parts: dict[str, str]) -> str:
    """Its time, else the start of its part of the day, else the start of the morning (a day with no time)."""
    return r.time or parts.get(r.part_of_day or "morning") or parts["morning"]


def _fixed(r: ReminderFields) -> bool:
    """Whether it has times code can place: a date, and no loose count in a week ("three times a week")."""
    return bool(r.date) and not (r.repeat is not None and r.repeat.times_per_week)


def its_time(r: ReminderFields, parts: dict[str, str]) -> datetime | None:
    """A reminder's own moment (UTC), from its date and its clock (:func:`_clock`); for a repeating one, its next time.
    None with no date, and for a loose count in a week."""
    if not _fixed(r):
        return None
    day = Date.fromisoformat(r.date)
    hour, minute = (int(x) for x in _clock(r, parts).split(":"))
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(UTC)


def with_next_look(workspace_path: Path, fields: ReminderFields, now: datetime) -> ReminderFields:
    """A reminder as the reminder agent wrote it, added or changed: one with no next look gets one when it needs one.

    - One Hiro follows up: the first look moment after its time, or after now when it has none. A fix: the agent wrote
      "Hiro follows up" with no next look, and nothing ever read that reminder again. Not one with no date that waits
      for a person or a place: it comes up when the person says they are there.
    - One Hiro kept on its own, always (it comes up only as a check-in planned there): the first look moment from its
      day, or from now."""
    if fields.next_look:
        return fields
    day = datetime.combine(Date.fromisoformat(fields.date), datetime.min.time()).astimezone() if fields.date else now
    if fields.asked_by == "hiro":
        start = day
    elif not fields.follow_up or (not fields.date and (fields.about_person or fields.place)):
        return fields
    else:
        start = its_time(fields, _parts_of_day(workspace_path)) or day
    return fields.model_copy(update={"next_look": utc_iso(next_moment(max(now, start)))})


def moments(r: ReminderFields, parts: dict[str, str]) -> list[Moment]:
    """Every moment a reminder is brought up at, the earliest first: each early alert, then its time. None for a
    reminder Hiro kept on its own: it comes up only as a check-in."""
    main = its_time(r, parts) if r.asked_by == "person" else None
    if main is None:
        return []
    found = [Moment(at=main - timedelta(minutes=m), alert_min=m) for m in r.early_alerts]
    return sorted([*found, Moment(at=main)], key=lambda m: m.at)


# -- a repeating reminder's next time ----------------------------------------------------------------------------------

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# How many of a rule's times are looked through for the next one before giving up (years of an hourly repeat)
_MOST_STEPS = 100_000


def _months_on(day: Date, months: int, on_day: int) -> Date:
    """The day ``months`` after ``day``'s month, on ``on_day`` (-1 = the last day; a day the month lacks = its last)."""
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    last = calendar.monthrange(year, month)[1]
    return Date(year, month, last if on_day == -1 or on_day > last else on_day)


def _nth_weekday(day: Date, months: int, spec: str) -> Date | None:
    """A weekday of the month ``months`` after ``day``'s ("1 fri" = the first Friday, "-1 mon" = the last Monday);
    None when that month has no such day (a fifth Friday). ValueError when ``spec`` can't be read."""
    nth_text, weekday = spec.split()
    nth, wanted = int(nth_text), _WEEKDAYS.index(weekday)
    if nth == 0 or not -1 <= nth <= 5:
        raise ValueError(f"{spec!r}: the week of the month is 1 to 5, or -1")
    first = _months_on(day, months, 1)
    days = [first + timedelta(days=i) for i in range(calendar.monthrange(first.year, first.month)[1])]
    found = [d for d in days if d.weekday() == wanted]
    if nth == -1:
        return found[-1]
    return found[nth - 1] if nth <= len(found) else None


def _times_after(rep: Repeat, start: datetime) -> Iterator[datetime]:
    """The times a rule gives after ``start`` (one of its times, the house's wall clock), in order, endlessly."""
    day, clock, every = start.date(), start.time(), rep.every
    if rep.unit == "hour":
        for k in count(1):
            yield start + timedelta(hours=k * every)
    elif rep.unit == "day":
        for k in count(1):
            yield datetime.combine(day + timedelta(days=k * every), clock)
    elif rep.unit == "week" and rep.weekdays:
        monday = day - timedelta(days=day.weekday())
        chosen = sorted(_WEEKDAYS.index(w) for w in rep.weekdays)
        for week in count(0, every):
            for weekday in chosen:
                on = monday + timedelta(weeks=week, days=weekday)
                if on > day:
                    yield datetime.combine(on, clock)
    elif rep.unit == "week":
        for k in count(1):
            yield datetime.combine(day + timedelta(weeks=k * every), clock)
    elif rep.unit == "month":
        for k in count(0, every):
            on = (_nth_weekday(day, k, rep.month_weekday) if rep.month_weekday
                  else _months_on(day, k, rep.month_day or day.day))
            if on is not None and on > day:
                yield datetime.combine(on, clock)
    else:  # a year: its date's month and day (the 29th of February is the 28th in other years)
        for k in count(1):
            yield datetime.combine(_months_on(day, 12 * k * every, day.day), clock)


def next_time(r: ReminderFields, parts: dict[str, str], after: datetime, *, done_at: datetime | None = None,
              came_round: int = 0) -> tuple[str, str] | None:
    """A repeating reminder's next time after ``after``, as its new (date, time); None when its repeat has ended (its
    end date, or its count of times: ``came_round`` is how many times it moved on). From its current time, or from
    ``done_at`` for one that counts from when it was done. Skipped dates and dates before its start are passed over.
    ValueError when the rule can't be read or gives no time ahead."""
    rep = r.repeat
    if rep is None or not _fixed(r):
        return None
    if rep.ends_after is not None and came_round + 1 >= rep.ends_after:
        return None
    hour, minute = (int(x) for x in _clock(r, parts).split(":"))
    if done_at is not None:
        # Counted from when it was done: so many units after that day, whatever days the rule names
        rep = rep.model_copy(update={"weekdays": [], "month_day": None, "month_weekday": ""})
        local = done_at.astimezone().replace(tzinfo=None)
        start = local.replace(second=0, microsecond=0) if rep.unit == "hour" else \
            datetime.combine(local.date(), datetime.min.time()).replace(hour=hour, minute=minute)
    else:
        start = datetime.combine(Date.fromisoformat(r.date), datetime.min.time()).replace(hour=hour, minute=minute)
    floor = after.astimezone().replace(tzinfo=None)
    for steps, at in enumerate(_times_after(rep, start)):
        if steps >= _MOST_STEPS:
            break
        on = at.date().isoformat()
        if rep.ends_on and on > rep.ends_on:
            return None
        if at <= floor or on in rep.skip or (rep.starts and on < rep.starts):
            continue
        return on, (at.strftime("%H:%M") if rep.unit == "hour" else r.time)
    raise ValueError(f"no time ahead within {_MOST_STEPS} of its times")


def _marks_in(conn: sqlite3.Connection, reminder_id: int) -> dict[str, set[str]]:
    """What each of a reminder's moments has been through: {its stamp: the records' whats}."""
    marks: dict[str, set[str]] = {}
    for row in conn.execute("SELECT what, moment FROM reminder_records WHERE reminder_id = ? AND moment != ''",
                            (reminder_id,)).fetchall():
        marks.setdefault(stamp(parse_iso8601_utc(row["moment"])), set()).add(row["what"])
    return marks


def _roll_in(conn: sqlite3.Connection, r: Reminder, parts: dict[str, str]) -> Reminder:
    """A repeating reminder moved to its next time once its current one is behind it, inside the caller's
    transaction; the reminder as it is then. Behind it: done, missed, skipped, or (counted from its date) settled or
    already past when it got its time. With no time after it, a time that was settled or answered ends it (closed as
    done)."""
    rep = r.repeat
    main = its_time(r, parts) if rep is not None and r.status == "open" else None
    if rep is None or main is None:
        return r
    marks = _marks_in(conn, r.id).get(stamp(main), set())
    done = DONE_ONCE in marks
    answered = done or MISSED_ONCE in marks
    settled = bool(marks & set(SETTLED))
    skipped = r.date in rep.skip
    since = parse_iso8601_utc(r.updated_at) - timedelta(minutes=1) if r.updated_at else None
    if rep.counted_from == "done":
        behind = answered or skipped  # sent but not done: it waits, and grows more pressing
    else:
        behind = answered or skipped or settled or (since is not None and main < since)
    if not behind:
        return r
    done_at = None
    if done and rep.counted_from == "done":
        row = conn.execute("SELECT created_at FROM reminder_records WHERE reminder_id = ? AND what = ? AND moment = ? "
                           "ORDER BY id DESC LIMIT 1", (r.id, DONE_ONCE, stamp(main))).fetchone()
        done_at = parse_iso8601_utc(row["created_at"]) if row else utc_now()
    came_round = conn.execute("SELECT COUNT(*) FROM reminder_records WHERE reminder_id = ? AND what = ?",
                              (r.id, NEXT_TIME)).fetchone()[0]
    try:
        following = next_time(r, parts, max(main, utc_now()), done_at=done_at, came_round=int(came_round))
    except ValueError as exc:
        log.warning(f"⚠️ Reminders: {_named(r)}'s next time can't be worked out — it stays at its last time",
                    reminder_id=r.id, repeat=rep.model_dump_json(), error=str(exc))
        return r
    now = utc_iso(utc_now())
    if following is None:
        if answered or settled:
            conn.execute("UPDATE reminders SET status = 'done', closed_at = ?, updated_at = ? WHERE id = ?",
                         (now, now, r.id))
            _record(conn, r.id, ENDED, "keeper", moment=stamp(main))
            log.info(f"Reminders: {_named(r)} ended — its last time passed", reminder_id=r.id)
        return _from_row(conn.execute("SELECT * FROM reminders WHERE id = ?", (r.id,)).fetchone())
    on, clock = following
    conn.execute("UPDATE reminders SET date = ?, time = ?, updated_at = ? WHERE id = ?", (on, clock, now, r.id))
    moved = _from_row(conn.execute("SELECT * FROM reminders WHERE id = ?", (r.id,)).fetchone())
    following_at = its_time(moved, parts)
    _record(conn, r.id, NEXT_TIME, "keeper", day_words(following_at) if following_at else on, moment=stamp(main))
    log.info(f"Reminders: {_named(r)} comes round again {when_words(moved)}", reminder_id=r.id, date=on,
             time=clock)
    return moved


def _done_once_in(conn: sqlite3.Connection, r: Reminder, parts: dict[str, str], by_whom: str) -> None:
    """Record a repeating reminder done for one of its times, inside the caller's transaction: the one it last moved
    on from while that one has no done, unless now is already in the coming time's part of its day (the house's parts
    of the day). So "took it" in the morning just before the morning's pill is the coming one, and "took it earlier"
    late at night is the pill brought up that day, not tomorrow's (Mind A review: at 12:31 AM the nearer one was the
    coming 8 AM). A loose count in a week is done now."""
    now = utc_now()
    main = its_time(r, parts)
    target = main
    if main is not None and r.repeat is not None and r.repeat.counted_from == "date":
        row = conn.execute("SELECT moment FROM reminder_records WHERE reminder_id = ? AND what = ? ORDER BY id DESC "
                           "LIMIT 1", (r.id, NEXT_TIME)).fetchone()
        before = parse_iso8601_utc(row["moment"]) if row else None
        if before is not None and DONE_ONCE not in _marks_in(conn, r.id).get(stamp(before), set()) \
                and not (now < main and _part_at(now, parts) == _part_at(main, parts)):
            target = before
    _answer_in(conn, r.id, DONE_ONCE, by_whom, target or now, named=target is not None)


def _answer_in(conn: sqlite3.Connection, reminder_id: int, answer: str, by_whom: str, moment: datetime, *,
               named: bool = True) -> None:
    """Record the answer to one of a repeating reminder's times, in place of the one it had. ``named``: its record says
    which time it was."""
    at = stamp(moment)
    marks = ", ".join("?" for _ in ANSWERS)
    conn.execute(f"DELETE FROM reminder_records WHERE reminder_id = ? AND moment = ? AND what IN ({marks})",  # noqa: S608
                 (reminder_id, at, *ANSWERS))
    _record(conn, reminder_id, answer, by_whom, day_words(moment) if named else "", moment=at)


def _part_at(moment: datetime, parts: dict[str, str]) -> tuple[str, str]:
    """The house day and part of the day a moment falls in; before the first part starts it is the night before."""
    local = moment.astimezone()
    clock = local.strftime("%H:%M")
    started = [name for name, start in sorted(parts.items(), key=lambda kv: kv[1]) if start <= clock]
    if not started:
        return (local.date() - timedelta(days=1)).isoformat(), max(parts, key=lambda name: parts[name])
    return local.date().isoformat(), started[-1]


def day_words(moment: datetime) -> str:
    """A moment as a kept record says it, with its day and never "Today" (read later, that would be wrong): "Sun, Dec
    6, 1:28 AM", the house's time."""
    local = moment.astimezone()
    return f"{local:%a, %b} {local.day}, {local.strftime('%I').lstrip('0')}:{local:%M %p}"


def _settled_in(conn: sqlite3.Connection, reminder_id: int) -> set[str]:
    marks = ", ".join("?" for _ in SETTLED)
    rows = conn.execute(f"SELECT moment FROM reminder_records WHERE reminder_id = ? AND what IN ({marks}) "  # noqa: S608
                        "AND moment != ''", (reminder_id, *SETTLED)).fetchall()
    return {stamp(parse_iso8601_utc(r["moment"])) for r in rows}


def _pending(r: Reminder, parts: dict[str, str], settled: set[str]) -> list[Moment]:
    """The reminder's moments still to send: not settled, and not already past when it got its time."""
    if r.status != "open":
        return []
    since = parse_iso8601_utc(r.updated_at) - timedelta(minutes=1) if r.updated_at else None
    return [m for m in moments(r, parts) if stamp(m.at) not in settled and (since is None or m.at >= since)]


def _check_in_pending(r: Reminder, settled: set[str]) -> datetime | None:
    if r.status != "open" or not r.follow_up or not r.check_in_at:
        return None
    at = parse_iso8601_utc(r.check_in_at)
    return None if stamp(at) in settled else at


def _plan_sendings_in(conn: sqlite3.Connection, workspace_path: Path, reminder_id: int) -> None:
    """Set (or remove) a reminder's two sending wake-ups from its fields and records, inside the caller's
    transaction."""
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    if row is None:
        _unplan_sendings_in(conn, reminder_id)
        return
    parts = _parts_of_day(workspace_path)
    r = _roll_in(conn, _from_row(row), parts)
    settled = _settled_in(conn, reminder_id)
    pending = _pending(r, parts, settled)
    if pending:
        wake_ups.set_in(conn, KEEPER, due_purpose(reminder_id), pending[0].at)
    else:
        wake_ups.remove_in(conn, KEEPER, due_purpose(reminder_id))
    check_in = _check_in_pending(r, settled)
    if check_in is not None:
        wake_ups.set_in(conn, KEEPER, check_in_purpose(reminder_id), check_in)
    else:
        wake_ups.remove_in(conn, KEEPER, check_in_purpose(reminder_id))


def _unplan_sendings_in(conn: sqlite3.Connection, reminder_id: int) -> None:
    wake_ups.remove_in(conn, KEEPER, due_purpose(reminder_id))
    wake_ups.remove_in(conn, KEEPER, check_in_purpose(reminder_id))


def plan_sendings(workspace_path: Path, reminder_id: int) -> None:
    """Set a reminder's sending wake-ups again from what it is now (after a sending is recorded)."""
    with _writing(workspace_path) as conn:
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)


def plan_all_sendings(workspace_path: Path) -> int:
    """Every open reminder's sending wake-ups set again (the keeper's start). Answers how many reminders have one."""
    with _writing(workspace_path) as conn:
        ids = {int(r["id"]) for r in conn.execute("SELECT id FROM reminders WHERE status = 'open'").fetchall()}
        for row in conn.execute("SELECT purpose FROM wake_ups WHERE part = ?", (KEEPER,)).fetchall():
            sending = sending_of(row["purpose"])
            if sending is not None:
                ids.add(sending[1])
        for rid in sorted(ids):
            _plan_sendings_in(conn, workspace_path, rid)
        planned = conn.execute("SELECT COUNT(DISTINCT purpose) FROM wake_ups WHERE part = ? AND (purpose LIKE 'due:%' "
                               "OR purpose LIKE 'check_in:%')", (KEEPER,)).fetchone()[0]
        conn.commit()
    wake_ups.tell(workspace_path)
    return int(planned)


def due_now(workspace_path: Path, reminder_id: int, now: datetime) -> tuple[Reminder, Moment] | None:
    """The reminder and its earliest moment still to send whose time has come, or None (it changed, closed, or was
    sent meanwhile)."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            return None
        r = _from_row(row)
        pending = _pending(r, _parts_of_day(workspace_path), _settled_in(conn, reminder_id))
    ready = [m for m in pending if m.at <= now]
    return (r, ready[0]) if ready else None


def check_in_now(workspace_path: Path, reminder_id: int, now: datetime) -> tuple[Reminder, datetime] | None:
    """The reminder and its check-in's moment, when the check-in is still to send and its time has come."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            return None
        r = _from_row(row)
        at = _check_in_pending(r, _settled_in(conn, reminder_id))
    return (r, at) if at is not None and at <= now else None


def owner_of(workspace_path: Path, reminder_id: int) -> int | None:
    """The chat user a reminder belongs to, or None when it doesn't exist."""
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT user_id FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    return int(row["user_id"]) if row is not None else None


def due_with(workspace_path: Path, user_id: int, at: datetime, now: datetime) -> list[tuple[Reminder, Moment]]:
    """The person's reminders with a moment still to send at ``at`` exactly, whose time has come (``at`` <= ``now``):
    the ones brought up together, as one message. The earliest made first."""
    parts = _parts_of_day(workspace_path)
    found: list[tuple[Reminder, Moment]] = []
    with _connect(workspace_path) as conn:
        for row in conn.execute("SELECT * FROM reminders WHERE user_id = ? AND status = 'open' ORDER BY id",
                                (user_id,)).fetchall():
            r = _from_row(row)
            found += [(r, m) for m in _pending(r, parts, _settled_in(conn, r.id))
                      if stamp(m.at) == stamp(at) and m.at <= now][:1]
    return found


def check_ins_with(workspace_path: Path, user_id: int, at: datetime, now: datetime) -> list[Reminder]:
    """The person's reminders with a check-in still to send at ``at`` exactly, whose time has come: the check-ins
    said together, as one message (the agent plans the check-ins of one look at one moment)."""
    found: list[Reminder] = []
    with _connect(workspace_path) as conn:
        for row in conn.execute("SELECT * FROM reminders WHERE user_id = ? AND status = 'open' AND check_in_at != '' "
                                "ORDER BY id", (user_id,)).fetchall():
            r = _from_row(row)
            when = _check_in_pending(r, _settled_in(conn, r.id))
            if when is not None and stamp(when) == stamp(at) and when <= now:
                found.append(r)
    return found


def check_in_written(workspace_path: Path, reminder_ids: Iterable[int], at: datetime) -> datetime | None:
    """When what to ask at the check-ins of one moment was written: the look that planned them, the earliest one when
    they were planned at several. None when no record says."""
    written = []
    for rid in reminder_ids:
        planned = [r for r in records(workspace_path, rid)
                   if r.what == "check_in" and r.moment and stamp(parse_iso8601_utc(r.moment)) == stamp(at)]
        written += [parse_iso8601_utc(r.created_at) for r in planned[-1:]]
    return min(written, default=None)


def _after_check_in(conn: sqlite3.Connection, reminder_id: int, what: str, at: str) -> None:
    """What follows once a reminder's check-in at ``at`` is over (:data:`_CHECK_IN_OVER`), inside the caller's
    transaction. A next look that waited for it comes at the first look moment from now. With none set, Hiro's own idea
    closes. A fix: it stayed open for good, since nothing read it again. One the person asked for is never closed here:
    what they asked for may still be to do."""
    if what not in _CHECK_IN_OVER:
        return
    r = _from_row(conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone())
    if r.status != "open" or not r.check_in_at or stamp(parse_iso8601_utc(r.check_in_at)) != at:
        return
    if r.next_look:
        since = max(utc_now(), parse_iso8601_utc(at))
        if parse_iso8601_utc(r.next_look) <= since:
            conn.execute("UPDATE reminders SET next_look = ? WHERE id = ?", (utc_iso(next_moment(since)), reminder_id))
        _plan_look_in(conn, r.user_id)
        return
    if r.asked_by != "hiro":
        return
    now = utc_iso(utc_now())
    conn.execute("UPDATE reminders SET status = 'done', closed_at = ?, updated_at = ? WHERE id = ?",
                 (now, now, reminder_id))
    _record(conn, reminder_id, "done", "keeper")
    log.info(f"Reminders: {_named(r)} closed — Hiro's own idea, and its check-in is over", reminder_id=reminder_id,
             check_in=what)


def record_sending(workspace_path: Path, reminder_id: int, what: str, moment: datetime, detail: str = "") -> int:
    """Record what became of one of a reminder's moments (sent, failed, not_sent, held, or a failed try), then set its
    sending wake-ups again. A second "sent" for the same moment is not kept (its sending id). What follows a
    check-in that is over is done with it (:func:`_after_check_in`). Answers how many tries that moment has had."""
    at = stamp(moment)
    with _connect(workspace_path) as conn:
        if conn.execute("SELECT 1 FROM reminders WHERE id = ?", (reminder_id,)).fetchone() is None:
            return 0  # deleted meanwhile: nothing to record
        conn.execute(
            "INSERT OR IGNORE INTO reminder_records (reminder_id, what, moment, by_whom, detail, created_at) "
            "VALUES (?,?,?,?,?,?)", (reminder_id, what, at, "keeper", detail, utc_iso(utc_now())),
        )
        tries = conn.execute("SELECT COUNT(*) FROM reminder_records WHERE reminder_id = ? AND what = ? AND moment = ?",
                             (reminder_id, TRIED, at)).fetchone()[0]
        _after_check_in(conn, reminder_id, what, at)
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)
    return int(tries)


def add(workspace_path: Path, user_id: int, fields: ReminderFields, *, by_whom: str, detail: str = "") -> Reminder:
    """Keep a new reminder for chat user ``user_id``, with its record "added"."""
    now = utc_iso(utc_now())
    row = _to_row(fields)
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with _connect(workspace_path) as conn:
        cur = conn.execute(
            f"INSERT INTO reminders (user_id, {names}, status, created_at, updated_at) "  # noqa: S608 (fixed names)
            f"VALUES (?, {marks}, 'open', ?, ?)",
            (user_id, *row.values(), now, now),
        )
        rid = int(cur.lastrowid or 0)
        _record(conn, rid, "added", by_whom, detail)
        _plan_look_in(conn, user_id)
        _plan_sendings_in(conn, workspace_path, rid)
        conn.commit()
    wake_ups.tell(workspace_path)
    reminder = get(workspace_path, rid)
    assert reminder is not None
    return reminder


def change(workspace_path: Path, reminder_id: int, fields: ReminderFields, *, by_whom: str,
           detail: str = "") -> Reminder:
    """Write a reminder's words and fields as ``fields`` holds them, with its record "changed". The words are the
    agent's, so they are in line with the fields again."""
    row = _rewritten(fields)
    sets = ", ".join(f"{name} = ?" for name in row)
    with _connect(workspace_path) as conn:
        done = conn.execute(
            f"UPDATE reminders SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 (fixed names)
            (*row.values(), utc_iso(utc_now()), reminder_id),
        ).rowcount
        if not done:
            raise ReminderError("That reminder doesn't exist any more.")
        _record(conn, reminder_id, "changed", by_whom, detail)
        _plan_look_in(conn, _owner_in(conn, reminder_id))
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)
    reminder = get(workspace_path, reminder_id)
    assert reminder is not None
    return reminder


def close(workspace_path: Path, reminder_id: int, how: Closing, *, by_whom: str, detail: str = "") -> Reminder:
    """Close an open or paused reminder as done or dropped (cancelled), with its record. An open repeating reminder
    marked done is done for this time (:func:`_done_once_in`): it stays open at its next time, until its last."""
    now = utc_iso(utc_now())
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        current = _from_row(row) if row is not None else None
        if how == "done" and current is not None and current.status == "open" and current.repeat is not None:
            _done_once_in(conn, current, _parts_of_day(workspace_path), by_whom)
            _plan_sendings_in(conn, workspace_path, reminder_id)  # moves it to its next time
            _plan_look_in(conn, current.user_id)
            conn.commit()
            wake_ups.tell(workspace_path)
            after = get(workspace_path, reminder_id)
            assert after is not None
            return after
        done = conn.execute(
            "UPDATE reminders SET status = ?, closed_at = ?, updated_at = ? WHERE id = ? AND status IN ('open', 'paused')",
            (how, now, now, reminder_id),
        ).rowcount
        if not done:
            exists = conn.execute("SELECT status FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if exists is None:
                raise ReminderError("That reminder doesn't exist any more.")
            raise ReminderError(f"That reminder is already {exists['status']}.")
        _record(conn, reminder_id, how, by_whom, detail)
        _plan_look_in(conn, _owner_in(conn, reminder_id))
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)
    reminder = get(workspace_path, reminder_id)
    assert reminder is not None
    return reminder


def edit(workspace_path: Path, reminder_id: int, fields: ReminderFields, status: Status, *, by_whom: str) -> Reminder:
    """A person's own edit of a reminder (the page): its words, fields and status as given. A changed setting with
    the same words marks the words behind, for the reminder agent to bring in line; new words clear the mark. A change
    of status is recorded as what it is (done, dropped, paused, reopened), any other change as "changed"."""
    before = get(workspace_path, reminder_id)
    if before is None:
        raise ReminderError("That reminder doesn't exist any more.")
    was = ReminderFields.model_validate(before.model_dump(include=set(ReminderFields.model_fields)))
    words_new = fields.prompt != was.prompt
    # The aspects are the agent's words, never a setting the page changes; an emoji is in no words, so a new one asks
    # for no rewrite
    unset = {"prompt", "next_look", "aspects", "emoji"}
    settings_new = fields.model_dump(exclude=unset) != was.model_dump(exclude=unset)
    row = _to_row(fields)
    row["words_behind"] = 0 if words_new else int(before.words_behind or settings_new)
    if row["words_behind"] and fields.follow_up and status == "open":
        # The words are brought in line at a next look: the next look moment, unless one is set sooner
        soonest = next_moment(utc_now())
        planned = _moment(row["next_look"])
        if planned is None or planned > soonest:
            row["next_look"] = utc_iso(soonest)
    now = utc_iso(utc_now())
    # Ticking an open repeating reminder done is done for this time: it stays open, at its next time
    done_once = status == "done" and before.status == "open" and fields.repeat is not None
    if done_once:
        status = "open"
    closing = status in ("done", "dropped")
    row["status"] = status
    row["closed_at"] = (before.closed_at or now) if closing else ""
    sets = ", ".join(f"{name} = ?" for name in row)
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE reminders SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 (fixed names)
                     (*row.values(), now, reminder_id))
        if status != before.status:
            _record(conn, reminder_id, "reopened" if status == "open" else status, by_whom)
        if words_new or settings_new or fields.emoji != was.emoji:
            _record(conn, reminder_id, "changed", by_whom)
        if done_once:
            saved = _from_row(conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone())
            _done_once_in(conn, saved, _parts_of_day(workspace_path), by_whom)
        _plan_look_in(conn, before.user_id)
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)
    after = get(workspace_path, reminder_id)
    assert after is not None
    return after


# -- each time it came round, and what became of it -------------------------------------------------------------------

# ``unmarked``: its time passed and nobody said what became of it
TimeState = Literal["done", "missed", "unmarked", "coming"]
TimeAnswer = Literal["done", "missed", "unmarked"]
_ANSWER_OF: dict[str, str] = {"done": DONE_ONCE, "missed": MISSED_ONCE, "unmarked": UNMARKED}
_STATUS_OF: dict[str, Status] = {"done": "done", "missed": "dropped", "unmarked": "open"}


class ReminderTime(BaseModel):
    """One time a reminder came round, or comes round next: ``at`` (UTC, as :func:`stamp` writes it) names it."""

    at: str
    all_day: bool = Field(description="It has a day, and no time or part of the day")
    state: TimeState


def times_of(r: Reminder, history: Iterable[ReminderRecord], parts: dict[str, str], now: datetime) -> list[ReminderTime]:
    """A reminder's times, the oldest first. Pure.

    - One that happens once has its own: its date, its deadline when that is all it has, or when it was closed. Closed
      is its answer.
    - A repeating one has each time it moved on from or was answered, and the one coming while it is open. A date it
      only passed over (skipped, or already gone when it was written) is no time of its own.
    - A paused one has nothing coming."""
    all_day = not r.time and not r.part_of_day
    open_state: TimeState
    if r.repeat is None:
        if r.status == "paused":
            return []
        at = its_time(r, parts)
        if at is None and r.deadline:
            at, all_day = its_time(r.model_copy(update={"date": r.deadline, "time": "", "part_of_day": ""}), parts), True
        if at is None:
            at, all_day = _moment(r.closed_at), False
        if at is None:
            return []
        open_state = "unmarked" if at <= now else "coming"
        return [ReminderTime(at=stamp(at), all_day=all_day,
                             state={"done": "done", "dropped": "missed"}.get(r.status, open_state))]  # type: ignore[arg-type]
    seen: dict[str, set[str]] = {}
    for record in history:
        if record.moment:
            seen.setdefault(stamp(parse_iso8601_utc(record.moment)), set()).add(record.what)
    found = {at for at, what in seen.items()
             if what & set(ANSWERS) or (what & {NEXT_TIME, ENDED} and what & set(SETTLED))}
    main = its_time(r, parts) if r.status == "open" else None
    if main is not None:
        found.add(stamp(main))
    times = []
    for at in sorted(found):
        what = seen.get(at, set())
        open_state = "unmarked" if at <= stamp(now) else "coming"
        times.append(ReminderTime(at=at, all_day=all_day, state="done" if DONE_ONCE in what else
                                  "missed" if MISSED_ONCE in what else open_state))
    return times


def times(workspace_path: Path, r: Reminder, history: Iterable[ReminderRecord]) -> list[ReminderTime]:
    """:func:`times_of` now, with the house's parts of the day."""
    return times_of(r, history, _parts_of_day(workspace_path), utc_now())


def mark(workspace_path: Path, reminder_id: int, moments: Iterable[datetime], answer: TimeAnswer, *,
         by_whom: str) -> Reminder:
    """Say what became of some of a reminder's times (:func:`times_of`): done, missed, or ``unmarked`` to take the
    answer back. One that happens once is closed by it (done or cancelled) and opened again. For a repeating one each
    time is answered on its own: its coming time answered moves it on, and taken back brings it back to that time. All
    the times are marked, or none."""
    wanted = sorted({stamp(m) for m in moments})
    with _writing(workspace_path) as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            raise ReminderError("That reminder doesn't exist any more.")
        r = _from_row(row)
        parts = _parts_of_day(workspace_path)
        states = {t.at: t.state for t in times_of(r, _records_in(conn, reminder_id), parts, utc_now())}
        if not wanted or any(at not in states for at in wanted):
            raise ReminderError("That reminder has changed, so it no longer comes at that time.")
        if r.repeat is None:
            _close_as_in(conn, r, _STATUS_OF[answer], by_whom)
        else:
            for at in wanted:
                if states[at] == answer or (answer == "unmarked" and states[at] == "coming"):
                    continue  # it is so already
                _answer_in(conn, reminder_id, _ANSWER_OF[answer], by_whom, parse_iso8601_utc(at))
                if answer == "unmarked":
                    _back_to_in(conn, reminder_id, at, parts)
        _plan_look_in(conn, r.user_id)
        _plan_sendings_in(conn, workspace_path, reminder_id)  # moves it on once its coming time is answered
        conn.commit()
    wake_ups.tell(workspace_path)
    after = get(workspace_path, reminder_id)
    assert after is not None
    return after


def _close_as_in(conn: sqlite3.Connection, r: Reminder, status: Status, by_whom: str) -> None:
    """Give a reminder that happens once this status, recorded as what it is, inside the caller's transaction."""
    if r.status == status:
        return
    now = utc_iso(utc_now())
    closed_at = "" if status == "open" else r.closed_at or now
    conn.execute("UPDATE reminders SET status = ?, closed_at = ?, updated_at = ? WHERE id = ?",
                 (status, closed_at, now, r.id))
    _record(conn, r.id, "reopened" if status == "open" else status, by_whom)


def _back_to_in(conn: sqlite3.Connection, reminder_id: int, at: str, parts: dict[str, str]) -> None:
    """Bring a repeating reminder back to the time at ``at``, whose answer was just taken back, when that answer is all
    that moved it on (or ended it): the time is still ahead, or it counts from when it was done. Any other time is
    behind it either way."""
    r = _from_row(conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone())
    step = conn.execute("SELECT id, what, moment FROM reminder_records WHERE reminder_id = ? AND what IN (?, ?) "
                        "ORDER BY id DESC LIMIT 1", (reminder_id, NEXT_TIME, ENDED)).fetchone()
    if r.repeat is None or step is None or stamp(parse_iso8601_utc(step["moment"])) != at:
        return
    if r.status != ("open" if step["what"] == NEXT_TIME else "done"):
        return  # closed or paused since
    if at <= stamp(utc_now()) and r.repeat.counted_from != "done":
        return
    local = parse_iso8601_utc(at).astimezone()
    was = r.model_copy(update={"date": local.date().isoformat(),
                               "time": local.strftime("%H:%M") if r.repeat.unit == "hour" else r.time})
    main = its_time(was, parts)
    if main is None or stamp(main) != at:
        return  # its hour was changed since
    conn.execute("UPDATE reminders SET date = ?, time = ?, status = 'open', closed_at = '', updated_at = ? WHERE id = ?",
                 (was.date, was.time, utc_iso(utc_now()), reminder_id))
    conn.execute("DELETE FROM reminder_records WHERE id = ?", (step["id"],))  # it hasn't moved on after all


def _owner_in(conn: sqlite3.Connection, reminder_id: int) -> int:
    return int(conn.execute("SELECT user_id FROM reminders WHERE id = ?", (reminder_id,)).fetchone()["user_id"])


def get(workspace_path: Path, reminder_id: int) -> Reminder | None:
    with _connect(workspace_path) as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    return _from_row(row) if row is not None else None


def of_user(workspace_path: Path, user_id: int, statuses: Iterable[str] | None = None) -> list[Reminder]:
    """A person's reminders, the newest change first; only those in ``statuses`` when given."""
    query = "SELECT * FROM reminders WHERE user_id = ?"
    args: list[Any] = [user_id]
    wanted = list(statuses or [])
    if wanted:
        query += f" AND status IN ({', '.join('?' for _ in wanted)})"
        args += wanted
    with _connect(workspace_path) as conn:
        rows = conn.execute(query + " ORDER BY updated_at DESC, id DESC", args).fetchall()
    return [_from_row(r) for r in rows]


def users_of(workspace_path: Path, reminder_id: int) -> list[int]:
    """The chat user a reminder belongs to, as a list (none when it doesn't exist): a tool's ``record_users``."""
    reminder = get(workspace_path, reminder_id)
    return [reminder.user_id] if reminder is not None else []


def nearest_open(workspace_path: Path, user_id: int, around: Date, count: int, *, dated: bool = True) -> list[Reminder]:
    """The ``count`` open reminders a new note is compared with: those whose date is nearest ``around``, before or
    after, then those with no date, the newest change first. ``dated=False`` (a note with no date) puts the reminders
    with no date first."""
    mine = of_user(workspace_path, user_id, ["open", "paused"])
    with_date = sorted((r for r in mine if r.date), key=lambda r: abs((Date.fromisoformat(r.date) - around).days))
    without = [r for r in mine if not r.date]
    ordered = with_date + without if dated else without + with_date
    return ordered[:count]


def find(
    workspace_path: Path,
    user_id: int,
    *,
    words: str = "",
    date_from: str = "",
    date_to: str = "",
    about_person: str = "",
    place: str = "",
    state: Literal["open", "closed", "all"] = "open",
) -> list[Reminder]:
    """A person's reminders that match: every word in its title, words, person or place (any case); its date within
    the range (one with no date matches no range); its person named; its place named. Open (and paused), closed, or
    all; the nearest date first, then those with no date."""
    statuses = {"open": ["open", "paused"], "closed": ["done", "dropped"], "all": []}[state]
    found = []
    terms = [t for t in words.lower().split() if t]
    who = about_person.strip().lower()
    where = place.strip().lower()
    for r in of_user(workspace_path, user_id, statuses):
        text = " ".join((r.title, r.prompt, r.about_person, r.place)).lower()
        if any(t not in text for t in terms):
            continue
        if who and who not in r.about_person.lower():
            continue
        # Either way round: "the supermarket" finds "supermarket", and "supermarket" finds "the big supermarket"
        if where and (not r.place or (where not in r.place.lower() and r.place.lower() not in where)):
            continue
        if (date_from or date_to) and not r.date:
            continue
        if date_from and r.date < date_from:
            continue
        if date_to and r.date > date_to:
            continue
        found.append(r)
    return sorted(found, key=lambda r: (not r.date, r.date, r.time))


def records(workspace_path: Path, reminder_id: int) -> list[ReminderRecord]:
    """What happened to a reminder, the oldest first."""
    with _connect(workspace_path) as conn:
        return _records_in(conn, reminder_id)


def _records_in(conn: sqlite3.Connection, reminder_id: int) -> list[ReminderRecord]:
    rows = conn.execute(
        "SELECT * FROM reminder_records WHERE reminder_id = ? ORDER BY created_at, id", (reminder_id,)
    ).fetchall()
    return [ReminderRecord.model_validate(dict(r)) for r in rows]


def delete(workspace_path: Path, reminder_id: int) -> bool:
    """Delete a reminder and its records; False when it didn't exist."""
    with _connect(workspace_path) as conn:
        owner = conn.execute("SELECT user_id FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        gone = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,)).rowcount
        if owner is not None:
            _plan_look_in(conn, int(owner["user_id"]))
        _unplan_sendings_in(conn, reminder_id)
        conn.commit()
    if gone:
        wake_ups.tell(workspace_path)
    return bool(gone)


# -- a next look ---------------------------------------------------------------------------------------------------

LookOutcome = Literal["nothing_yet", "check_in", "changed", "over"]


def due_for_look(workspace_path: Path, user_id: int, now: datetime) -> list[Reminder]:
    """The person's reminders whose next look has arrived, and no others: open, followed up, no check-in of theirs on
    its way (:func:`_look_comes_in`), the earliest first."""
    with _connect(workspace_path) as conn:
        return [r for at, r in _looks_in(conn, user_id) if at <= now]


def apply_look(workspace_path: Path, seen: Reminder, outcome: LookOutcome, *, next_look: str = "",
               check_in_at: str = "", check_in_note: str = "", fields: ReminderFields | None = None,
               closing: Closing = "done", why: str = "") -> Reminder | None:
    """Keep what the reminder agent decided about one reminder at a next look, as one write that checks again: None
    (nothing written) when the reminder changed since it was read, or is no longer open, so a person's edit made while
    the agent thought always wins. ``next_look`` and ``check_in_at`` are UTC ISO ("" = none).

    - ``nothing_yet``: only its next look moves (no record: nothing about it changed).
    - ``check_in``: the moment and words of a check-in, and its next look; recorded "check_in" at that moment.
    - ``changed``: its words and fields rewritten (``fields``, its next look with them); recorded "changed".
    - ``over``: closed as done or dropped; recorded so.
    The person's next-look wake-up is set again in the same write."""
    now = utc_iso(utc_now())
    with _writing(workspace_path) as conn:
        still = conn.execute("SELECT 1 FROM reminders WHERE id = ? AND updated_at = ? AND status = 'open'",
                             (seen.id, seen.updated_at)).fetchone()
        if still is None:
            return None
        if outcome == "nothing_yet":
            conn.execute("UPDATE reminders SET next_look = ? WHERE id = ?", (next_look, seen.id))
        elif outcome == "check_in":
            conn.execute("UPDATE reminders SET check_in_at = ?, check_in_note = ?, next_look = ?, updated_at = ? "
                         "WHERE id = ?", (check_in_at, check_in_note, next_look, now, seen.id))
            _record(conn, seen.id, "check_in", "agent", check_in_note, moment=check_in_at)
        elif outcome == "changed":
            assert fields is not None
            row = _rewritten(fields)
            sets = ", ".join(f"{name} = ?" for name in row)
            conn.execute(f"UPDATE reminders SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 (fixed names)
                         (*row.values(), now, seen.id))
            _record(conn, seen.id, "changed", "agent", why)
        else:
            conn.execute("UPDATE reminders SET status = ?, closed_at = ?, updated_at = ? WHERE id = ?",
                         (closing, now, now, seen.id))
            _record(conn, seen.id, closing, "agent", why)
        _plan_look_in(conn, seen.user_id)
        _plan_sendings_in(conn, workspace_path, seen.id)
        conn.commit()
    wake_ups.tell(workspace_path)
    return get(workspace_path, seen.id)


def put_off_looks(workspace_path: Path, seen: Iterable[Reminder], until: datetime) -> int:
    """Move the next look of reminders a look couldn't read (its AI call failed, or the agent left one out) to
    ``until``, each only when it hasn't changed since it was read. Answers how many moved."""
    moved = 0
    users: set[int] = set()
    with _connect(workspace_path) as conn:
        for r in seen:
            moved += conn.execute(
                "UPDATE reminders SET next_look = ? WHERE id = ? AND updated_at = ? AND next_look = ? "
                "AND status = 'open'", (utc_iso(until), r.id, r.updated_at, r.next_look),
            ).rowcount
            users.add(r.user_id)
        for user in users:
            _plan_look_in(conn, user)
        conn.commit()
    wake_ups.tell(workspace_path)
    return moved


# -- words for people ----------------------------------------------------------------------------------------------

_DID = {"added": "Kept", "changed": "Changed", "done": "Marked done", "dropped": "Cancelled", "paused": "Paused",
        "reopened": "Opened again", "sent": "Brought up", "failed": "Not sent: the message failed", "held": "Held",
        "answered": "Answered", "check_in": "A check-in planned", "not_sent": "Not sent",
        "tried": "Tried, the message failed", "done_once": "Done for this time", "missed_once": "Missed this time",
        "unmarked": "No longer marked", "next_time": "Moved to its next time",
        "ended": "Ended: its last time passed"}
_WITH_WHY = ("held", "not_sent", "tried", "failed", *ANSWERS, "next_time")
_BY = {"hiro": "by Hiro, from your conversation", "page": "on this page", "owner": "by the owner",
       "agent": "by the reminder agent, looking again"}


def history_words(record: ReminderRecord) -> str:
    """One record as a person reads it: "Kept by Hiro, from your conversation", "Marked done on this page"."""
    did = _DID.get(record.what, record.what.capitalize())
    if record.what in _WITH_WHY and record.detail:
        return f"{did}: {record.detail}"  # what held it or stopped it ("Held: quiet hours, until 7:00 AM")
    by = _BY.get(record.by_whom, "")
    return f"{did} {by}".strip()


_PARTS = {"morning": "in the morning", "afternoon": "in the afternoon", "evening": "in the evening",
          "night": "at night"}


def repeat_words(rep: Repeat) -> str:
    """How a reminder comes round again, in words: "Every day", "Every 3 months"."""
    return f"Every {rep.unit}" if rep.every == 1 else f"Every {rep.every} {rep.unit}s"


def when_words(r: ReminderFields, today: Date | None = None) -> str:
    """When a reminder is, in words: "Tue, Dec 8, 3:00 PM", "Today, in the morning", "every 3 months", "no date"."""
    parts: list[str] = []
    if r.date:
        day = Date.fromisoformat(r.date)
        if r.time:
            hour, minute = (int(x) for x in r.time.split(":"))
            moment = datetime(day.year, day.month, day.day, hour, minute).astimezone()
            now = datetime.combine(today, datetime.min.time()).astimezone() if today else None
            parts.append(human_datetime(moment, now))
        else:
            ref = today or datetime.now().astimezone().date()  # the house's day
            gap = (day - ref).days
            parts.append("Today" if gap == 0 else "Tomorrow" if gap == 1 else "Yesterday" if gap == -1
                         else day.strftime("%a, %b ") + str(day.day) + ("" if day.year == ref.year else f", {day.year}"))
    if r.part_of_day and not r.time:
        parts.append(_PARTS[r.part_of_day])
    if r.repeat:
        parts.append(repeat_words(r.repeat).lower())
    if r.deadline:
        parts.append(f"before {r.deadline}")
    return ", ".join(parts) if parts else "no date"


def short_line(r: Reminder, today: Date | None = None) -> str:
    """One reminder as one short line, for Hiro and the command line: "#12 Dentist · Tue, Dec 8, 3:00 PM · open". Hiro's
    own idea says no time: nothing is ever sent at it (a fix: Hiro read it, and promised the person a nudge then)."""
    bits = [f"#{r.id} {r.title}"]
    if r.asked_by != "hiro":
        bits.append(when_words(r, today))
    if r.about_person:
        bits.append(f"about {r.about_person}")
    if r.place:
        bits.append(f"at {r.place}")
    bits.append(r.status)
    if r.asked_by == "hiro":
        # Says whose idea it is: Hiro keeps it quietly, and asks about it when it comes back
        bits.append("your own, the person never asked for it")
    return " · ".join(bits)
