"""Every paid AI call the core makes, per clock hour — workspace.db ``ai_calls`` (Phase 7b).

One row is one UTC hour × one combination of: kind (a question, speech, transcription, an image,
embeddings), source (``hiro`` for the core's own jobs, else the extension's name), use (the job or
the extension's use id), AI profile, provider, model, who pays (``api`` key, ``plan``, ``local``
server), the person it was for (a person id, Phase 6), a free label the asker sent, and the result
(``ok``, ``fell back`` to another profile, ``failed``). Each row sums requests, tokens, time, the
billed cost (API keys), the estimate (what a plan's calls would cost on an API key) and how many
answered calls went without a price (``unpriced``: counted at $0), as HomeHiro's usage page showed.

Rows are kept for good (the AI usage page reads any range); a profile's limits read today's and
this hour's rows (``profile_usage``). Synchronous sqlite3: async callers use ``record_async``.
Counting must never break the call it counts, so ``record`` / ``record_async`` log and swallow errors.

**A count is never lost.** A save that fails (the database busy past its wait, the disk full) is
tried again a few times; still failing, the call is kept aside in ``db/ai_calls_kept_aside.jsonl``
(one line per call, with its hour), and the next count that saves adds them to ``ai_calls``. A
profile's limits read the calls kept aside meanwhile, so a failed save never frees a limit. The
file is gone once its calls are added.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.sqlite import opened

from ...domain.db import db_path, ensure_db

log = Logger.get("AI.USAGE")

HIRO_SOURCE = "hiro"
KINDS = ("question", "speech", "transcription", "image", "embedding", "rerank", "decision")
BILLINGS = ("api", "plan", "local")
RESULTS = ("ok", "fell back", "failed")

# A save that fails is tried again after each of these waits (s), then kept aside (module notes).
SAVE_WAITS = (0.2, 1.0)
KEPT_ASIDE_FILENAME = "ai_calls_kept_aside.jsonl"
_ASIDE_LOCK = threading.Lock()

# The columns that make a row (its key) and the ones it sums.
_KEY = ("hour", "kind", "source", "use_id", "profile_id", "provider", "model", "billing", "person_id", "label", "result")
_SUMS = ("requests", "tokens_in", "tokens_out", "ms", "cost", "estimate", "unpriced")


@dataclass(frozen=True)
class UsageCall:
    """One call (or ``requests`` alike calls) to count."""

    kind: str
    source: str
    use: str = ""
    profile_id: str = ""
    profile_name: str = ""  # kept so a deleted profile still reads by its name
    provider: str = ""
    model: str = ""
    billing: str = "api"
    person_id: str = ""
    label: str = ""
    result: str = "ok"
    requests: int = 1
    tokens_in: int = 0
    tokens_out: int = 0
    ms: int = 0
    cost: float = 0.0
    estimate: float = 0.0
    unpriced: int = 0  # answered calls counted at $0 for want of a price (or of token counts)


@dataclass(frozen=True)
class ProfileUsage:
    asks_today: int
    cost_today: float  # billed: API keys
    asks_this_hour: int
    estimate_today: float = 0.0  # a plan's calls at API prices

    def spent_today(self, plan_ratio: float = 1.0) -> float:
        """Today's real dollars: the billed cost, plus a plan's calls at its plan's price (``PlanPrice.ratio``)."""
        return self.cost_today + self.estimate_today * plan_ratio


def hour_start(at: datetime) -> datetime:
    return at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def local_day_start(now: datetime) -> datetime:
    """Midnight of the server's local day containing ``now``, as a UTC moment."""
    return now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def hour_key(at: datetime) -> str:
    return hour_start(at).strftime("%Y-%m-%dT%H:00:00Z")


def _check(call: UsageCall) -> None:
    if call.kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if call.billing not in BILLINGS:
        raise ValueError(f"billing must be one of {', '.join(BILLINGS)}")
    if call.result not in RESULTS:
        raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    if not call.source:
        raise ValueError("source is required")


