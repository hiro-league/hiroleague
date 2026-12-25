"""The warning before an AI profile's daily limit is used up (the live reply speed's fix list, 7).

A profile with ``warn_near_limit`` on (:class:`~...domain.preferences.AiProfile`; Hiro's chat has it on by default) is
close to its limit once it spent :data:`CLOSE_SHARE` of ``max_cost_day`` today. The gate asks :func:`after_call` for
each call it counts, from what the meter holds in memory; the first one that finds the profile close says so once on
the domain bus (``AI_LIMIT_CLOSE``), and the running core tells the owner (``runtime/part_notices.py``). What is close
now is also a warning in the admin (``runtime/problems.py``), as long as it lasts.

Only the day's dollars are warned about: ``max_per_hour`` is over within the hour.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger

from ...domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ...domain.preferences import JOB_PRESETS, ai_fallback_chain
from ...domain.preferences.jobs import job_profile_ref
from ..ai_usage.store import UsageCall
from .usage import meter_for, why_limited

log = Logger.get("AI.LIMITS")

# How much of its daily limit a profile has spent when it is close to it
CLOSE_SHARE = 0.8

# What was said on the bus already, by (workspace, the warning's key): once a day for a profile and its limit. A
# restart forgets it, and the notice's own id keeps the owner from hearing it twice.
_SAID: set[tuple[str, str]] = set()
_SAID_LOCK = threading.Lock()


@dataclass(frozen=True)
class LimitWarning:
    """A profile close to its daily limit now, or past it."""

    profile_id: str
    label: str
    spent: float
    limit: float
    used_up: bool
    goes_on_with: str  # the fallback that answers once the limit is used, by its name; "" when none can
    key: str
    day_ends: datetime

    @property
    def title(self) -> str:
        return f"{self.label} {'has used' if self.used_up else 'is close to'} its daily limit"

    @property
    def then(self) -> str:
        """What the limit does, in words."""
        if self.used_up:
            return (f"It goes on with {self.goes_on_with} until midnight." if self.goes_on_with
                    else "It has stopped until midnight.")
        return (f"Once it is used, it goes on with {self.goes_on_with} until midnight." if self.goes_on_with
                else "Once it is used, it stops until midnight.")

    @property
    def spending(self) -> str:
        return f"${self.spent:.2f} of ${self.limit:g} used today"


def _key(profile_id: str, limit: float, now: datetime) -> str:
    # The limit is part of it: one raised during the day can be close again, and is said again
    return f"{profile_id}:{now.astimezone():%Y-%m-%d}:{limit:g}"


def _day_ends(now: datetime) -> datetime:
    """The next midnight of the server's local day, in UTC."""
    tomorrow = now.astimezone().date() + timedelta(days=1)
    return datetime.combine(tomorrow, time()).astimezone(UTC)


def is_close(spent: float, limit: float) -> bool:
    return spent >= limit * CLOSE_SHARE


def _preferences(workspace_path: Path) -> Any:
    from ...runtime.preferences_runtime import preferences_runtime_for

    return preferences_runtime_for(workspace_path).current


def _goes_on_with(workspace_path: Path, prefs: Any, profile_id: str) -> str:
    """The first fallback that can answer once the profile's limit is used, by its name."""
    from ...domain.credential_store import CredentialStore
    from ...domain.preferences.resolvers import model_kind, profile_model_available
    from ...domain.workspace import workspace_id_for_path

    workspace_id = workspace_id_for_path(workspace_path)
    if workspace_id is None:
        return ""
    store = CredentialStore(workspace_path, workspace_id)
    for_hiro = profile_id in {job_profile_ref(prefs, job) for job in JOB_PRESETS}
    for pid in ai_fallback_chain(prefs.ai.profiles, profile_id)[1:]:
        profile = prefs.ai.profiles[pid]
        # A plan tool is no chat model: Hiro's jobs pass over it, an app's ask doesn't
        if (for_hiro if profile.is_plan else not profile_model_available(profile.model, store)):
            continue
        kind = "plan" if profile.is_plan else model_kind(profile.model)
        if not why_limited(profile, kind, meter_for(workspace_path).seen("ai", pid),
                           plan_ratio=prefs.ai.plan_ratio(profile.model)):
            return profile.label
    return ""


def warning_for(workspace_path: Path, profile_id: str) -> LimitWarning | None:
    """The profile's warning now, or None: it isn't close, or it doesn't warn (blocking: it may read AI usage)."""
    prefs = _preferences(workspace_path)
    profile = prefs.ai.profiles.get(profile_id)
    if profile is None or not profile.warn_near_limit:
        return None
    now = datetime.now(UTC)
    spent = meter_for(workspace_path).seen("ai", profile_id, now).spent_today(prefs.ai.plan_ratio(profile.model))
    if not is_close(spent, profile.max_cost_day):
        return None
    return LimitWarning(
        profile_id=profile_id, label=profile.label, spent=spent, limit=profile.max_cost_day,
        used_up=spent >= profile.max_cost_day, goes_on_with=_goes_on_with(workspace_path, prefs, profile_id),
        key=_key(profile_id, profile.max_cost_day, now), day_ends=_day_ends(now))


def warnings_now(workspace_path: Path) -> list[LimitWarning]:
    """Every profile close to its daily limit now (blocking)."""
    found = (warning_for(workspace_path, pid) for pid in list(_preferences(workspace_path).ai.profiles))
    return [w for w in found if w is not None]


def after_call(workspace_path: Path, call: UsageCall, profile_kind: str) -> None:
    """The gate counted ``call``: say it on the bus when it brought its profile close to its limit. Reads memory only,
    since a call may be counted on the event loop, and never raises: the call was made and counted."""
    if profile_kind != "ai" or not call.profile_id:
        return
    try:
        prefs = _preferences(workspace_path)
        profile = prefs.ai.profiles.get(call.profile_id)
        if profile is None or not profile.warn_near_limit:
            return
        now = datetime.now(UTC)
        usage = meter_for(workspace_path).held("ai", call.profile_id, now)
        if usage is None or not is_close(usage.spent_today(prefs.ai.plan_ratio(profile.model)), profile.max_cost_day):
            return
        said = (str(workspace_path), _key(call.profile_id, profile.max_cost_day, now))
        with _SAID_LOCK:
            if said in _SAID:
                return
            _SAID.add(said)
        get_domain_event_bus().publish(DomainEvent(DomainEventType.AI_LIMIT_CLOSE, workspace_path,
                                                   {"profile_id": call.profile_id}))
    except Exception as exc:  # the warning is lost, the call isn't
        log.error("❌ AI limits: couldn't tell whether a profile is close to its daily limit",
                  profile=call.profile_id, error=str(exc), exc_info=True)


def forget_said() -> None:
    """Drop what was said (tests)."""
    with _SAID_LOCK:
        _SAID.clear()
