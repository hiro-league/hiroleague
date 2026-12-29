"""One-time conversion of ``preferences.json`` v7 → v8: the default profile for background jobs.

In v7 a background job whose field was empty borrowed the model of Hiro's chat profile (the knowledge query rewrite
that of knowledge answering, the graph's small steps that of graph extraction, each when set) and ran it with the
job's own tuning from the code: a mix of a profile and the code's settings. From v8 such a job uses the default
profile (``llm.background_profile``) whole, and Hiro's chat keeps its own, higher settings (Michel's call). Runs from
``load_preferences`` on the RAW JSON, before validation, when ``version < 8`` (after the older conversions); a v8
file is never touched.

1. The default profile is made from Hiro's chat profile: its model, backups (fallback) and context window, with the
   default profile's settings (``_V8_DEFAULT``: temperature 0, thinking off, 4,096 max tokens) and
   Hiro's chat's daily limit; ``llm.background_profile`` points at it. With no chat profile there is none, and the
   field stays empty.
2. Nothing runs differently after the upgrade: each background job whose field is empty, and whose model, context
   window, backups or tuning would change on the default profile, is pinned to a profile of its own holding what it
   ran with in v7: the borrowed profile's model, context window and backups, the job's v7 tuning, Hiro's chat's
   daily limit (v7's jobs shared chat's budget). A job that ran then as the default profile runs now stays on it. Reading pictures is left as it is
   (empty is off, before and after).

It only adds: no field or profile is removed or changed. The caller validates the result, saves it as version 8 and
logs one summary line.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .defaults import DAILY_LIMIT_DEFAULT
from .jobs import job_preset, unique_profile_id

V8 = 8

# The default profile's settings as version 8 made it: temperature, max tokens and thinking. Frozen here, as _V7_JOBS:
# they are what most v7 jobs ran with, so those jobs stay on it, whatever the code's preset becomes.
_V8_DEFAULT: tuple[float, int, str] = (0.0, 4096, "off")

_CHAT_FIELD = "llm.chat_profile"

# What v7 ran a background job with when its field was empty: (its field, the job it borrowed the model from, the
# job's temperature, max tokens and thinking). Frozen here: it is what a v7 house ran, whatever the code's presets
# become.
_V7_JOBS: dict[str, tuple[str, str, float, int, str | None]] = {
    "memory": ("memory.retrieval.profile", "chat", 0.0, 8192, "low"),
    "knowledge": ("knowledge.answering.profile", "chat", 0.2, 1600, None),
    "rewrite": ("knowledge.answering.rewrite_profile", "knowledge", 0.0, 1024, "off"),
    "graph_extraction": ("graph.extraction_profile", "chat", 0.0, 4096, "off"),
    "graph_small": ("graph.small_profile", "graph_extraction", 0.0, 2048, "off"),
    "reminders": ("reminders.agent_profile", "chat", 0.0, 4096, "off"),
    "memory_extraction": ("memory.person.profile", "chat", 0.0, 4096, "off"),
    "initiation": ("initiation.profile", "chat", 0.3, 2048, "off"),
}


@dataclass
class BackgroundConversionSummary:
    """What the conversion did (one INFO line from the caller)."""

    default_profile: str | None = None  # the default profile's id; None = no chat profile to make it from
    pinned: dict[str, str] = field(default_factory=dict)  # job → the profile made to keep its v7 settings

    def line(self) -> str:
        words = (f"default profile {self.default_profile} made from Hiro's chat" if self.default_profile
                 else "no chat profile, so no default profile")
        if self.pinned:
            words += "; kept on their v7 settings: " + ", ".join(f"{job} ({pid})" for job, pid in self.pinned.items())
        return words


def _get(data: dict[str, Any], path: str) -> Any:
    node: Any = data
    for key in path.split("."):
        node = node.get(key) if isinstance(node, dict) else None
    return node


def _set(data: dict[str, Any], path: str, value: Any) -> None:
    *parents, name = path.split(".")
    node = data
    for key in parents:
        child = node.get(key)
        if not isinstance(child, dict):
            child = node[key] = {}
        node = child
    node[name] = value


def _ref(data: dict[str, Any], path: str) -> str | None:
    """The profile id a field holds (None when empty), as ``jobs.job_profile_ref`` reads it."""
    value = _get(data, path)
    return str(value).strip() or None if value is not None else None


def _v7_source(data: dict[str, Any], job: str) -> str | None:
    """The profile id an empty field borrowed in v7: the first set field along the job's v7 chain."""
    seen: set[str] = set()
    current: str | None = job
    while current is not None and current not in seen:
        seen.add(current)
        path, parent = (_CHAT_FIELD, None) if current == "chat" else _V7_JOBS[current][:2]
        ref = _ref(data, path)
        if ref is not None:
            return ref
        current = parent
    return None


