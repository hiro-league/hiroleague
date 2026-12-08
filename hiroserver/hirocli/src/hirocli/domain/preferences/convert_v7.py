"""One-time conversion of ``preferences.json`` v6 → v7: every profile has a daily limit (Ground B, phase 5).

A profile with no limit stopped nothing, so every kind of profile now has one that can't be removed
(``defaults.daily_limit_field``). A new profile starts at ``DAILY_LIMIT_DEFAULT``; a house that already has profiles
must not find them stopped the day it upgrades, so each profile without a limit gets the larger of the default and
twice its busiest day of the last ``LOOK_BACK_DAYS`` days, rounded up to a whole dollar (Michel, December 7, 2026).
Speech to text gets its limit the same way, from the transcriptions counted under no profile.

Runs from ``load_preferences`` on the RAW JSON, before validation, when ``version < 7`` (after the older
conversions); a v7 file is never touched. It reads AI usage (``ai_calls`` in ``workspace.db``) and writes nothing
there: a workspace with no database yet has no busiest day. A plan tool's calls are counted at its plan's price
(``models_ai.PlanPrice``), as its limit reads them.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.sqlite import opened

from ..db import db_path
from .defaults import DAILY_LIMIT_DEFAULT, LISTEN_PROFILE_ID, PROFILE_CALL_KINDS
from .models_ai import default_plan_prices

V7 = 7
LOOK_BACK_DAYS = 30

# Where each kind of profile is kept in the raw file.
_PROFILES_AT: dict[str, tuple[str, ...]] = {
    "ai": ("ai", "profiles"),
    "voice": ("voice", "profiles"),
    "embedding": ("embedding", "profiles"),
    "rerank": ("rerank", "profiles"),
    "image": ("image_profiles",),
}


@dataclass
class LimitConversionSummary:
    """What the conversion set (one INFO line from the caller)."""

    limits: dict[str, float] = field(default_factory=dict)  # "<kind>:<profile id>" → the daily limit set

    def line(self) -> str:
        if not self.limits:
            return "every profile had a daily limit"
        raised = {k: v for k, v in self.limits.items() if v > DAILY_LIMIT_DEFAULT}
        words = f"{len(self.limits)} daily limit(s) set, ${DAILY_LIMIT_DEFAULT:g} unless the profile spent more"
        if raised:
            words += ": " + ", ".join(f"{k} ${v:g}" for k, v in raised.items())
        return words


def starting_limit(busiest_day: float) -> float:
    """A profile's first limit: the default, or twice its busiest day rounded up to a whole dollar when that is more."""
    return max(DAILY_LIMIT_DEFAULT, float(math.ceil(busiest_day * 2))) if busiest_day > 0 else DAILY_LIMIT_DEFAULT


def busiest_days(workspace_path: Path, plan_ratios: dict[str, float]) -> dict[tuple[str, str], float]:
    """(profile kind, profile id) → the most it spent in one day of the last ``LOOK_BACK_DAYS`` days (UTC days), in
    real dollars: a plan call's API-price estimate times its plan's ratio. Speech to text is ("listen", "listen")."""
    path = db_path(workspace_path)
    if not path.exists():
        return {}
    by_call_kind = {call_kind: kind for kind, call_kinds in PROFILE_CALL_KINDS.items() for call_kind in call_kinds}
    spent: dict[tuple[str, str, str], float] = {}  # (kind, profile id, day) → dollars
    with opened(f"file:{path}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT kind, profile_id, provider, billing, substr(hour, 1, 10), SUM(cost), SUM(estimate) FROM ai_calls "
            "WHERE result != 'failed' AND hour >= strftime('%Y-%m-%dT00:00:00Z', 'now', ?) GROUP BY 1, 2, 3, 4, 5",
            (f"-{LOOK_BACK_DAYS} days",),
        ).fetchall()
    for call_kind, profile_id, provider, billing, day, cost, estimate in rows:
        kind = by_call_kind.get(call_kind)
        if kind is None:
            continue
        if kind == "listen":
            profile_id = LISTEN_PROFILE_ID  # speech to text was counted under no profile
        if not profile_id:
            continue
        dollars = float(cost or 0.0)
        if billing == "plan":
            dollars += float(estimate or 0.0) * plan_ratios.get(provider, 1.0)
        key = (kind, profile_id, day)
        spent[key] = spent.get(key, 0.0) + dollars
    busiest: dict[tuple[str, str], float] = {}
    for (kind, profile_id, _day), dollars in spent.items():
        busiest[(kind, profile_id)] = max(busiest.get((kind, profile_id), 0.0), dollars)
    return busiest


def _plan_ratios(data: dict[str, Any]) -> dict[str, float]:
    """The plans' ratios as the raw file has them, else their defaults (the file's own are validated later)."""
    ratios = {provider: price.ratio for provider, price in default_plan_prices().items()}
    ai = data.get("ai")
    plans = ai.get("plans") if isinstance(ai, dict) else None
    if isinstance(plans, dict):
        for provider, price in plans.items():
            try:
                ratios[provider] = float(price["price_month"]) / float(price["worth_month"])
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue  # validation reports a broken price
    return ratios


def _profiles(data: dict[str, Any], at: tuple[str, ...]) -> dict[str, Any] | None:
    node: Any = data
    for key in at:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else None


def convert_preferences_v6_to_v7(workspace_path: Path, data: dict[str, Any]) -> tuple[dict[str, Any], LimitConversionSummary]:
    """Convert the raw v6 dict (a copy is returned; ``data`` is not changed). See the module notes."""
    summary = LimitConversionSummary()
    out: dict[str, Any] = json.loads(json.dumps(data))  # deep copy of plain JSON
    busiest = busiest_days(workspace_path, _plan_ratios(out))
    for kind, at in _PROFILES_AT.items():
        profiles = _profiles(out, at)
        for pid, profile in (profiles or {}).items():
            if isinstance(profile, dict) and profile.get("max_cost_day") is None:
                profile["max_cost_day"] = summary.limits[f"{kind}:{pid}"] = starting_limit(busiest.get((kind, pid), 0.0))
    llm = out.setdefault("llm", {})
    if isinstance(llm, dict) and llm.get("stt_max_cost_day") is None:
        llm["stt_max_cost_day"] = summary.limits["listen"] = starting_limit(
            busiest.get(("listen", LISTEN_PROFILE_ID), 0.0)
        )
    out["version"] = V7
    return out, summary


__all__ = [
    "LOOK_BACK_DAYS",
    "V7",
    "LimitConversionSummary",
    "busiest_days",
    "convert_preferences_v6_to_v7",
    "starting_limit",
]