def _upsert(conn: sqlite3.Connection, hour: str, call: UsageCall) -> None:
    conn.execute(
        f"INSERT INTO ai_calls ({', '.join(_KEY)}, profile_name, {', '.join(_SUMS)}) "
        f"VALUES ({', '.join('?' * (len(_KEY) + 1 + len(_SUMS)))}) "
        f"ON CONFLICT({', '.join(_KEY)}) DO UPDATE SET "
        "profile_name = CASE WHEN excluded.profile_name != '' THEN excluded.profile_name ELSE profile_name END, "
        + ", ".join(f"{c} = {c} + excluded.{c}" for c in _SUMS),
        (
            hour,
            call.kind,
            call.source,
            call.use,
            call.profile_id,
            call.provider,
            call.model,
            call.billing,
            call.person_id,
            call.label.strip()[:80],
            call.result,
            call.profile_name,
            int(call.requests),
            int(call.tokens_in or 0),
            int(call.tokens_out or 0),
            int(call.ms or 0),
            float(call.cost or 0.0),
            float(call.estimate or 0.0),
            int(call.unpriced or 0),
        ),
    )


def record_strict(workspace_path: Path, call: UsageCall, now: datetime | None = None) -> None:
    """Count ``call`` in its hour; raises on a bad call or a DB error (tests, imports)."""
    _check(call)
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        _upsert(conn, hour_key(now or datetime.now(UTC)), call)
        conn.commit()


def record(workspace_path: Path, call: UsageCall, now: datetime | None = None) -> None:
    """Count ``call``; a failure is logged, never raised (the call itself counts more than its count). A save that
    fails is tried again, then kept aside and added later (module notes). Blocking: it may wait between tries."""
    try:
        _check(call)
    except ValueError as exc:
        # A bad call would never save: logged, not kept
        log.error(f"❌ AI call not counted — {call.source} · {call.use or call.kind}", error=str(exc), exc_info=True)
        return
    hour = hour_key(now or datetime.now(UTC))
    for wait in (*SAVE_WAITS, None):
        try:
            record_strict(workspace_path, call, now)
            break
        except Exception as exc:  # any failure to save: tried again, then kept aside (never lost)
            if wait is None:
                _keep_aside(workspace_path, hour, call, exc)
                return
            # A save that fails once (the database busy) is usually saved on the next try: a debug line, not a warning
            log.debug(f"AI call save failed — trying again in {wait} s", error=str(exc), error_type=type(exc).__name__)
            time.sleep(wait)
    add_kept_aside(workspace_path)


def kept_aside_path(workspace_path: Path) -> Path:
    return db_path(workspace_path).parent / KEPT_ASIDE_FILENAME


