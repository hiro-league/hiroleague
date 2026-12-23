"""What Hiro's parts did, kept for the Events page (Hiro Row 1 - Mind A): written by the parts as they work, read by
``domain/mind_events.py``. Five tables of data.db:

- ``hub_events``: one row per event the event hub received (a person's message, a due reminder, a reminder check-in,
  any kind it routes): its facts, what the gate did each time it judged it (every rule in order and its answer), where
  it went, how it ended, and each part's work on it (what it took in, what it gave out, how long, its AI call). Keyed
  by its sending id: a retry, a review and the parts after the gate add to the same row.
- ``wake_up_runs``: one row per wake-up the scheduler ran (the wake-up list keeps only what still waits).
- ``look_rounds``: one row per round of next looks, with what came of each reminder the reminder agent read.
- ``extraction_runs``: one row per run of memory extraction (Hiro Row 1 - Mind B), with the exchanges it read and
  each edit it made to what Hiro knows about a person.
- ``initiation_wakes``: one row per wake of the time trigger for a person (Hiro Row 1 - Mind B): the gate's answer,
  what the initiation turn was shown, its decision, the message. A wake and a run each keep the owner's note.

**Kept 30 days** (:data:`KEEP_DAYS`): each write removes that table's rows older than that.

**Recording never breaks what it records:** a part calls a write through :func:`safely`, which logs one WARNING with
the reason when the write fails and carries on. Writes are synchronous over short connections: call them off the loop.

Moments are stored UTC, at a fixed width (:func:`stamp`), so they compare as text.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_now

from .data_store import data_db_path, ensure_data_db

log = Logger.get("MIND.RECORDS")

KEEP_DAYS = 30
T = TypeVar("T")

# The parts a step names, as the Events page draws them
SCHEDULER, REMINDERS, HUB, GATE, TURN, DELIVERY = "scheduler", "reminders", "hub", "gate", "turn", "delivery"
# Mind B's parts: the time trigger that wakes Hiro for a person, and the initiation turn
TRIGGER, INITIATION = "trigger", "initiation"

# What the gate did with an event, as the page shows it: passed (at once, or at a review), held now, dropped
PASSED, HELD, DROPPED = "passed", "held", "dropped"

# Each part that sets wake-ups, as a person names it (the scheduler's "Set by")
WAKE_UP_PARTS = {"reminders": "Reminder keeper", "gate": "Permission gate", "initiation": "Time trigger"}


def stamp(moment: datetime) -> str:
    """A moment as these tables store it: UTC, to the microsecond, always the same width (compares as text)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def first_words(text: str, most: int = 60) -> str:
    """The first words of a text, on one line, at most ``most`` characters ("…" when cut)."""
    line = " ".join((text or "").split())
    if len(line) <= most:
        return line
    cut = line[:most].rsplit(" ", 1)[0] or line[:most]
    return cut + "…"


def repeats_words(every_s: int) -> str:
    """How often a wake-up comes back: "Once", "Every day", "Every 2 weeks", "Every 30 min"."""
    if every_s <= 0:
        return "Once"
    for unit, size in (("week", 604800), ("day", 86400), ("hour", 3600)):
        if every_s % size == 0:
            n = every_s // size
            return f"Every {unit}" if n == 1 else f"Every {n} {unit}s"
    return f"Every {max(1, round(every_s / 60))} min"


# -- the steps and judgements kept on an event ------------------------------------------------------------------------


def step(part: str, at: datetime, ms: int | None, took_in: Sequence[tuple[str, str]],
         gave_out: Sequence[tuple[str, str]], ai: dict[str, Any] | None = None) -> dict[str, Any]:
    """One part's work on an event, as its row keeps it (``ms`` None: the part takes no time of its own)."""
    return {"part": part, "at": stamp(at), "ms": ms,
            "took_in": [{"label": k, "value": v} for k, v in took_in if v != ""],
            "gave_out": [{"label": k, "value": v} for k, v in gave_out if v != ""], "ai": ai}


