"""A profile's limits (Phase 7a), read from the core's AI usage (Phase 7b: ``services/ai_usage``).

``max_cost_day`` (USD over the home's day; every profile has one, Ground B phase 5) and ``max_per_hour`` (asks in
the current clock hour; plan and local models, optional): whichever is reached first stops the profile. A plan
tool's calls are free on the bill, so they count at their plan's price: their API-price estimate times the plan's
ratio (``models_ai.PlanPrice``). The home's day is the server machine's local day (the core has no separate home
time zone). The counts themselves live in ``ai_calls`` (``ai_usage.store``).

The same limits hold for an app's asks (``runner.py``), for Hiro's own jobs (``JobLimits``, handed to the job
resolvers in ``domain/preferences/resolvers.py``) and for every call the gate counts (``gate.py``): a profile at its
limit is passed over for its fallback, or its call is refused. AI profiles hold both limits; voice, embedding, rerank
and image profiles hold ``max_cost_day``, and so does speech to text (``llm.stt_max_cost_day``, ``listen``).

``UsageMeter`` keeps what each profile spent in memory, so a limit read before a call costs nothing: it reads
``ai_calls`` once, then adds each call the gate counts, and reads again after ``METER_REFRESH_S`` (calls other
processes counted: the CLI, an import) or when the hour or the day turns.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger

from ...domain.preferences.defaults import PROFILE_CALL_KINDS
from ..ai_usage.store import ProfileUsage, UsageCall, hour_key, hour_start, local_day_start, profile_usage

log = Logger.get("AI.LIMITS")

AskKind = str  # "api" | "local" | "plan"

# The kinds of profile, and the calls of each that its limits read (ai_calls.kind).
PROFILE_KINDS = PROFILE_CALL_KINDS
METER_REFRESH_S = 30.0

# Waits for the counts already handed to the gate's writer (``gate.flush``), so a read of ai_calls holds them: the
# gate sets it. Fix: a read right after a count could miss it while the writer had not written it yet.
_settle_counts: Callable[[], None] | None = None


def settle_counts_before_reads(settle: Callable[[], None]) -> None:
    global _settle_counts
    _settle_counts = settle

# The profiles each of Hiro's jobs passes over now, by (workspace, job, profile id): a profile at its limit is said
# once when the job starts passing it over and once when it answers the job again, not on every call.
_PASSED_OVER: set[tuple[str, str, str]] = set()


def why_limited(
    profile: Any, kind: AskKind, usage: ProfileUsage, now: datetime | None = None, *, plan_ratio: float = 1.0
) -> str | None:
    """Why the profile can't ask now, in words; None when it can. ``profile``: any kind of profile; one without
    ``max_per_hour`` (a voice, embedding, rerank or image profile) has the day's dollars only. ``plan_ratio``: what a
    dollar at API prices costs on the profile's plan (``AiPreferences.plan_ratio``)."""
    now = now or datetime.now(UTC)
    max_cost_day = profile.max_cost_day
    max_per_hour = getattr(profile, "max_per_hour", None)
    if usage.spent_today(plan_ratio) >= max_cost_day:
        return f"its ${max_cost_day:g} for today is used (again after midnight)"
    if kind in ("plan", "local") and max_per_hour is not None and usage.asks_this_hour >= max_per_hour:
        again = (hour_start(now) + timedelta(hours=1)).astimezone()
        return f"its {max_per_hour} asks this hour are used (again at {_clock(again)})"
    return None


@dataclass
class _Seen:
    read_at: float
    day: str
    hour: str
    usage: ProfileUsage


