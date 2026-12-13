"""Hiro's own AI jobs and the AI profiles they use (Phase 7b step 5).

Each of the core's own jobs (chat, memory retrieval, knowledge answering, …) points at ONE AI profile
(``prefs.ai.profiles``) through its own preference field (``JobPreset.path``). The profile carries the
model and its tuning (thinking, temperature, max tokens, context window, instructions) and a fallback
chain, so tuning profiles are gone: what used to be "a model setting + a tuning profile" is now one pick.

``JOB_PRESETS`` is the code table of every job, and of the default profile (``background``): the AI profile every
background job uses when its own field is empty (``llm.background_profile``):

- ``path`` — the preference field holding the job's AI profile id (``None`` = not set);
- ``profile_id`` / ``label`` — the id and name of the profile made for the job by default (the
  one-time conversions, onboarding); such a profile carries ``preset=<job id>`` so the admin
  shows "Default", hides Delete and offers Restore default;
- ``when_empty`` — what an empty field means: ``background``, the default profile whole (its model, tuning, backups
  and limits; never mixed with this table's tuning), or ``off`` (Hiro's chat, reading pictures, which needs a model
  that reads pictures, and the default profile itself);
- ``temperature`` / ``max_tokens`` / ``thinking`` — the preset tuning (the old tuning presets' values),
  used for a default profile and for Restore default.

An AI profile's limits (``max_cost_day`` / ``max_per_hour``) hold for these jobs as they hold for an app's asks:
each call is counted under the profile that answered it, and a profile at its limit is passed over for its fallback;
with none left the job stops until the limit frees (``resolvers.py``, ``services/ai_ask/usage.JobLimits``). Every
profile has a daily limit (``defaults.daily_limit_field``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from .defaults import ThinkingLevel

if TYPE_CHECKING:
    from .models_ai import AiProfile

JobId = Literal[
    "chat",
    "background",
    "memory",
    "knowledge",
    "rewrite",
    "graph_extraction",
    "graph_small",
    "vision",
    "reminders",
    "memory_extraction",
    "initiation",
]

# What a job's empty field means (module notes).
WhenEmpty = Literal["background", "off"]


@dataclass(frozen=True)
class JobPreset:
    """One of Hiro's own AI jobs (module notes)."""

    id: str
    path: str
    profile_id: str
    label: str
    when_empty: WhenEmpty
    temperature: float
    max_tokens: int
    thinking: ThinkingLevel | None


# The old tuning presets' values, kept per job (balanced_chat, memory_extraction, knowledge_answering,
# knowledge_rewrite, graphiti_extraction, graphiti_small).
# Vision used a hard-coded 0.7 / 4096 in services/vision_service.py.
# Chat's 8192: a model that thinks by default (Gemini Flash) spends nearly all of 2048 on its thinking and cuts the
# reply short; 8192 is a first guess, watched in AI usage (tokens out per call, grouped by AI profile).
# Chat thinks at high (Michel's call, Mind B phase 15): at its model's own default, Sonnet 5.5 did no thinking on a
# reply and asked again a question the person had left unanswered; with the reply's Manners and high it didn't.
JOB_PRESETS: dict[str, JobPreset] = {
    p.id: p
    for p in (
        JobPreset("chat", "llm.chat_profile", "hiro-chat", "Hiro's chat", "off", 0.3, 8192, "high"),
        # The default profile: the settings most background jobs share, so chat's higher ones aren't used everywhere
        # (Michel's call). Reasoning off, as the jobs that answer with structured JSON.
        JobPreset("background", "llm.background_profile", "hiro-background", "Default profile", "off", 0.0, 4096, "off"),
        JobPreset(
            "memory", "memory.retrieval.profile", "hiro-memory", "Memory retrieval", "background", 0.0, 8192, "low"
        ),
        # Onboarding's settings, so Restore default puts back what onboarding made (Michel's call): reasoning off
        JobPreset(
            "knowledge", "knowledge.answering.profile", "hiro-knowledge", "Knowledge answering", "background", 0.2,
            4096, "off",
        ),
        # Reasoning off on purpose: a reasoning model would spend the budget thinking and never emit
        # the structured JSON the rewrite needs.
        JobPreset(
            "rewrite",
            "knowledge.answering.rewrite_profile",
            "hiro-rewrite",
            "Knowledge query rewrite",
            "background",
            0.0,
            1024,
            "off",
        ),
        JobPreset(
            "graph_extraction", "graph.extraction_profile", "hiro-graph-extraction", "Graph extraction", "background",
            0.0, 4096, "off",
        ),
        JobPreset(
            "graph_small", "graph.small_profile", "hiro-graph-small", "Graph small steps", "background", 0.0,
            2048, "off",
        ),
        # Off when empty: it needs a model that reads pictures, which the default profile's may not.
        JobPreset("vision", "llm.vision_profile", "hiro-vision", "Reading pictures", "off", 0.7, 4096, None),
        # Reasoning off, as the rewrite: the agent answers with structured JSON (Hiro Row 1 - Mind A).
        JobPreset(
            "reminders", "reminders.agent_profile", "hiro-reminders", "Reminder agent", "background", 0.0, 4096, "off"
        ),
        # Reasoning off, as the reminder agent: it answers with structured JSON (Hiro Row 1 - Mind B).
        JobPreset(
            "memory_extraction", "memory.person.profile", "hiro-memory-extraction", "Memory extraction", "background",
            0.0, 4096, "off",
        ),
        # The initiation turn (Hiro Row 1 - Mind B): the character deciding whether to write first, and the message.
        # Reasoning off, as the other jobs that answer with structured JSON; its temperature is chat's, for the voice;
        # the default profile's token limit, as onboarding makes it.
        JobPreset(
            "initiation", "initiation.profile", "hiro-initiation", "Initiation turn", "background", 0.3, 4096, "off"
        ),
    )
}