def _runs(profile: dict[str, Any], temperature: Any, max_tokens: Any, thinking: Any) -> dict[str, Any]:
    """What a job runs with: the profile's model, context window and backups, and the tuning."""
    return {
        "model": profile.get("model"),
        "num_ctx": profile.get("num_ctx"),
        "fallback": str(profile.get("fallback") or "").strip() or None,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "thinking": thinking,
    }


def _v7_runs(data: dict[str, Any], profiles: dict[str, Any], job: str) -> dict[str, Any] | None:
    """What a job with an empty field ran with in v7 (None: its field is set, or it was off)."""
    path, parent, temperature, max_tokens, thinking = _V7_JOBS[job]
    if _ref(data, path) is not None:
        return None
    source = profiles.get(_v7_source(data, parent) or "")
    return _runs(source, temperature, max_tokens, thinking) if isinstance(source, dict) else None


def _profile(label: str, preset: str, runs: dict[str, Any], limit: Any) -> dict[str, Any]:
    """A raw AI profile that runs as ``runs`` says, with the daily limit ``limit``."""
    payload = {"label": label, "preset": preset, "max_cost_day": limit, **runs}
    return {k: v for k, v in payload.items() if v is not None}  # None is each field's default


def convert_preferences_v7_to_v8(data: dict[str, Any]) -> tuple[dict[str, Any], BackgroundConversionSummary]:
    """Convert the raw v7 dict (a copy is returned; ``data`` is not changed). See the module notes."""
    summary = BackgroundConversionSummary()
    out: dict[str, Any] = json.loads(json.dumps(data))  # deep copy of plain JSON
    ai = out.setdefault("ai", {})
    profiles = ai.setdefault("profiles", {}) if isinstance(ai, dict) else None
    if not isinstance(profiles, dict):
        out["version"] = V8
        return out, summary  # validation reports it
    before = {job: _v7_runs(out, profiles, job) for job in _V7_JOBS}  # read before anything is added

    # Each profile made starts at Hiro's chat's daily limit: the jobs shared chat's budget in v7, so none stops
    # sooner than it did (Michel's call); a new profile's limit with no chat profile
    chat_profile = profiles.get(_ref(out, _CHAT_FIELD) or "")
    limit = (chat_profile.get("max_cost_day", DAILY_LIMIT_DEFAULT) if isinstance(chat_profile, dict)
             else DAILY_LIMIT_DEFAULT)
    background = job_preset("background")
    default_id = _ref(out, background.path)
    if default_id not in profiles:
        default_id = None
        chat = profiles.get(_ref(out, _CHAT_FIELD) or "")
        if isinstance(chat, dict) and chat.get("model"):
            default_id = unique_profile_id(profiles, background.profile_id)
            runs = _runs(chat, *_V8_DEFAULT)
            profiles[default_id] = _profile(background.label, background.id, runs, limit)
            _set(out, background.path, default_id)
    summary.default_profile = default_id
    default = profiles.get(default_id or "")
    after = (_runs(default, default.get("temperature"), default.get("max_tokens"), default.get("thinking"))
             if isinstance(default, dict) else None)

    for job, runs in before.items():
        if runs is None or runs == after:
            continue
        preset = job_preset(job)
        pid = unique_profile_id(profiles, preset.profile_id)
        profiles[pid] = _profile(preset.label, job, runs, limit)
        _set(out, preset.path, pid)
        summary.pinned[job] = pid

    out["version"] = V8
    return out, summary


__all__ = ["V8", "BackgroundConversionSummary", "convert_preferences_v7_to_v8"]