def ai_of(calls: Sequence[Any]) -> dict[str, Any] | None:
    """The AI calls a part made (the gate's ``NotedCall``s), summed: the model, the tokens and the cost; None for none."""
    if not calls:
        return None
    return {"model": calls[0].model_id, "calls": len(calls),
            "tokens_in": sum(c.tokens_in for c in calls), "tokens_out": sum(c.tokens_out for c in calls),
            "cost": round(sum(c.cost for c in calls), 6)}


def with_tuning(ai: dict[str, Any] | None, tuning: dict[str, Any] | None) -> dict[str, Any] | None:
    """A part's AI calls (:func:`ai_of`) with the model and tuning it ran with (``tuning``: the profile, the model,
    the temperature, the token limit, the thinking); None when it made no call."""
    if ai is None:
        return None
    return {**ai, "tuning": dict(tuning)} if tuning else ai


def judgement(at: datetime, verdict: Any, story_id: str = "") -> dict[str, Any]:
    """One time the gate judged an event: every rule it read, in order, with its answer (the gate's ``Verdict``)."""
    return {"at": stamp(at), "verdict": verdict.answer, "until": stamp(verdict.until) if verdict.until else "",
            "story_id": story_id,
            "checks": [{"rule": c.rule, "label": c.label, "answer": c.answer, "words": c.words}
                       for c in verdict.checks]}


# -- the wake-up running now --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Woken:
    """The job the runner is running: an event sent while it runs starts with the runner's step."""

    part: str
    purpose: str
    due_at: datetime
    ran_at: datetime
    every_s: int = 0
    what: str = ""
    added_at: datetime | None = None


_WOKEN: ContextVar[Woken | None] = ContextVar("mind_woken", default=None)


@contextmanager
def woken(wake: Woken) -> Iterator[None]:
    """Inside, :func:`current_wake` is this wake-up (the scheduler runs each part's handler inside one)."""
    token = _WOKEN.set(wake)
    try:
        yield
    finally:
        _WOKEN.reset(token)


def current_wake() -> Woken | None:
    return _WOKEN.get()


def scheduler_step(wake: Woken) -> dict[str, Any]:
    """The scheduler's step, for an event sent while a wake-up runs."""
    by = WAKE_UP_PARTS.get(wake.part, wake.part)
    return step(SCHEDULER, wake.due_at, None, [("Set by", by), ("Repeats", repeats_words(wake.every_s))],
                [("Woke", by)])


# -- writing safely -------------------------------------------------------------------------------------------------------


