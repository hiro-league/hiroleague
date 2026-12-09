"""The Events page's reads (Hiro Row 1 - Mind A): one day of what Hiro's parts did, from the records the parts keep
(``domain/mind_records.py``), the gate's waiting list (``domain/held_events.py``) and the scheduler's wake-up list
(``domain/wake_ups.py``). Each read answers plain values in the shape the admin route declares; the page draws them.

- **A day is the house's** (the server's own zone, as the reminders and the gate count days): from its midnight to the
  next.
- **People are named:** an event's person id becomes their name ("" is the owner, as delivery reads it).
- **What a wake-up is for** is said by its part (:data:`_PURPOSES`, one entry per part that sets wake-ups); what one
  that ran set off is read from the records kept in its story.

Synchronous over short connections: call them off the loop.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc

from . import held_events
from . import reminders as reminder_store
from .data_store import data_db_path, ensure_data_db, person_of_chat_user
from .mind_records import WAKE_UP_PARTS, repeats_words, stamp

# A route's name, as the page's parts name it
_ROUTE_PART = {"conversation turn": "turn", "delivery": "delivery"}
# How a review's answer reads in what a wake-up set off
_REVIEWED = {"pass": "passed", "wait": "held again", "drop": "dropped"}


def house_today(now: datetime | None = None) -> date:
    """Today, in the house's zone."""
    return (now or datetime.now(UTC)).astimezone().date()


def day_bounds(day: date) -> tuple[str, str]:
    """The house's day as stored moments: its midnight, and the next day's (a day of 23 or 25 hours included)."""
    start = datetime.combine(day, time()).astimezone()
    end = datetime.combine(day + timedelta(days=1), time()).astimezone()
    return stamp(start), stamp(end)


def _iso(value: str) -> str:
    """A stored moment as the page reads it: ISO, UTC, to the millisecond ("" stays "")."""
    if not value:
        return ""
    moment = parse_iso8601_utc(value)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _namer(workspace_path: Path) -> Callable[[str], str]:
    """A person's name from their id; "" (the seeded chat user before its owner talks) is the owner."""
    from .people import list_people
    from .talkers import owner_person

    people = list_people(workspace_path)
    names = {p.person_id: p.name for p in people}
    owner = owner_person(people)
    fallback = owner.name if owner is not None else "The owner"
    return lambda person_id: names.get(person_id, person_id) if person_id else fallback


# -- events -----------------------------------------------------------------------------------------------------------


def _step(raw: dict[str, Any]) -> dict[str, Any]:
    return {**raw, "at": _iso(str(raw.get("at") or ""))}


def _judgement(raw: dict[str, Any]) -> dict[str, Any]:
    return {**raw, "at": _iso(str(raw.get("at") or "")), "until": _iso(str(raw.get("until") or ""))}


def _event(row: sqlite3.Row, name_of: Callable[[str], str]) -> dict[str, Any]:
    return {
        "id": row["sending_id"], "at": _iso(row["at"]), "kind": row["kind"], "kind_label": row["kind_label"],
        "about": row["about"], "for_whom": name_of(row["for_person"]), "chosen_by": row["chosen_by"],
        "pressing": row["pressing"], "explicit": bool(row["explicit"]), "wants_wording": bool(row["wants_wording"]),
        "verdict": row["verdict"], "rule": row["rule"], "words": row["words"],
        "route": _ROUTE_PART.get(row["route"], row["route"]), "outcome": row["outcome"], "story_id": row["story_id"],
        "judgements": [_judgement(j) for j in json.loads(row["judgements"] or "[]")],
        "steps": [_step(s) for s in json.loads(row["steps"] or "[]")],
    }


def events_of_day(workspace_path: Path, day: date) -> list[dict[str, Any]]:
    """The events the hub received on the house's ``day``, newest first."""
    start, end = day_bounds(day)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM hub_events WHERE at >= ? AND at < ? ORDER BY at DESC, id DESC",
                            (start, end)).fetchall()
    name_of = _namer(workspace_path) if rows else (lambda p: p)
    return [_event(r, name_of) for r in rows]