class UsageMeter:
    """What each profile of one workspace spent today and asked this hour (module notes). Thread-safe."""

    def __init__(self, workspace_path: Path) -> None:
        self._workspace_path = workspace_path
        self._lock = threading.Lock()
        self._seen: dict[tuple[str, str], _Seen] = {}

    def seen(self, profile_kind: str, profile_id: str, now: datetime | None = None) -> ProfileUsage:
        """The profile's usage now. Reads ``ai_calls`` (a short SQLite read) only when it holds nothing fresh."""
        now = now or datetime.now(UTC)
        day, hour = hour_key(local_day_start(now)), hour_key(now)
        key = (profile_kind, profile_id)
        with self._lock:
            held = self._seen.get(key)
            if held is not None and held.day == day and held.hour == hour and time.monotonic() - held.read_at < METER_REFRESH_S:
                return held.usage
        if _settle_counts is not None:
            _settle_counts()
        usage = profile_usage(self._workspace_path, profile_id, now, kinds=PROFILE_KINDS[profile_kind])
        with self._lock:
            self._seen[key] = _Seen(time.monotonic(), day, hour, usage)
        return usage

    def held(self, profile_kind: str, profile_id: str, now: datetime) -> ProfileUsage | None:
        """What is in memory of the profile's usage today, with no read; None when nothing is."""
        with self._lock:
            held = self._seen.get((profile_kind, profile_id))
            return held.usage if held is not None and held.day == hour_key(local_day_start(now)) else None

    def add(self, profile_kind: str, call: UsageCall) -> None:
        """A call the gate counts, added to what its profile spent (read again later from ``ai_calls``)."""
        if not call.profile_id or call.result == "failed" or profile_kind not in PROFILE_KINDS:
            return
        with self._lock:
            held = self._seen.get((profile_kind, call.profile_id))
            if held is None:
                return  # nothing held: the next read takes it from ai_calls
            held.usage = ProfileUsage(
                asks_today=held.usage.asks_today + call.requests,
                cost_today=held.usage.cost_today + float(call.cost or 0.0),
                asks_this_hour=held.usage.asks_this_hour + call.requests,
                estimate_today=held.usage.estimate_today + float(call.estimate or 0.0),
            )


_METERS: dict[str, UsageMeter] = {}
_METERS_LOCK = threading.Lock()


def meter_for(workspace_path: Path) -> UsageMeter:
    """The workspace's meter in this process."""
    try:
        key = str(workspace_path.resolve())
    except OSError:
        key = str(workspace_path)
    with _METERS_LOCK:
        meter = _METERS.get(key)
        if meter is None:
            meter = _METERS[key] = UsageMeter(workspace_path)
        return meter


def forget_meters() -> None:
    """Drop every meter (tests: each starts from ai_calls)."""
    with _METERS_LOCK:
        _METERS.clear()


class JobLimits:
    """An AI profile's limits for one of Hiro's own jobs, as an app's ask has them (``runner.py``).

    Handed to a job resolver (``resolve_job_model(..., limits=...)``), which asks it for each usable profile of the
    job's chain and moves on to the profile's fallback when it answers why the profile can't run. One per
    resolve: ``passed_over`` keeps why each profile was passed over, so a job left with no profile can say that its
    limits stopped it rather than that it has no model. Hiro's jobs run on API and local models (a plan tool is no
    chat model), so their dollars are the billed cost.
    """

    def __init__(self, workspace_path: Path, job: str) -> None:
        self._workspace_path = workspace_path
        self.job = job
        self.passed_over: list[str] = []

    def __call__(self, profile_id: str, profile: Any, kind: AskKind) -> str | None:
        """Why ``profile`` can't run this job now, in words; None when it can."""
        try:
            seen = meter_for(self._workspace_path).seen("ai", profile_id)
        except Exception as exc:  # a limit we can't read must not stop Hiro's work (as an app's ask); it's logged
            log.error(f"❌ AI usage unreadable — {profile.label}", job=self.job, error=str(exc), exc_info=True)
            return None
        why = why_limited(profile, kind, seen)
        key = (str(self._workspace_path), self.job, profile_id)
        if why:
            self.passed_over.append(f"{profile.label}: {why}")
            if key not in _PASSED_OVER:
                _PASSED_OVER.add(key)
                log.warning(
                    f"⚠️ AI profile at its limit — Hiro's {self.job} passes over {profile.label}: {why}",
                    job=self.job,
                    profile=profile_id,
                    cost_today=round(seen.cost_today, 4),
                    asks_this_hour=seen.asks_this_hour,
                )
        elif key in _PASSED_OVER:
            _PASSED_OVER.discard(key)
            log.info(f"✅ AI profile within its limit again — {profile.label} runs Hiro's {self.job}", job=self.job, profile=profile_id)
        return why

    @property
    def stopped(self) -> bool:
        """Whether a limit passed over at least one profile in this resolve."""
        return bool(self.passed_over)

    def words(self) -> str:
        """What a person reads when the limits left the job with no profile."""
        return "; ".join(self.passed_over)


def _clock(at: datetime) -> str:
    # 12-hour clock with AM/PM (people read this note).
    return at.strftime("%I:%M %p").lstrip("0")