def safely(what: str, write: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
    """Run one write of these records; when it fails, one WARNING with the reason, and None: the part that records goes
    on as if nothing happened (the Events page misses this one)."""
    try:
        return write(*args, **kwargs)
    except Exception as exc:  # a record never breaks what it records: said once, here
        log.warning(f"⚠️ Events page: {what} wasn't recorded — {type(exc).__name__}", error=str(exc),
                    error_type=type(exc).__name__)
        return None


@contextmanager
def _connect(workspace_path: Path) -> Iterator[sqlite3.Connection]:
    ensure_data_db(workspace_path)
    with opened(data_db_path(workspace_path)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


_PRUNED = {"hub_events": "at", "wake_up_runs": "ran_at", "look_rounds": "at", "extraction_runs": "at",
           "initiation_wakes": "at"}


def _prune(conn: sqlite3.Connection, table: str, now: datetime, days: int = KEEP_DAYS) -> None:
    """The table's rows older than ``days`` (:data:`KEEP_DAYS` unless a setting says otherwise) go."""
    conn.execute(f"DELETE FROM {table} WHERE {_PRUNED[table]} < ?",  # noqa: S608 (fixed names)
                 (stamp(now - timedelta(days=days)),))


# -- hub_events -----------------------------------------------------------------------------------------------------------


@dataclass
class EventRecord:
    """What one event's row says, as the hub writes it. A second write for the same sending id (a retry, a review)
    adds its judgements and steps and takes its verdict; its moment and story stay the first's, and a field left None
    keeps what the row says (a string, "" included, replaces it)."""

    at: datetime
    sending_id: str
    kind: str
    kind_label: str = ""
    for_person: str = ""
    chosen_by: str = ""
    about: str = ""
    pressing: str = ""
    explicit: bool = True
    wants_wording: bool = False
    verdict: str = ""
    rule: str | None = None
    words: str | None = None
    route: str | None = None
    outcome: str | None = None
    story_id: str = ""
    judgements: list[dict[str, Any]] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)


def record_event(workspace_path: Path, rec: EventRecord) -> None:
    """Keep what the hub did with an event: a new row, or what a retry or a review adds to its row."""
    now = utc_now()
    with _connect(workspace_path) as conn:
        # One write at a time from the read (Ground B, phase 6): two writers each read the row, and the second's
        # judgements and steps replaced the first's
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM hub_events WHERE sending_id = ?", (rec.sending_id,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO hub_events (at, sending_id, kind, kind_label, for_person, chosen_by, about, pressing, "
                "explicit, wants_wording, verdict, rule, words, route, outcome, story_id, judgements, steps, "
                "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (stamp(rec.at), rec.sending_id, rec.kind, rec.kind_label, rec.for_person, rec.chosen_by, rec.about,
                 rec.pressing, int(rec.explicit), int(rec.wants_wording), rec.verdict, rec.rule or "", rec.words or "",
                 rec.route or "", rec.outcome or "", rec.story_id, json.dumps(rec.judgements), json.dumps(rec.steps),
                 stamp(now)),
            )
            _prune(conn, "hub_events", now)
        else:
            conn.execute(
                "UPDATE hub_events SET verdict = ?, rule = ?, words = ?, route = ?, outcome = ?, story_id = ?, "
                "judgements = ?, steps = ?, updated_at = ? WHERE sending_id = ?",
                (rec.verdict, _or(rec.rule, row["rule"]), _or(rec.words, row["words"]), _or(rec.route, row["route"]),
                 _or(rec.outcome, row["outcome"]), row["story_id"] or rec.story_id,
                 json.dumps(json.loads(row["judgements"]) + rec.judgements),
                 json.dumps(json.loads(row["steps"]) + rec.steps), stamp(now), rec.sending_id),
            )
        conn.commit()


def _or(value: str | None, kept: str) -> str:
    return kept if value is None else value


def add_step(workspace_path: Path, sending_id: str, part_step: dict[str, Any], *, outcome: str = "") -> None:
    """A part after the gate adds its step to the event's row, and how the event ended when it knows (delivery, the
    conversation turn). Nothing when the hub kept no row for it."""
    with _connect(workspace_path) as conn:
        # Added in the one statement that writes it (Ground B, phase 6): read and written back, a step another part
        # added meanwhile was lost
        sets, values = "steps = json_insert(steps, '$[#]', json(?)), updated_at = ?", [json.dumps(part_step),
                                                                                      stamp(utc_now())]
        if outcome:
            sets += ", outcome = ?"
            values.append(outcome)
        conn.execute(f"UPDATE hub_events SET {sets} WHERE sending_id = ?", (*values, sending_id))  # noqa: S608
        conn.commit()


def set_step_ai(workspace_path: Path, sending_id: str, part: str, ai: dict[str, Any] | None) -> None:
    """The AI calls of the event's last step of ``part``, written again: a part whose work runs on after its step was
    kept (the turn's memory step, after the reply). Nothing when the row or the step isn't there."""
    with _connect(workspace_path) as conn:
        conn.execute("BEGIN IMMEDIATE")  # the step is found and written in one write (Ground B, phase 6)
        row = conn.execute("SELECT steps FROM hub_events WHERE sending_id = ?", (sending_id,)).fetchone()
        if row is None:
            return
        steps = json.loads(row["steps"])
        mine = [s for s in steps if s.get("part") == part]
        if not mine:
            return
        mine[-1]["ai"] = ai
        conn.execute("UPDATE hub_events SET steps = ?, updated_at = ? WHERE sending_id = ?",
                     (json.dumps(steps), stamp(utc_now()), sending_id))
        conn.commit()


