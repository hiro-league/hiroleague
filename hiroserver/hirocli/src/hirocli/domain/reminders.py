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
- Each change writes a record (``reminder_records``): what happened, who did it, and its moment for a sending.

All functions are synchronous over short connections (the CLI, the admin's threads, a tool run off the loop).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from datetime import date as Date
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from hiro_commons.log import Logger
from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso, utc_now
from pydantic import BaseModel, Field, field_validator

from . import wake_ups
from .data_store import data_db_path, ensure_data_db

log = Logger.get("REMINDERS")

Importance = Literal["weak", "medium", "strong"]
Status = Literal["open", "done", "dropped", "paused"]
PartOfDay = Literal["", "morning", "afternoon", "evening", "night"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
AskedBy = Literal["person", "hiro"]
# How a reminder is closed: done, or cancelled (dropped)
Closing = Literal["done", "dropped"]

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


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


class ReminderFields(BaseModel):
    """What one reminder holds, its words and its fields (the design's section 7), as the reminder agent writes it
    and the page edits it."""

    title: str = Field(min_length=1, max_length=200, description="A short title")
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
    next_look: str = Field(default="", description="When it is read again, UTC ISO (a moment with no zone is the "
                                                   "house's); empty = none")

    check_dates = field_validator("date", "deadline")(_a_date)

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


_COLUMNS = ("title", "prompt", "about_person", "place", "date", "time", "part_of_day", "deadline", "early_alerts",
            "repeat", "importance", "asked_by", "follow_up", "next_look")


def _connect(workspace_path: Path) -> sqlite3.Connection:
    ensure_data_db(workspace_path)
    conn = sqlite3.connect(str(data_db_path(workspace_path)))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # a deleted reminder takes its records (the cascade)
    return conn


def _to_row(fields: ReminderFields) -> dict[str, Any]:
    row = fields.model_dump(include=set(_COLUMNS))
    row["early_alerts"] = json.dumps(fields.early_alerts)
    row["repeat"] = fields.repeat.model_dump_json() if fields.repeat else ""
    row["follow_up"] = 1 if fields.follow_up else 0
    return row


def _from_row(row: sqlite3.Row) -> Reminder:
    data = dict(row)
    data["early_alerts"] = json.loads(data["early_alerts"] or "[]")
    data["repeat"] = json.loads(data["repeat"]) if data["repeat"] else None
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


def _plan_look_in(conn: sqlite3.Connection, user_id: int) -> None:
    """Set the person's next-look wake-up at their earliest next look (open reminders Hiro follows up), or remove it
    when they have none. Inside the transaction that changed their reminders, so the two never disagree."""
    rows = conn.execute(
        "SELECT next_look FROM reminders WHERE user_id = ? AND status = 'open' AND follow_up = 1 AND next_look != ''",
        (user_id,),
    ).fetchall()
    looks = [m for m in (_moment(r["next_look"]) for r in rows) if m is not None]
    if looks:
        wake_ups.set_in(conn, KEEPER, look_purpose(user_id), min(looks))
    else:
        wake_ups.remove_in(conn, KEEPER, look_purpose(user_id))


def plan_look(workspace_path: Path, user_id: int) -> None:
    """Set (or remove) a person's next-look wake-up from their reminders as they are now."""
    with _connect(workspace_path) as conn:
        _plan_look_in(conn, user_id)
        conn.commit()
    wake_ups.tell(workspace_path)


def plan_all_looks(workspace_path: Path) -> int:
    """Every person's next-look wake-up set again from their reminders (the keeper's start: reminders kept before the
    scheduler existed, or a list that drifted). Answers how many people have one."""
    with _connect(workspace_path) as conn:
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
# already past when the reminder got its time is never sent. A repeating reminder is brought up by the next phase.

# The records that settle a moment, and the one that counts a failed try
SETTLED = ("sent", "failed", "not_sent", "held")
TRIED = "tried"
# How long a moment stays worth sending when it couldn't go at its time (Hiro was off, or the gate held it). These
# stand in until the aspects ("what time does to it") judge it for each reminder.
# A due reminder sent this long after its moment is not sent at all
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


class Moment(BaseModel):
    """One moment a reminder is brought up at: ``at`` (UTC), and how many minutes before its time (0 = its time)."""

    at: datetime
    alert_min: int = 0


def _parts_of_day(workspace_path: Path) -> dict[str, str]:
    """When each part of the day starts, as the owner set it (``prefs.reminders.parts_of_day``)."""
    from ..runtime.preferences_runtime import preferences_runtime_for

    return preferences_runtime_for(workspace_path).current.reminders.parts_of_day.model_dump()


def its_time(r: ReminderFields, parts: dict[str, str]) -> datetime | None:
    """A reminder's own moment (UTC), from its date: its time, else the start of its part of the day, else the start of
    the morning (a day with no time). None with no date, and for a repeating reminder (the next phase)."""
    if not r.date or r.repeat is not None:
        return None
    clock = r.time or parts.get(r.part_of_day or "morning") or parts["morning"]
    day = Date.fromisoformat(r.date)
    hour, minute = (int(x) for x in clock.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(UTC)


def moments(r: ReminderFields, parts: dict[str, str]) -> list[Moment]:
    """Every moment a reminder is brought up at, the earliest first: each early alert, then its time."""
    main = its_time(r, parts)
    if main is None:
        return []
    found = [Moment(at=main - timedelta(minutes=m), alert_min=m) for m in r.early_alerts]
    return sorted([*found, Moment(at=main)], key=lambda m: m.at)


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
    r = _from_row(row)
    settled = _settled_in(conn, reminder_id)
    pending = _pending(r, _parts_of_day(workspace_path), settled)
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
    with _connect(workspace_path) as conn:
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)


def plan_all_sendings(workspace_path: Path) -> int:
    """Every open reminder's sending wake-ups set again (the keeper's start). Answers how many reminders have one."""
    with _connect(workspace_path) as conn:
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


def record_sending(workspace_path: Path, reminder_id: int, what: str, moment: datetime, detail: str = "") -> int:
    """Record what became of one of a reminder's moments (sent, failed, not_sent, held, or a failed try), then set its
    sending wake-ups again. A second "sent" for the same moment is not kept (its sending id). Answers how many tries
    that moment has had."""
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
    row = _to_row(fields)
    row["words_behind"] = 0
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
    """Close an open or paused reminder as done or dropped (cancelled), with its record."""
    now = utc_iso(utc_now())
    with _connect(workspace_path) as conn:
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
    settings_new = fields.model_dump(exclude={"prompt", "next_look"}) != was.model_dump(exclude={"prompt", "next_look"})
    row = _to_row(fields)
    row["words_behind"] = 0 if words_new else int(before.words_behind or settings_new)
    if row["words_behind"] and fields.follow_up and status == "open":
        # The words are brought in line at a next look: the next look moment, unless one is set sooner
        soonest = next_moment(utc_now())
        planned = _moment(row["next_look"])
        if planned is None or planned > soonest:
            row["next_look"] = utc_iso(soonest)
    now = utc_iso(utc_now())
    closing = status in ("done", "dropped")
    row["status"] = status
    row["closed_at"] = (before.closed_at or now) if closing else ""
    sets = ", ".join(f"{name} = ?" for name in row)
    with _connect(workspace_path) as conn:
        conn.execute(f"UPDATE reminders SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 (fixed names)
                     (*row.values(), now, reminder_id))
        if status != before.status:
            _record(conn, reminder_id, "reopened" if status == "open" else status, by_whom)
        if words_new or settings_new:
            _record(conn, reminder_id, "changed", by_whom)
        _plan_look_in(conn, before.user_id)
        _plan_sendings_in(conn, workspace_path, reminder_id)
        conn.commit()
    wake_ups.tell(workspace_path)
    after = get(workspace_path, reminder_id)
    assert after is not None
    return after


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
    state: Literal["open", "closed", "all"] = "open",
) -> list[Reminder]:
    """A person's reminders that match: every word in its title, words, person or place (any case); its date within
    the range (one with no date matches no range); its person named. Open (and paused), closed, or all; the nearest
    date first, then those with no date."""
    statuses = {"open": ["open", "paused"], "closed": ["done", "dropped"], "all": []}[state]
    found = []
    terms = [t for t in words.lower().split() if t]
    who = about_person.strip().lower()
    for r in of_user(workspace_path, user_id, statuses):
        text = " ".join((r.title, r.prompt, r.about_person, r.place)).lower()
        if any(t not in text for t in terms):
            continue
        if who and who not in r.about_person.lower():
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
    """The person's reminders whose next look has arrived, and no others: open, followed up, the earliest first."""
    due = [r for r in of_user(workspace_path, user_id, ["open"])
           if r.follow_up and r.next_look and parse_iso8601_utc(r.next_look) <= now]
    return sorted(due, key=lambda r: r.next_look)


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
    with _connect(workspace_path) as conn:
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
            row = _to_row(fields)
            row["words_behind"] = 0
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
        "tried": "Tried, the message failed"}
_WITH_WHY = ("held", "not_sent", "tried", "failed")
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
        unit = r.repeat.unit if r.repeat.every == 1 else f"{r.repeat.every} {r.repeat.unit}s"
        parts.append(f"every {unit}")
    if r.deadline:
        parts.append(f"before {r.deadline}")
    return ", ".join(parts) if parts else "no date"


def short_line(r: Reminder, today: Date | None = None) -> str:
    """One reminder as one short line, for Hiro and the command line: "#12 Dentist · Tue, Dec 8, 3:00 PM · open"."""
    bits = [f"#{r.id} {r.title}", when_words(r, today)]
    if r.about_person:
        bits.append(f"about {r.about_person}")
    if r.place:
        bits.append(f"at {r.place}")
    bits.append(r.status)
    return " · ".join(bits)
