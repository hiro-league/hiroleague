"""The Events page's reads (Hiro Row 1 - Mind A): one day, or a span of days, of what Hiro's parts did, from the records the parts keep
(``domain/mind_records.py``), the gate's waiting list (``domain/held_events.py``) and the scheduler's wake-up list
(``domain/wake_ups.py``). Each read answers plain values in the shape the admin route declares; the page draws them.

- **A day is the house's** (the server's own zone, as the reminders and the gate count days): from its midnight to the
  next. A span runs from its first day's midnight to the midnight after its last, at most :data:`MAX_SPAN_DAYS` days.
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
from .jobs_view import JobDetails
from .mind_records import repeats_words, stamp
from .wake_ups import Job

# A route's name, as the page's parts name it
_ROUTE_PART = {"conversation turn": "turn", "delivery": "delivery"}
# How a review's answer reads in what a wake-up set off
_REVIEWED = {"pass": "passed", "wait": "held again", "drop": "dropped"}


def house_today(now: datetime | None = None) -> date:
    """Today, in the house's zone."""
    return (now or datetime.now(UTC)).astimezone().date()


# The longest span the page may ask for: a month of records, read at once and sent whole
MAX_SPAN_DAYS = 31


def day_bounds(day: date, last: date | None = None) -> tuple[str, str]:
    """The house's day, or the days from it to ``last``, as stored moments: the first day's midnight, and the
    midnight after the last (a day of 23 or 25 hours included)."""
    start = datetime.combine(day, time()).astimezone()
    end = datetime.combine((last or day) + timedelta(days=1), time()).astimezone()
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


def events_of_day(workspace_path: Path, day: date, last: date | None = None) -> list[dict[str, Any]]:
    """The events the hub received on the house's ``day`` (or from it to ``last``), newest first."""
    start, end = day_bounds(day, last)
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


def job_words(workspace_path: Path) -> Callable[[str, str], str]:
    """How the Background work page names a job that holds no words of its own (a reminder's, the gate's review): by
    its part's words for its key. People's names are read once, when first needed."""
    names: list[Callable[[str], str]] = []

    def words(part: str, purpose: str) -> str:
        if part not in _PURPOSES:
            return purpose
        if not names:
            names.append(_namer(workspace_path))
        return _purpose_words(workspace_path, part, purpose, names[0])

    return words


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


def set_off_since(workspace_path: Path, since: datetime) -> Callable[[str], str]:
    """What a job's run set off, by the run's story, for the runs since ``since``: the events it sent, the held events
    it judged again, its look round (the Background work page's runs)."""
    start = stamp(since)
    with _connect(workspace_path) as conn:
        touched = conn.execute("SELECT story_id, kind_label, outcome, judgements FROM hub_events "
                               "WHERE updated_at >= ?", (start,)).fetchall()
        rounds = conn.execute("SELECT story_id, outcome FROM look_rounds WHERE at >= ?", (start,)).fetchall()
    return lambda story_id: _set_off(story_id, touched, rounds)


def reminder_job_details(workspace_path: Path) -> Callable[[Job], JobDetails]:
    """How the Background work page shows a reminder's job: what it is for, how it comes back, a link to Reminders."""

    def details(job: Job) -> JobDetails:
        title = _purpose_words(workspace_path, job.part, job.purpose, _namer(workspace_path))
        return JobDetails([("For", title), ("Comes back", _repeats(workspace_path, job.part, job.purpose,
                                                                    job.every_s))], "/reminders", title)

    return details


def gate_job_details(workspace_path: Path) -> Callable[[Job], JobDetails]:
    """How the Background work page shows the gate's review: what it is for, a link to the Events page."""

    def details(job: Job) -> JobDetails:
        title = _gate_words(workspace_path, job.purpose, lambda p: p)
        return JobDetails([("For", title)], "/events", title)

    return details


# -- look rounds --------------------------------------------------------------------------------------------------------


def looks_of_day(workspace_path: Path, day: date, last: date | None = None) -> list[dict[str, Any]]:
    """The reminder agent's look rounds on the house's ``day`` (or from it to ``last``), newest first, each with what
    came of each reminder."""
    start, end = day_bounds(day, last)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM look_rounds WHERE at >= ? AND at < ? ORDER BY at DESC, id DESC",
                            (start, end)).fetchall()
    return [{
        "id": f"look-{r['id']}", "at": _iso(r["at"]), "person": r["person"], "took_ms": int(r["took_ms"]),
        "ai": json.loads(r["ai"]) if r["ai"] else None, "outcome": r["outcome"], "story_id": r["story_id"],
        "items": json.loads(r["items"] or "[]"),
    } for r in rows]


# -- initiation: the wakes, and memory extraction's runs -------------------------------------------------------------------


def _loaded(text: str | None, empty: Any = None) -> Any:
    return json.loads(text) if text else empty


def _note(row: sqlite3.Row) -> dict[str, Any]:
    return {"verdict": row["note_verdict"] or "", "words": row["note_words"] or ""}