def set_outcome(workspace_path: Path, sending_id: str, outcome: str) -> None:
    """How an event ended, when no part after the gate said it already (a route that answers only "sent")."""
    with _connect(workspace_path) as conn:
        conn.execute("UPDATE hub_events SET outcome = ?, updated_at = ? WHERE sending_id = ? AND outcome = ''",
                     (outcome, stamp(utc_now()), sending_id))
        conn.commit()


# -- wake_up_runs ---------------------------------------------------------------------------------------------------------

# How a run of a job ends: its work done; a failure, tried again later; put off by its part with no failure counted;
# cut off by a stop; and the three endings when no tries are left (kept as failed, skipped, or never given up)
RUN_OUTCOMES = ("done", "failed", "later", "cut off", "gave up", "skipped", "keeps trying")


def wake_up_ran(workspace_path: Path, wake: Woken, *, took_ms: int, outcome: str, words: str = "",
                story_id: str = "", step: str = "", error: str = "") -> None:
    """Keep one run of a job: ``outcome`` is one of :data:`RUN_OUTCOMES`, ``words`` say more (a failure's wait),
    ``step`` is the last step the run finished and ``error`` its error's words."""
    now = utc_now()
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO wake_up_runs (part, purpose, every_s, due_at, ran_at, took_ms, outcome, words, story_id, "
            "what, added_at, step, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (wake.part, wake.purpose, wake.every_s, stamp(wake.due_at), stamp(wake.ran_at), took_ms, outcome, words,
             story_id, wake.what, stamp(wake.added_at) if wake.added_at else "", step, error),
        )
        _prune(conn, "wake_up_runs", now)
        conn.commit()


# -- look_rounds ----------------------------------------------------------------------------------------------------------


def look_round(workspace_path: Path, *, at: datetime, person: str, took_ms: int, ai: dict[str, Any] | None,
               outcome: str, story_id: str, items: list[dict[str, Any]]) -> None:
    """Keep one round of next looks: ``items`` hold, per reminder, its id and title, what the agent read, the
    outcome and what it did."""
    now = utc_now()
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO look_rounds (at, person, took_ms, ai, outcome, story_id, items) VALUES (?,?,?,?,?,?,?)",
            (stamp(at), person, took_ms, json.dumps(ai) if ai else "", outcome, story_id, json.dumps(items)),
        )
        _prune(conn, "look_rounds", now)
        conn.commit()


# -- extraction_runs ------------------------------------------------------------------------------------------------------


def extraction_run(workspace_path: Path, *, at: datetime, user_id: int, character_id: str, person: str,
                   channel_id: int, took_ms: int, ai: dict[str, Any] | None, outcome: str, story_id: str,
                   exchanges: list[dict[str, Any]], edits: list[dict[str, Any]],
                   given: dict[str, Any] | None = None) -> None:
    """Keep one run of memory extraction: ``exchanges`` are the turns it read (who, when, the words), ``edits`` what
    became of each edit it returned (``domain/person_memory.py``: its kind, where, what it says now, what it said
    before, and why when it wasn't applied), ``given`` what it was given beside the exchanges (the facts,
    each under its skill and group, and short-term memory as they stood)."""
    now = utc_now()
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO extraction_runs (at, user_id, character_id, person, channel_id, took_ms, ai, outcome, "
            "story_id, exchanges, edits, given) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (stamp(at), int(user_id), character_id, person, int(channel_id), took_ms, json.dumps(ai) if ai else "",
             outcome, story_id, json.dumps(exchanges, ensure_ascii=False), json.dumps(edits, ensure_ascii=False),
             json.dumps(given, ensure_ascii=False) if given else ""),
        )
        _prune(conn, "extraction_runs", now)
        conn.commit()


# -- initiation_wakes -----------------------------------------------------------------------------------------------------