def held_now(workspace_path: Path) -> list[dict[str, Any]]:
    """What the gate holds now, the first held first: each as its event (as the hub kept it, or as the waiting list
    has it when the hub kept none), with the rule that holds it and when it is judged again."""
    held = held_events.held(workspace_path)
    if not held:
        return []
    with _connect(workspace_path) as conn:
        marks = ", ".join("?" for _ in held)
        rows = {r["sending_id"]: r for r in conn.execute(
            f"SELECT * FROM hub_events WHERE sending_id IN ({marks})",  # noqa: S608 (marks only)
            [h.sending_id for h in held]).fetchall()}
    name_of = _namer(workspace_path)
    out: list[dict[str, Any]] = []
    for h in held:
        row = rows.get(h.sending_id)
        event = _event(row, name_of) if row is not None else _from_waiting_list(h, name_of)
        event.update(held_by=(row["rule"] if row is not None and row["rule"] else h.rule), held_words=h.rule,
                     review_at=_iso(stamp(h.review_at)))
        out.append(event)
    return out


def _from_waiting_list(h: held_events.HeldEvent, name_of: Callable[[str], str]) -> dict[str, Any]:
    """An event held before the hub kept records: what the waiting list knows of it."""
    facts = json.loads(h.event or "{}")
    carries = facts.get("carries") or {}
    return {
        "id": h.sending_id, "at": _iso(h.held_at) if h.held_at else "", "kind": h.kind,
        "kind_label": h.kind.replace("_", " ").capitalize(), "about": str(carries.get("about") or ""),
        "for_whom": name_of(h.for_person), "chosen_by": str(facts.get("chosen_by") or ""),
        "pressing": str(facts.get("pressing") or ""), "explicit": bool(facts.get("explicit", True)),
        "wants_wording": bool(facts.get("wants_wording")), "verdict": "held", "rule": h.rule, "words": h.rule,
        "route": "", "outcome": f"Held: {h.rule}", "story_id": "", "judgements": [], "steps": [],
    }


# -- wake-ups -----------------------------------------------------------------------------------------------------------


def _chat_user_name(workspace_path: Path, user_id: int, name_of: Callable[[str], str]) -> str:
    return name_of(person_of_chat_user(workspace_path, user_id))


def _keeper_words(workspace_path: Path, purpose: str, name_of: Callable[[str], str]) -> str:
    """What one of the reminder keeper's wake-ups is for."""
    user = reminder_store.user_of_look(purpose)
    if user is not None:
        return f"Next looks for {_chat_user_name(workspace_path, user, name_of)}"
    sending = reminder_store.sending_of(purpose)
    if sending is None:
        return purpose
    what, reminder_id = sending
    reminder = reminder_store.get(workspace_path, reminder_id)
    title = f"\"{reminder.title}\"" if reminder is not None else "a reminder since deleted"
    return f"{'Due' if what == 'due' else 'Check-in'}: {title}"


def _repeats(workspace_path: Path, part: str, purpose: str, every_s: int) -> str:
    """How often a wake-up comes back. A reminder's due wake-up is set again for each of its times, so for one that
    repeats it comes back as its reminder does."""
    sending = reminder_store.sending_of(purpose) if part == reminder_store.KEEPER else None
    if sending is not None and sending[0] == "due":
        reminder = reminder_store.get(workspace_path, sending[1])
        if reminder is not None and reminder.repeat is not None:
            return reminder_store.repeat_words(reminder.repeat)
    return repeats_words(every_s)


def _gate_words(workspace_path: Path, purpose: str, name_of: Callable[[str], str]) -> str:
    return "Review what the gate holds" if purpose == held_events.REVIEW else purpose


# What each part's wake-ups are for, in words: one entry per part that sets wake-ups
_PURPOSES: dict[str, Callable[[Path, str, Callable[[str], str]], str]] = {
    reminder_store.KEEPER: _keeper_words,
    held_events.GATE: _gate_words,
}


def _purpose_words(workspace_path: Path, part: str, purpose: str, name_of: Callable[[str], str]) -> str:
    words = _PURPOSES.get(part)
    return words(workspace_path, purpose, name_of) if words is not None else purpose


