"""The permission gate (Hiro Row 1 - Mind A, phase 6): every event the hub receives is judged here before its route.

A rule is given an event's facts, the limits and what Hiro started today, and answers pass, wait until a moment, drop,
or nothing to say. The rules run in order and the first answer decides; an event no rule speaks on passes. A rule
never reads an event's kind by name: only its facts (when it loses its value, who chose its moment, how pressing it
is, who it is for). A limit is one rule with one setting (``prefs.limits``), so a new limit changes no other code.

    1. Still worth sending: an event that lost its value is dropped.
    2. A notice of the house passes (a part went down or is back): it is never Hiro's initiative.
    3. A moment the person chose passes (their message, a due reminder).
    4. An event whose importance is strong passes.
    5. Each limit: Hiro starts nothing (drop); quiet hours, the gap, the most messages in a day, the most left
       unanswered, the most spent (wait).

What Hiro started is counted from the conversations (each message it started is marked ``started_by_hiro``) and the AI
usage of its wording (use :data:`USE_STARTED`), each person's own, over the house's day. Those counts are read only
when a rule needs them: a person's message passes on its facts alone, with no read.

The gate decides; it never words, sends or keeps. The hub keeps what must wait in the gate's waiting list
(``domain/held_events.py``) and asks the gate again at each review.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

from hiro_commons.timestamps import human_datetime, parse_iso8601_utc, utc_iso

from ..domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from ..domain.preferences.models_limits import LimitsPreferences
from .event_hub import CHOSEN_BY_HOUSE, CHOSEN_BY_PERSON, Event

PASS, WAIT, DROP = "pass", "wait", "drop"
# What a rule that has nothing to say answers, in a judgment's checks: the rules after it decide
NEXT = "next"

# What wording a message Hiro starts is spent as, in AI usage: the most-spent limit reads it back
USE_STARTED = "hiro_started"
# The key a message Hiro started carries in its metadata (delivery writes it, the counts read it)
STARTED_KEY = "started_by_hiro"


@dataclass(frozen=True)
class RuleCheck:
    """One rule the gate read in a judgment, and its answer: pass, wait, drop, or next (nothing to say). ``label`` is
    the rule as a person names it; ``words`` why, when it answered."""

    rule: str
    label: str
    answer: str
    words: str = ""


@dataclass(frozen=True)
class Verdict:
    """A rule's answer: ``answer`` is pass, wait or drop; ``rule`` the rule's name; ``words`` why, for a person and the
    logs ("quiet hours, until Tomorrow, 7:00 AM"); ``until`` when a wait ends. ``checks``: every rule the gate read to
    reach it, in order, the deciding one last (the Events page shows them); a verdict is the same whatever its
    checks."""

    answer: str
    rule: str
    words: str
    until: datetime | None = None
    checks: tuple[RuleCheck, ...] = field(default=(), compare=False)

    @property
    def label(self) -> str:
        """The deciding rule as a person names it."""
        return self.checks[-1].label if self.checks else self.rule


def house_day_start(now: datetime) -> datetime:
    """Midnight of the house's day (the server's own zone) that holds ``now``, as an aware moment."""
    local = now.astimezone()
    return datetime.combine(local.date(), time(), tzinfo=local.tzinfo).astimezone()


def _at_clock(day: datetime, clock: str) -> datetime:
    hour, minute = (int(x) for x in clock.split(":"))
    local = day.astimezone()
    return datetime(local.year, local.month, local.day, hour, minute).astimezone()


def quiet_until(now: datetime, quiet_from: str, quiet_to: str) -> datetime | None:
    """When quiet hours end, when ``now`` is inside them (they may run past midnight); None outside, or when they
    start and end at the same time (no quiet hours)."""
    if quiet_from == quiet_to:
        return None
    start_today, end_today = _at_clock(now, quiet_from), _at_clock(now, quiet_to)
    if start_today < end_today:  # inside one day (13:00 to 15:00)
        return end_today if start_today <= now < end_today else None
    # across midnight (23:00 to 07:00): this morning's end, or tomorrow's
    if now < end_today:
        return end_today
    if now >= start_today:
        return _at_clock(now + timedelta(days=1), quiet_to)
    return None


class StartedToday:
    """What Hiro started for one person: read once, on first use (a rule that needs it), off the loop."""

    def __init__(self, workspace_path: Path, person: str, now: datetime) -> None:
        self._path = workspace_path
        self._person = person
        self._now = now

    @cached_property
    def _messages(self) -> tuple[int, int, datetime | None]:
        """(started today, of them unanswered, the last one Hiro started at any time)."""
        ensure_data_db(self._path)
        day = utc_iso(house_day_start(self._now))
        with sqlite3.connect(str(data_db_path(self._path))) as conn:
            if self._person:
                users = [int(r[0]) for r in conn.execute("SELECT id FROM users WHERE person_id = ?", (self._person,))]
            else:
                users = [get_default_user_id(self._path)]
            if not users:
                return 0, 0, None
            marks = ", ".join("?" for _ in users)
            started = (f"FROM messages m JOIN channels c ON c.id = m.channel_id WHERE c.user_id IN ({marks}) "  # noqa: S608
                       f"AND json_extract(m.metadata, '$.{STARTED_KEY}') IS NOT NULL")
            rows = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM messages a WHERE a.channel_id = m.channel_id AND a.sender_type = 'user' "
                f"AND a.created_at > m.created_at) {started} AND m.created_at >= ?", (*users, day),
            ).fetchall()
            last = conn.execute(f"SELECT MAX(m.created_at) {started}", users).fetchone()[0]
        answered = sum(1 for r in rows if r[0])
        return len(rows), len(rows) - answered, parse_iso8601_utc(last) if last else None

    @property
    def count(self) -> int:
        return self._messages[0]

    @property
    def unanswered(self) -> int:
        return self._messages[1]

    @property
    def last_at(self) -> datetime | None:
        return self._messages[2]

    @cached_property
    def spent(self) -> float:
        """Dollars spent today wording what Hiro started for this person (AI usage, by the hour)."""
        from ..domain.db import db_path
        from ..services.ai_usage.store import hour_key, local_day_start

        with sqlite3.connect(str(db_path(self._path))) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost), 0) FROM ai_calls WHERE use_id = ? AND person_id = ? AND hour >= ?",
                (USE_STARTED, self._person, hour_key(local_day_start(self._now))),
            ).fetchone()
        return float(row[0] or 0.0)


class Rule(Protocol):
    """One rule of the gate. ``label``: the rule as a person names it; ``reads_counts``: it needs what Hiro started
    today (a read, off the loop); ``reads_limits``: it needs the limits (the settings)."""

    name: str
    label: str
    reads_counts: bool
    reads_limits: bool

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime,
              started: StartedToday) -> Verdict | None: ...


@dataclass(frozen=True)
class StillWorthSending:
    name: str = "still_worth_sending"
    label: str = "Still worth sending"
    reads_counts: bool = False
    reads_limits: bool = False

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        if event.loses_value_at is not None and event.loses_value_at <= now:
            return Verdict(DROP, self.name, f"it lost its value at {human_datetime(event.loses_value_at, now)}")
        return None


@dataclass(frozen=True)
class HouseNotice:
    name: str = "house_notice"
    label: str = "A notice of the house"
    reads_counts: bool = False
    reads_limits: bool = False

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        # The core telling the owner about itself (a part down, a part back): the limits are about Hiro's own
        # initiative, and a notice that the phones are down must not wait behind them (Ground B, phase 6)
        if event.chosen_by == CHOSEN_BY_HOUSE:
            return Verdict(PASS, self.name, "a notice of the house about itself")
        return None


@dataclass(frozen=True)
class PersonChose:
    name: str = "person_chose"
    label: str = "A moment the person chose"
    reads_counts: bool = False
    reads_limits: bool = False

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        # Only what the person asked for or agreed to: the limits are about Hiro's own initiative (an implicit reminder
        # is Hiro's, whoever its time follows from)
        if event.chosen_by == CHOSEN_BY_PERSON and event.explicit:
            return Verdict(PASS, self.name, "the person chose its moment")
        return None


@dataclass(frozen=True)
class StrongImportance:
    name: str = "strong_importance"
    label: str = "Strong importance"
    reads_counts: bool = False
    reads_limits: bool = False

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        # Strong importance passes only what the person asked for or agreed to, never what Hiro thought of by itself
        if event.pressing == "strong" and event.explicit:
            return Verdict(PASS, self.name, "its importance is strong, and the person asked for it")
        return None


@dataclass(frozen=True)
class StartsNothing:
    name: str = "starts_nothing"
    label: str = "Hiro starts nothing"
    reads_counts: bool = False
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        return Verdict(DROP, self.name, "Hiro starts nothing (Don't start conversations)") if limits.starts_nothing \
            else None


@dataclass(frozen=True)
class QuietHours:
    name: str = "quiet_hours"
    label: str = "Quiet hours"
    reads_counts: bool = False
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        until = quiet_until(now, limits.quiet_from, limits.quiet_to)
        if until is None:
            return None
        return Verdict(WAIT, self.name, f"quiet hours, until {human_datetime(until, now)}", until)


@dataclass(frozen=True)
class Gap:
    name: str = "gap"
    label: str = "Gap between messages Hiro starts"
    reads_counts: bool = True
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        if limits.gap_hours <= 0 or started.last_at is None:
            return None
        until = started.last_at + timedelta(hours=limits.gap_hours)
        if until <= now:
            return None
        return Verdict(WAIT, self.name, f"the gap of {limits.gap_hours:g} h since the last message Hiro started, "
                                        f"until {human_datetime(until, now)}", until)


def _next_day(now: datetime) -> datetime:
    return house_day_start(house_day_start(now) + timedelta(hours=36))


@dataclass(frozen=True)
class MostPerDay:
    name: str = "most_per_day"
    label: str = "Most messages Hiro starts in a day"
    reads_counts: bool = True
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        if limits.most_per_day <= 0 or started.count < limits.most_per_day:
            return None
        until = _next_day(now)
        return Verdict(WAIT, self.name, f"{started.count} messages Hiro started today, the most in a day is "
                                        f"{limits.most_per_day}; until {human_datetime(until, now)}", until)


@dataclass(frozen=True)
class MostUnanswered:
    name: str = "most_unanswered"
    label: str = "Most left unanswered in a day"
    reads_counts: bool = True
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        if limits.most_unanswered <= 0 or started.unanswered < limits.most_unanswered:
            return None
        until = _next_day(now)
        return Verdict(WAIT, self.name, f"{started.unanswered} messages Hiro started today are unanswered, the most is "
                                        f"{limits.most_unanswered}; until {human_datetime(until, now)}", until)


@dataclass(frozen=True)
class MostSpent:
    name: str = "most_spent"
    label: str = "Most spent on them in a day"
    reads_counts: bool = True
    reads_limits: bool = True

    def judge(self, event: Event, limits: LimitsPreferences, now: datetime, started: StartedToday) -> Verdict | None:
        if limits.most_spent <= 0 or started.spent < limits.most_spent:
            return None
        until = _next_day(now)
        return Verdict(WAIT, self.name, f"${started.spent:.2f} spent today on messages Hiro started, the most is "
                                        f"${limits.most_spent:.2f}; until {human_datetime(until, now)}", until)


RULES: tuple[Rule, ...] = (StillWorthSending(), HouseNotice(), PersonChose(), StrongImportance(), StartsNothing(), QuietHours(),
                           Gap(), MostPerDay(), MostUnanswered(), MostSpent())
NO_RULE = Verdict(PASS, "no_rule", "no rule held it")
NO_RULE_LABEL = "No rule held it"
_NO_LIMITS = LimitsPreferences()  # handed to the rules that read no limit


class NeedsCounts(Exception):
    """A judgment on the loop reached a rule that reads what Hiro started: judge again off the loop."""


class PermissionGate:
    """The rules, in order, over the limits as they are now."""

    def __init__(self, workspace_path: Path, limits: Callable[[], LimitsPreferences],
                 rules: tuple[Rule, ...] = RULES) -> None:
        self._path = workspace_path
        self._limits = limits
        self._rules = rules

    def judge(self, event: Event, now: datetime, *, may_read: bool = True) -> Verdict:
        """The first rule's answer, or :data:`NO_RULE`, with every rule it read (``checks``). With ``may_read`` False
        (on the loop) it raises :class:`NeedsCounts` instead of reading what Hiro started."""
        limits: LimitsPreferences | None = None
        started = StartedToday(self._path, event.for_person, now)
        checks: list[RuleCheck] = []
        for rule in self._rules:
            if rule.reads_counts and not may_read:
                raise NeedsCounts(rule.name)
            if rule.reads_limits and limits is None:
                limits = self._limits()  # a person's message passes before any setting is read
            verdict = rule.judge(event, limits or _NO_LIMITS, now, started)
            if verdict is not None:
                checks.append(RuleCheck(rule.name, rule.label, verdict.answer, verdict.words))
                return replace(verdict, checks=tuple(checks))
            checks.append(RuleCheck(rule.name, rule.label, NEXT))
        checks.append(RuleCheck(NO_RULE.rule, NO_RULE_LABEL, PASS, NO_RULE.words))
        return replace(NO_RULE, checks=tuple(checks))


async def limits_changed(workspace_path: Path, _changes: dict[str, Any]) -> None:
    """The limits changed (the preference reactor): everything the gate holds is judged again now."""
    from ..domain import held_events

    await asyncio.to_thread(held_events.review_now, workspace_path)


def limits_of(workspace_path: Path) -> Callable[[], LimitsPreferences]:
    """The limits as the running core holds them (read at each judgment, so a change counts at once)."""
    from .preferences_runtime import preferences_runtime_for

    return lambda: preferences_runtime_for(workspace_path).current.limits