# How a wake itself ended: the gate refused it before any AI call; the turn couldn't run (no model now, an AI limit
# used, another character's conversation); the turn stayed quiet; it wrote a message, which went to the hub as the
# event "Hiro wants to talk" (what the gate and delivery then did is that event's own record); its AI call failed
WAKE_HELD, WAKE_NOT_RUN, WAKE_QUIET, WAKE_SPOKE, WAKE_FAILED = "held", "not_run", "quiet", "spoke", "failed"
WAKE_ENDINGS = (WAKE_HELD, WAKE_NOT_RUN, WAKE_QUIET, WAKE_SPOKE, WAKE_FAILED)


@dataclass
class WakeRecord:
    """One wake of the time trigger for one person, as the part that ran it keeps it (``services/initiation``).
    ``gate`` is the gate's answer to "may Hiro start anything now" (a :func:`judgement`); ``shown`` what the turn was
    shown and ``decision`` what it answered (None when the wake never reached the turn); ``sending_id`` the event its
    message became ("" for none)."""

    at: datetime
    user_id: int
    character_id: str
    person: str
    character: str
    every_s: int
    ended: str
    words: str = ""
    gate: dict[str, Any] | None = None
    shown: dict[str, Any] | None = None
    decision: dict[str, Any] | None = None
    message: str = ""
    sending_id: str = ""
    took_ms: int = 0
    ai: dict[str, Any] | None = None
    story_id: str = ""


def _json(value: dict[str, Any] | None) -> str:
    return json.dumps(value, ensure_ascii=False) if value else ""


def wake_ended(workspace_path: Path, rec: WakeRecord, *, kept_days: int = KEEP_DAYS) -> None:
    """Keep one wake, with how it ended. The wakes older than ``kept_days`` (``initiation.wakes_kept_days``) go."""
    if rec.ended not in WAKE_ENDINGS:
        raise ValueError(f"A wake ends as one of {WAKE_ENDINGS}, not {rec.ended!r}")
    now = utc_now()
    with _connect(workspace_path) as conn:
        conn.execute(
            "INSERT INTO initiation_wakes (at, user_id, character_id, person, character, every_s, ended, words, gate, "
            "shown, decision, message, sending_id, took_ms, ai, story_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (stamp(rec.at), int(rec.user_id), rec.character_id, rec.person, rec.character, int(rec.every_s),
             rec.ended, rec.words, _json(rec.gate), _json(rec.shown), _json(rec.decision), rec.message,
             rec.sending_id, rec.took_ms, _json(rec.ai), rec.story_id),
        )
        _prune(conn, "initiation_wakes", now, max(1, int(kept_days)))
        conn.commit()


# -- the owner's note on a wake or a run ------------------------------------------------------------------------------------

# The records the owner leaves a note on, each by the table that keeps it
NOTED = {"wake": "initiation_wakes", "run": "extraction_runs"}
NOTE_VERDICTS = ("right", "wrong")


class NoteError(ValueError):
    """A note that can't be kept as asked, in words for the owner."""


def set_note(workspace_path: Path, kind: str, record_id: int, verdict: str, words: str) -> None:
    """Keep the owner's note on a wake or a run of memory extraction: right or wrong, and a few words. Kept with its
    record, and read by nothing but the Events page. NoteError when the record isn't there (it is kept 30 days)."""
    table = NOTED.get(kind)
    if table is None:
        raise NoteError(f"A note is left on one of: {', '.join(NOTED)}.")
    if verdict not in NOTE_VERDICTS:
        raise NoteError("A note says right or wrong.")
    with _connect(workspace_path) as conn:
        done = conn.execute(f"UPDATE {table} SET note_verdict = ?, note_words = ?, noted_at = ? WHERE id = ?",  # noqa: S608 (fixed names)
                            (verdict, " ".join(str(words or "").split()), stamp(utc_now()), int(record_id))).rowcount
        conn.commit()
    if not done:
        raise NoteError("This record is no longer kept, so the note wasn't saved.")