def _message_of(conn: sqlite3.Connection, wake: sqlite3.Row) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    """How a wake that wrote a message ended, the message as the page shows it, and the person's answer. Read from
    the event's own record (what the gate did with it) and from the chat (when it left, what was said back)."""
    event = conn.execute("SELECT verdict, rule, words, outcome, judgements FROM hub_events WHERE sending_id = ?",
                         (wake["sending_id"],)).fetchone()
    said = conn.execute("SELECT id, channel_id, created_at FROM messages WHERE external_id = ?",
                        (wake["sending_id"],)).fetchone()
    judgements = _loaded(event["judgements"], []) if event is not None else []
    waited = [j for j in judgements if j.get("verdict") == "wait"]
    message: dict[str, Any] = {"text": wake["message"], "at": _iso(wake["at"]), "held": None, "sent_at": "",
                               "event_id": wake["sending_id"] if event is not None else ""}
    if waited:
        held = waited[-1]
        rule = next((c for c in held.get("checks", []) if c.get("answer") == "wait"), {})
        message["held"] = {"rule": str(rule.get("label") or event["rule"] or ""),
                           "words": str(rule.get("words") or event["words"] or ""),
                           "until": _iso(str(held.get("until") or ""))}
    answer = None
    if said is not None:
        message["sent_at"] = _iso(said["created_at"])
        back = conn.execute("SELECT body, created_at FROM messages WHERE channel_id = ? AND id > ? AND "
                            "sender_type = 'user' ORDER BY id LIMIT 1", (said["channel_id"], said["id"])).fetchone()
        if back is not None:
            answer = {"text": back["body"], "at": _iso(back["created_at"])}
        return ("held_sent" if waited else "sent"), message, answer
    if event is not None and event["verdict"] == "dropped":
        return "dropped", message, None
    if event is not None and event["verdict"] == "held":
        return "message_held", message, None
    return "not_sent", message, None


def _wake(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    ended, message, answer = row["ended"], None, None
    if row["message"]:
        ended, message, answer = _message_of(conn, row)
    gate = _loaded(row["gate"])
    return {
        "id": f"wake-{row['id']}", "record_id": int(row["id"]), "at": _iso(row["at"]), "person": row["person"],
        "character": row["character"], "every": repeats_words(int(row["every_s"])), "ended": ended,
        "words": row["words"], "gate": _judgement(gate) if gate else None, "shown": _loaded(row["shown"]),
        "decision": _loaded(row["decision"]), "ai": _loaded(row["ai"]), "took_ms": int(row["took_ms"] or 0),
        "message": message, "answer": answer, "story_id": row["story_id"], "note": _note(row),
    }


def wakes_of_day(workspace_path: Path, day: date, last: date | None = None) -> list[dict[str, Any]]:
    """The time trigger's wakes on the house's ``day`` (or from it to ``last``), newest first, each with what the gate answered, what the turn
    was shown and decided, its message with what became of it, the person's answer and the owner's note. ``ended``:
    held (the gate refused the wake), not_run, quiet, failed, or for a wake that wrote a message: sent, message_held,
    held_sent, dropped, not_sent."""
    start, end = day_bounds(day, last)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM initiation_wakes WHERE at >= ? AND at < ? ORDER BY at DESC, id DESC",
                            (start, end)).fetchall()
        return [_wake(conn, r) for r in rows]


def extraction_runs_of_day(workspace_path: Path, day: date, last: date | None = None) -> list[dict[str, Any]]:
    """Memory extraction's runs on the house's ``day`` (or from it to ``last``), newest first: the exchanges each read, what it was given,
    what became of each edit, and the owner's note."""
    start, end = day_bounds(day, last)
    with _connect(workspace_path) as conn:
        rows = conn.execute("SELECT * FROM extraction_runs WHERE at >= ? AND at < ? ORDER BY at DESC, id DESC",
                            (start, end)).fetchall()
    return [{
        "id": f"run-{r['id']}", "record_id": int(r["id"]), "at": _iso(r["at"]), "person": r["person"],
        "took_ms": int(r["took_ms"] or 0), "ai": _loaded(r["ai"]), "outcome": r["outcome"],
        "story_id": r["story_id"], "exchanges": _loaded(r["exchanges"], []), "edits": _loaded(r["edits"], []),
        "given": _loaded(r["given"]), "note": _note(r),
    } for r in rows]


def parse_day(value: str | None, now: datetime | None = None) -> date:
    """A day the page asks for ("YYYY-MM-DD"), today when none; ValueError with words when it isn't one."""
    if not value:
        return house_today(now)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"\"{value}\" isn't a day: write it YYYY-MM-DD") from exc


def parse_span(first: str | None, last: str | None, now: datetime | None = None) -> tuple[date, date]:
    """The days the page asks for: ``first`` (today when none) to ``last`` (``first`` when none). ValueError with
    words when either isn't a day, the last comes before the first, or the span is longer than
    :data:`MAX_SPAN_DAYS`."""
    start = parse_day(first, now)
    end = parse_day(last, now) if last else start
    if end < start:
        raise ValueError(f"The last day, {end.isoformat()}, comes before the first, {start.isoformat()}")
    if (end - start).days + 1 > MAX_SPAN_DAYS:
        raise ValueError(f"Pick at most {MAX_SPAN_DAYS} days at once")
    return start, end