def _keep_aside(workspace_path: Path, hour: str, call: UsageCall, error: BaseException) -> None:
    """A call whose save failed every try, kept in the side file until a save works again."""
    path = kept_aside_path(workspace_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _ASIDE_LOCK, path.open("a", encoding="utf-8") as aside:
            aside.write(json.dumps({"hour": hour, **asdict(call)}) + "\n")
    except OSError as exc:
        log.error(f"❌ AI call not counted — {call.source} · {call.use or call.kind}: its save and its side file "
                  "both failed", error=str(error), side_error=str(exc), exc_info=True)
        return
    log.warning(f"⚠️ AI call kept aside — its save failed: {call.source} · {call.use or call.kind}; added once a save "
                "works again", error=str(error), error_type=type(error).__name__, cost=call.cost)


def _read_aside(path: Path) -> list[tuple[str, UsageCall]]:
    """The calls a side file holds. A line that can't be read (cut by a crash) is left out, with a warning."""
    calls: list[tuple[str, UsageCall]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            fields = json.loads(line)
            calls.append((str(fields.pop("hour")), UsageCall(**fields)))
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("⚠️ AI usage: a call kept aside can't be read — left out", line=number, error=str(exc))
    return calls


def add_kept_aside(workspace_path: Path) -> int:
    """Add the calls kept aside to ``ai_calls``, in one transaction; how many. The file is taken first (renamed), so
    a call kept aside meanwhile, by this process or another, waits for the next time; a failed add puts them back."""
    path = kept_aside_path(workspace_path)
    if not path.exists():
        return 0
    taking = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.adding")
    with _ASIDE_LOCK:
        try:
            os.replace(path, taking)
        except FileNotFoundError:
            return 0  # another process took them
    calls = _read_aside(taking)
    try:
        add_rows(workspace_path, calls)
    except Exception as exc:  # the database failed again: the calls go back to the side file
        with _ASIDE_LOCK, path.open("a", encoding="utf-8") as aside:
            aside.write(taking.read_text(encoding="utf-8"))
        taking.unlink()
        log.warning("⚠️ AI usage: the calls kept aside can't be added yet — kept for the next save", calls=len(calls),
                    error=str(exc))
        return 0
    taking.unlink()
    log.info(f"✅ AI usage: {len(calls)} call(s) kept aside are counted now", calls=len(calls))
    return len(calls)


def _aside_usage(workspace_path: Path, profile_id: str, kinds: tuple[str, ...], day: str, hour: str) -> ProfileUsage:
    """What the calls kept aside add to a profile's usage today and this hour (``profile_usage``)."""
    path = kept_aside_path(workspace_path)
    if not path.exists():
        return ProfileUsage(0, 0.0, 0, 0.0)
    asks = asks_hour = 0
    cost = estimate = 0.0
    for at, call in _read_aside(path):
        if call.profile_id != profile_id or call.kind not in kinds or call.result == "failed" or at < day:
            continue
        asks += call.requests
        asks_hour += call.requests if at == hour else 0
        cost += call.cost
        estimate += call.estimate
    return ProfileUsage(asks, cost, asks_hour, estimate)


async def record_async(workspace_path: Path, call: UsageCall) -> None:
    await asyncio.to_thread(record, workspace_path, call, datetime.now(UTC))


def add_rows(workspace_path: Path, rows: list[tuple[str, UsageCall]]) -> int:
    """Add already-summed rows (``(hour key, call)``) in one transaction — the one-time HomeHiro import."""
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        for hour, call in rows:
            _check(call)
            _upsert(conn, hour, call)
        conn.commit()
    return len(rows)


def profile_usage(
    workspace_path: Path, profile_id: str, now: datetime | None = None, *, kinds: tuple[str, ...] = ("question",)
) -> ProfileUsage:
    """What a profile answered today (the server's local day) and this hour — what its limits read.

    Failed calls don't count: they cost nothing and a profile that keeps failing must not run out.
    ``kinds``: the calls of this kind of profile — an AI profile's are questions; a voice profile's speech, an
    embedding profile's embeddings… (an image or voice profile's id is another kind of profile's).
    """
    now = now or datetime.now(UTC)
    marks = ", ".join("?" * len(kinds))
    aside = _aside_usage(workspace_path, profile_id, kinds, hour_key(local_day_start(now)), hour_key(now))
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        today = conn.execute(
            "SELECT COALESCE(SUM(requests), 0), COALESCE(SUM(cost), 0.0), COALESCE(SUM(estimate), 0.0) FROM ai_calls "
            f"WHERE profile_id = ? AND hour >= ? AND result != 'failed' AND kind IN ({marks})",
            (profile_id, hour_key(local_day_start(now)), *kinds),
        ).fetchone()
        hour = conn.execute(
            "SELECT COALESCE(SUM(requests), 0) FROM ai_calls "
            f"WHERE profile_id = ? AND hour = ? AND result != 'failed' AND kind IN ({marks})",
            (profile_id, hour_key(now), *kinds),
        ).fetchone()
    return ProfileUsage(
        asks_today=int(today[0]) + aside.asks_today,
        cost_today=float(today[1]) + aside.cost_today,
        asks_this_hour=int(hour[0]) + aside.asks_this_hour,
        estimate_today=float(today[2]) + aside.estimate_today,
    )


def local_month_start(now: datetime) -> datetime:
    """The first moment of the server's local month containing ``now``, as a UTC moment."""
    return local_day_start(now).astimezone().replace(day=1).astimezone(UTC)


def plan_month_worth(workspace_path: Path, provider: str, now: datetime | None = None) -> float:
    """What a plan tool's calls of this month (the server's local month) would have cost at API prices."""
    ensure_db(workspace_path)
    with opened(db_path(workspace_path)) as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(estimate), 0.0) FROM ai_calls WHERE billing = 'plan' AND provider = ? AND hour >= ? "
            "AND result != 'failed'",
            (provider, hour_key(local_month_start(now or datetime.now(UTC)))),
        ).fetchone()
    return float(row[0])


def read_rows(workspace_path: Path, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """The rows of the hours that overlap [start, end), as stored (ids, not names)."""
    end_hour = hour_start(end)
    # An end inside an hour (a half-hour time zone's midnight) still takes that hour.
    end_key = hour_key(end_hour if end_hour == end.astimezone(UTC) else end_hour + timedelta(hours=1))
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(
            "SELECT * FROM ai_calls WHERE hour >= ? AND hour < ? ORDER BY hour", (hour_key(start), end_key)
        )
        return [dict(r) for r in cur.fetchall()]