def _set_off(story_id: str, events: list[sqlite3.Row], rounds: list[sqlite3.Row]) -> str:
    """What a wake-up that ran set off, from the records kept in its story: the events it sent, the held events it
    judged again, its look round."""
    if not story_id:
        return ""
    said: list[str] = []
    for r in rounds:
        if r["story_id"] == story_id:
            said.append(f"A look round: {r['outcome']}")
    reviewed: Counter[str] = Counter()
    for e in events:
        if e["story_id"] == story_id:
            said.append(f"{e['kind_label']}: {e['outcome'] or 'on its way'}")
        for j in json.loads(e["judgements"] or "[]"):
            if j.get("story_id") == story_id and e["story_id"] != story_id:
                reviewed[_REVIEWED.get(str(j.get("verdict")), str(j.get("verdict")))] += 1
    if reviewed:
        said.append("A gate review: " + ", ".join(f"{n} {what}" for what, n in reviewed.items()))
    return "; ".join(said)


def wake_ups_of_day(workspace_path: Path, day: date, now: datetime | None = None) -> list[dict[str, Any]]:
    """The wake-ups the scheduler ran on the house's ``day``, the earliest first; on today, also every wake-up still
    waiting (the list as it is now), after them."""
    start, end = day_bounds(day)
    with _connect(workspace_path) as conn:
        runs = conn.execute("SELECT * FROM wake_up_runs WHERE ran_at >= ? AND ran_at < ? ORDER BY ran_at, id",
                            (start, end)).fetchall()
        touched = conn.execute("SELECT story_id, kind_label, outcome, judgements FROM hub_events "
                               "WHERE updated_at >= ?", (start,)).fetchall() if runs else []
        rounds = conn.execute("SELECT story_id, outcome FROM look_rounds WHERE at >= ? AND at < ?",
                              (start, end)).fetchall() if runs else []
        waiting = conn.execute("SELECT * FROM wake_ups ORDER BY at, id").fetchall() \
            if day == house_today(now) else []
    name_of = _namer(workspace_path) if runs or waiting else (lambda p: p)
    out = [{
        "id": f"ran-{r['id']}", "at": _iso(r["ran_at"]), "due_at": _iso(r["due_at"]),
        "what": _purpose_words(workspace_path, r["part"], r["purpose"], name_of), "part": r["part"],
        "set_by": WAKE_UP_PARTS.get(r["part"], r["part"]),
        "repeats": _repeats(workspace_path, r["part"], r["purpose"], int(r["every_s"])),
        "state": "ran", "outcome": r["outcome"], "took_ms": int(r["took_ms"]),
        "set_off": r["words"] if r["outcome"] == "failed" else _set_off(r["story_id"], touched, rounds),
        "story_id": r["story_id"],
    } for r in runs]
    out += [{
        "id": f"waiting-{w['part']}-{w['purpose']}", "at": _iso(stamp(parse_iso8601_utc(w["at"]))),
        "due_at": _iso(stamp(parse_iso8601_utc(w["at"]))),
        "what": _purpose_words(workspace_path, w["part"], w["purpose"], name_of), "part": w["part"],
        "set_by": WAKE_UP_PARTS.get(w["part"], w["part"]),
        "repeats": _repeats(workspace_path, w["part"], w["purpose"], int(w["every_s"])),
        "state": "waiting", "outcome": "", "took_ms": 0, "set_off": "", "story_id": "",
    } for w in waiting]
    return out


# -- look rounds --------------------------------------------------------------------------------------------------------


def looks_of_day(workspace_path: Path, day: date) -> list[dict[str, Any]]:
    """The reminder agent's look rounds on the house's ``day``, newest first, each with what came of each reminder."""
    start, end = day_bounds(day)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM look_rounds WHERE at >= ? AND at < ? ORDER BY at DESC, id DESC",
                            (start, end)).fetchall()
    return [{
        "id": f"look-{r['id']}", "at": _iso(r["at"]), "person": r["person"], "took_ms": int(r["took_ms"]),
        "ai": json.loads(r["ai"]) if r["ai"] else None, "outcome": r["outcome"], "story_id": r["story_id"],
        "items": json.loads(r["items"] or "[]"),
    } for r in rows]


def parse_day(value: str | None, now: datetime | None = None) -> date:
    """A day the page asks for ("YYYY-MM-DD"), today when none; ValueError with words when it isn't one."""
    if not value:
        return house_today(now)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"\"{value}\" isn't a day: write it YYYY-MM-DD") from exc