# The jobs the default profile doesn't fit: onboarding makes each a profile of its own, from Hiro's chat model with
# its preset's settings (Michel's call): memory search plans several searches (8,192 tokens, thinking low), the
# initiation turn takes chat's temperature for the character's voice (0.3), knowledge answering writes prose (0.2).
OWN_PROFILE_JOBS: tuple[str, ...] = ("memory", "initiation", "knowledge")


def job_preset(job: str) -> JobPreset:
    """The job's preset; ValueError for a job id the core doesn't have."""
    preset = JOB_PRESETS.get(job)
    if preset is None:
        raise ValueError(f"unknown job {job!r} (jobs: {', '.join(JOB_PRESETS)})")
    return preset


def job_profile_ref(prefs: Any, job: str) -> str | None:
    """The AI profile id the job's preference field holds (None when not set)."""
    node: Any = prefs
    for part in job_preset(job).path.split("."):
        node = getattr(node, part, None)
        if node is None:
            return None
    value = str(node).strip()
    return value or None


def job_profile_in_use(prefs: Any, job: str) -> str | None:
    """The AI profile id the job runs on: its own field's, else the default profile's when an empty field means it
    (``when_empty``); None when nothing is set."""
    own = job_profile_ref(prefs, job)
    if own is not None or job_preset(job).when_empty != "background":
        return own
    return job_profile_ref(prefs, "background")


def job_profile_chain(prefs: Any, job: str) -> list[str]:
    """The AI profiles the job walks, in order: the profile it runs on and that profile's fallbacks."""
    from .models_ai import ai_fallback_chain

    profile_id = job_profile_in_use(prefs, job)
    return ai_fallback_chain(prefs.ai.profiles, profile_id) if profile_id is not None else []


def preset_profile(job: str, model: str, *, label: str | None = None) -> "AiProfile":
    """A job's default profile for ``model`` with the preset tuning (validates the model)."""
    from .models_ai import AiProfile

    preset = job_preset(job)
    return AiProfile(
        label=label or preset.label,
        model=model,
        thinking=preset.thinking,
        temperature=preset.temperature,
        max_tokens=preset.max_tokens,
        preset=preset.id,
    )


def restore_preset_tuning(profile: "AiProfile") -> "AiProfile":
    """``profile`` with its job preset's tuning back (thinking, temperature, max tokens, no context
    window, no instructions); the model, limits, fallback and name are kept. ValueError when the
    profile wasn't made as a job's default."""
    if not profile.preset:
        raise ValueError(f"AI profile {profile.label!r} isn't a job's default profile (no preset)")
    preset = job_preset(profile.preset)
    return profile.model_copy(
        update={
            "thinking": preset.thinking,
            "temperature": preset.temperature,
            "max_tokens": preset.max_tokens,
            "num_ctx": None,
            "instructions": "",
        }
    )


def set_background_profiles(prefs: Any, model: str, *, chat_was: str | None = None) -> None:
    """Onboarding's profiles for the background jobs, made from Hiro's chat ``model``: the default profile
    (``llm.background_profile``) and a profile of its own for each job in ``OWN_PROFILE_JOBS``, each with its
    preset's settings. Each takes Hiro's chat profile's backups, context window and daily limit: background jobs
    used to share chat's budget, so none stops sooner than it did (Michel's call). A field that names a profile
    keeps it; when Hiro's chat moved from ``chat_was``, a job's default profile still on that model moves with it
    (made from chat's model, never changed since)."""
    chat = prefs.ai.profiles.get(job_profile_ref(prefs, "chat") or "")
    for job in ("background", *OWN_PROFILE_JOBS):
        preset = job_preset(job)
        kept = prefs.ai.profiles.get(job_profile_ref(prefs, job) or "")
        if kept is not None:
            if chat_was is not None and kept.preset == job and kept.model == chat_was:
                kept.model = model
            continue
        update: dict[str, Any] = {"fallback": chat.fallback, "num_ctx": chat.num_ctx,
                                  "max_cost_day": chat.max_cost_day} if chat is not None else {}
        profile = preset_profile(job, model, label=preset.label).model_copy(update=update)
        profile_id = unique_profile_id(prefs.ai.profiles, preset.profile_id)
        prefs.ai.profiles[profile_id] = profile
        _set_field(prefs, preset.path, profile_id)


def _set_field(prefs: Any, path: str, value: str | None) -> None:
    *parents, name = path.split(".")
    node: Any = prefs
    for part in parents:
        node = getattr(node, part)
    setattr(node, name, value)


def unique_profile_id(existing: Any, wanted: str) -> str:
    """``wanted``, or ``wanted-2``, ``wanted-3``… when the id is taken in ``existing``."""
    if wanted not in existing:
        return wanted
    n = 2
    while f"{wanted}-{n}" in existing:
        n += 1
    return f"{wanted}-{n}"


__all__ = [
    "JOB_PRESETS",
    "OWN_PROFILE_JOBS",
    "JobId",
    "JobPreset",
    "WhenEmpty",
    "job_preset",
    "job_profile_chain",
    "job_profile_in_use",
    "job_profile_ref",
    "preset_profile",
    "restore_preset_tuning",
    "set_background_profiles",
    "unique_profile_id",
]
