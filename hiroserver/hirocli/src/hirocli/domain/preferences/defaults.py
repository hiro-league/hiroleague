"""Preference building blocks — the field-metadata helper, value types, and built-in defaults.

Split out of ``models.py`` so the section schema models read cleanly. This module sits BELOW the
models in the dependency graph (the default factories build the profile classes, which use
``pref_field``), so it must never import from ``.models``. Re-exported by the package ``__init__``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Literal, TypeVar

from hiro_memory.knowledge.settings import (
    DEFAULT_KNOWLEDGE_ANSWERING_PROMPT,
    DEFAULT_KNOWLEDGE_REWRITE_PROMPT,
)
from pydantic import BaseModel, Field

from ..prompts import load_prompt


# Admin-UI preference field metadata.
#
# Every preference field can carry metadata in pydantic's ``json_schema_extra`` that the admin UI +
# save layer read (see ``preferences_schema._META_KEYS``): which model kind a model-id field selects,
# whether it's an "advanced" (hidden-by-default) knob, a UI slider ``step``, and the save-policy flags
# (``preferencesSaveSkip`` / ``writeWhole`` / ``readOnly``). ``pref_field`` centralizes those so each
# call site declares intent by NAME (``model_kind=…`` / ``advanced=True`` / ``step=…``) instead of
# hand-writing the dict — a new model-id field can't silently forget its ``model_kind``. Any other
# keyword (default, title, description, ge, le, max_length, default_factory, …) is forwarded straight
# to ``Field``. Output is identical to the inline dict (schema gen copies keys in a fixed order).
ModelKind = Literal["chat", "stt", "tts", "rerank", "embedding", "decision"]


def pref_field(
    *,
    model_kind: ModelKind | None = None,
    advanced: bool = False,
    step: float | None = None,
    save_skip: bool = False,
    write_whole: bool = False,
    read_only: bool = False,
    ai_profile_ref: bool = False,
    voice_profile_ref: bool = False,
    embedding_profile_ref: bool = False,
    rerank_profile_ref: bool = False,
    decision_profile_ref: bool = False,
    listen_profile_ref: bool = False,
    **field_kwargs: Any,
) -> Any:
    """``Field(...)`` for a preference with the admin-UI ``json_schema_extra`` metadata named.

    Phase 7b step 5 (tuning profiles → AI profiles): ``ai_profile_ref=True`` marks a field whose value
    is an ``ai.profiles`` id (one of Hiro's jobs, see ``jobs.JOB_PRESETS``) and ``voice_profile_ref=True``
    one whose value is a ``voice.profiles`` id; ``embedding_profile_ref`` / ``rerank_profile_ref`` one whose
    value is an ``embedding.profiles`` / ``rerank.profiles`` id (Hiro's searching uses), and ``decision_profile_ref``
    one whose value is a ``decision.profiles`` id (the feeling picker), ``listen_profile_ref`` one whose value is a
    ``listen.profiles`` id (hearing voice messages). The root validator finds them by the marker
    (``iter_profile_refs``) and checks the profile exists, and the markers ARE copied into the admin
    field map (``preferences_schema._META_KEYS``) so the admin renders a profile picker for them.
    """
    extra: dict[str, Any] = {}
    if model_kind is not None:
        extra["model_kind"] = model_kind
    if advanced:
        extra["advanced"] = True
    if step is not None:
        extra["step"] = step
    if save_skip:
        extra["preferencesSaveSkip"] = True
    if write_whole:
        extra["writeWhole"] = True
    if read_only:
        extra["readOnly"] = True
    if ai_profile_ref:
        extra["ai_profile_ref"] = True
    if voice_profile_ref:
        extra["voice_profile_ref"] = True
    if embedding_profile_ref:
        extra["embedding_profile_ref"] = True
    if rerank_profile_ref:
        extra["rerank_profile_ref"] = True
    if decision_profile_ref:
        extra["decision_profile_ref"] = True
    if listen_profile_ref:
        extra["listen_profile_ref"] = True
    return Field(json_schema_extra=extra, **field_kwargs)


ProfileRefMarker = Literal[
    "ai_profile_ref", "voice_profile_ref", "embedding_profile_ref", "rerank_profile_ref", "decision_profile_ref",
    "listen_profile_ref",
]


def iter_profile_refs(
    model: BaseModel, marker: ProfileRefMarker, prefix: str = ""
) -> Iterator[tuple[str, str | None]]:
    """Yield ``(dotted_path, profile_id)`` for every field flagged ``marker`` via ``pref_field``,
    recursing into nested preference models (dict fields are not traversed)."""
    for name, field in type(model).model_fields.items():
        value = getattr(model, name)
        path = f"{prefix}.{name}" if prefix else name
        if isinstance(value, BaseModel):
            yield from iter_profile_refs(value, marker, path)
            continue
        extra = field.json_schema_extra
        if isinstance(extra, dict) and extra.get(marker):
            yield path, value


class PreferenceSection(BaseModel):
    """First-level preferences section metadata for admin presentation."""

    key: str
    label: str
    description: str = ""


PREFERENCE_SECTIONS: tuple[PreferenceSection, ...] = (
    PreferenceSection(
        key="llm",
        label="Models",
        description="Workspace model defaults and the AI profiles Hiro's own jobs use.",
    ),
    PreferenceSection(
        key="media",
        label="Media",
        description="Workspace input and output modality policy.",
    ),
    PreferenceSection(
        key="memory",
        label="Agent Memory",
        description="Long-term agent memory settings.",
    ),
    PreferenceSection(
        key="knowledge",
        label="Knowledge",
        description="Workspace-local RAG ingest, retrieval, and answering settings.",
    ),
    PreferenceSection(
        key="graph",
        label="Graph Engine",
        description="Shared Graphiti temporal-graph engine (models, embedder, search) used by knowledge and agent memory.",
    ),
    PreferenceSection(
        key="chat",
        label="Agent",
        description="How the character answers in chat — general instructions and citation behavior.",
    ),
)


# ---------------------------------------------------------------------------
# LLM selection (canonical catalog ids: ``openai:gpt-6.1-sol``)
# ---------------------------------------------------------------------------

ThinkingLevel = Literal["off", "minimal", "low", "medium", "high"]


class ModelTuning(BaseModel):
    """Provider-neutral runtime model tuning."""

    # step: float inputs in the admin UI read granularity from schema metadata (no hardcoded step).
    temperature: float = pref_field(step=0.1, default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1)
    thinking: ThinkingLevel | None = None
    # Context-window size for local providers (Ollama `num_ctx`). Ollama silently defaults to 2048
    # regardless of the model's real window, so long-context local models truncate unless this is
    # set. Left None = let the provider decide (do NOT auto-max to the catalog window — large
    # values allocate a huge KV cache and OOM local machines). Ignored by cloud providers.
    num_ctx: int | None = Field(default=None, ge=1)


# ---------------------------------------------------------------------------
# Every profile's daily limit (Ground B, phase 5)
# ---------------------------------------------------------------------------

# What a profile may spend a day (USD, the server's day) before the AI gate stops its calls. Every profile has one and
# it can't be removed: a limit nobody set stopped nothing. A profile the core, an app or a person makes starts at
# DAILY_LIMIT_DEFAULT, small enough that its owner sees it and raises it; the admin questions one above $20
# (``admin_frontend/src/lib/catalog/daily-limit.ts``). A plan tool's calls count at its plan's price
# (``models_ai.PlanPrice``), so every limit reads in real dollars.
DAILY_LIMIT_DEFAULT = 1.0

# The kinds of profile with a daily limit, and the calls of each its limit reads (``ai_calls.kind``).
PROFILE_CALL_KINDS: dict[str, tuple[str, ...]] = {
    "ai": ("question",),
    "voice": ("speech",),
    "embedding": ("embedding",),
    "rerank": ("rerank",),
    "decision": ("decision",),
    "image": ("image",),
    "listen": ("transcription",),
}
# The first transcription profile's id: speech to text's calls were counted under it before it had profiles.
LISTEN_PROFILE_ID = "listen"
LISTEN_LABEL = "Transcription"


def daily_limit_field() -> Any:
    """The ``max_cost_day`` field every kind of profile has (see above)."""
    return Field(default=DAILY_LIMIT_DEFAULT, gt=0, title="Daily limit (USD)",
                 description="USD a day; its calls stop until midnight once it is spent")


# ---------------------------------------------------------------------------
# Image generation profiles
# ---------------------------------------------------------------------------


class ImageProfile(BaseModel):
    """Named image-generation recipe: model + diffusion params + prompt scaffolding.

    The scaffolding fields (``style_prefix`` / ``style_suffix``) wrap the caller's prompt
    so a profile is a reusable *recipe*, not just numbers — the image analog of a voice
    profile's style. ``size`` is a hint; fixed-resolution providers (flux-1-schnell:
    1024x1024) ignore it. Hard limits (max steps, prompt length) live in the catalog and
    are clamped by the provider implementation.
    """

    label: str = Field(default="", min_length=1)
    locked: bool = False
    # Canonical catalog id (``cloudflare:flux-1-schnell``); None → llm.default_image_gen.
    model: str | None = None
    steps: int = Field(default=4, ge=1, le=8)
    # "WIDTHxHEIGHT" hint — providers may ignore (flux-1-schnell is fixed 1024x1024).
    size: str | None = None
    style_prefix: str = ""
    style_suffix: str = ""
    # None = random seed per call; pin for reproducibility experiments.
    seed: int | None = None
    max_cost_day: float = daily_limit_field()


DEFAULT_IMAGE_PLAYGROUND_PROFILE_ID = "image_playground"


def default_image_profiles() -> dict[str, ImageProfile]:
    return {
        DEFAULT_IMAGE_PLAYGROUND_PROFILE_ID: ImageProfile(
            label="Playground",
            locked=True,
            # No scaffolding — the Image Lab default is a transparent pass-through so the
            # user sees exactly what their prompt produces before promoting a recipe.
            steps=4,
        ),
    }


# The knowledge base's default rewrite and answering prompts are the knowledge engine's
# (``hiro_memory.knowledge.settings``, imported above): its nodes fall back to them when a stored prompt is blank.


# System prompt for the chat's agentic memory-retrieval loop (agentic-memory-retrieval-design §5.3).
# History-aware (recent turns are fed in) and abstain-allowed (may skip searching when the message
# needs no memory); its final turn is a GROUNDING NOTE for the persona, not a user-facing reply. The
# locked ``chat`` profile of ``memory.retrieval.prompts`` carries it; blank profile text falls back here.
DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT = load_prompt("memory_chat_retrieval_agent")


# Dotted preference path → built-in default text for every editable system prompt. Exposed in the
# admin /preferences payload so the UI can offer "Restore default" on prompt editors: once a prompt
# is saved as "" the pydantic default never re-applies (defaults only fill ABSENT JSON keys), so the
# engine silently falls back at runtime while the admin UI shows blank with no way to recover the
# default text. Keep in sync with the prompt fields on the models below (guarded by a domain test).
# A prompt LIBRARY (``memory.retrieval.prompts``) isn't here: its locked built-in profile carries
# the default text and doubles as the UI's "Restore default" source.
PROMPT_DEFAULTS: dict[str, str] = {
    "knowledge.answering.prompt": DEFAULT_KNOWLEDGE_ANSWERING_PROMPT,
    "knowledge.rewrite.prompt": DEFAULT_KNOWLEDGE_REWRITE_PROMPT,
}
# ``chat.instructions`` is registered with PROMPT_DEFAULTS after its default constant is defined
# below (DEFAULT_CHAT_INSTRUCTIONS) — see the registration just under that definition.


# General chat-answering instructions injected (in the current user turn) ahead of the question.
# Authored as Markdown in the Admin → Preferences → Agent editor; sent to the model as text.
# Not knowledge-specific — these are how the character should answer, regardless of retrieval.
DEFAULT_CHAT_INSTRUCTIONS = load_prompt("chat_instructions")

# Registered here (not in the PROMPT_DEFAULTS literal above) because the constant is defined only
# now. Exposes the built-in chat instructions to the admin prompt-editor "Restore default" button
# and lets a value equal to the default prune from preferences.json like the other prompt defaults.
PROMPT_DEFAULTS["chat.instructions"] = DEFAULT_CHAT_INSTRUCTIONS

# Hiro's manners (``chat.manners``): one text, which a reply's instructions and a wake's each hold a place for
# (``{manners}``), so both read the same words.
DEFAULT_MANNERS_PROMPT = load_prompt("manners")
PROMPT_DEFAULTS["chat.manners"] = DEFAULT_MANNERS_PROMPT


# Chat conversation-memory extraction guidance (``memory.extraction.instructions``). The
# ``{user}`` / ``{character}`` placeholders are filled with the real speaker names at ingest so the
# extractor knows which labelled speaker is the human vs the assistant. Registered in
# PROMPT_DEFAULTS so the admin prompt-editor "Restore default" restores THIS text (not blank) and a
# value equal to the default prunes from preferences.json like the other prompt defaults.
DEFAULT_MEMORY_EXTRACTION_INSTRUCTIONS = (
    'This text is a chat transcript. In it, "{user}" is the human user and "{character}" is the AI '
    "assistant/character; each line is prefixed with its speaker and timestamp. Extract facts ONLY "
    "about {user}, and only as {user} stated or explicitly confirmed them. Treat {character}'s lines "
    "purely as context for resolving what {user} refers to — never record a fact asserted by "
    "{character} that {user} did not state or confirm."
)
PROMPT_DEFAULTS["memory.extraction.instructions"] = DEFAULT_MEMORY_EXTRACTION_INSTRUCTIONS

# The reminder agent's instructions (Hiro Row 1 - Mind A), in three parts so each call sends only its case's: the
# shared part (``reminders.agent_prompt``: who it is and how it writes a reminder), then the note's
# (``reminders.note_prompt``: add or change) or the next look's (``reminders.look_prompt``). Registered here for
# "Restore default" and pruning.
DEFAULT_REMINDER_AGENT_PROMPT = load_prompt("reminder_agent")
DEFAULT_REMINDER_NOTE_PROMPT = load_prompt("reminder_note")
DEFAULT_REMINDER_LOOK_PROMPT = load_prompt("reminder_look")
PROMPT_DEFAULTS["reminders.agent_prompt"] = DEFAULT_REMINDER_AGENT_PROMPT
PROMPT_DEFAULTS["reminders.note_prompt"] = DEFAULT_REMINDER_NOTE_PROMPT
PROMPT_DEFAULTS["reminders.look_prompt"] = DEFAULT_REMINDER_LOOK_PROMPT

# Memory extraction's instructions (Hiro Row 1 - Mind B, ``memory.person.prompt``): how it keeps what Hiro knows about
# a person and what is on their mind, from their conversations. Registered here for "Restore default" and pruning.
DEFAULT_PERSON_MEMORY_PROMPT = load_prompt("memory_extraction")
PROMPT_DEFAULTS["memory.person.prompt"] = DEFAULT_PERSON_MEMORY_PROMPT

# The initiation turn's instruction (Hiro Row 1 - Mind B, ``initiation.prompt``): how Hiro decides whether to start a
# conversation when it wakes for a person, and what it writes. Registered here for "Restore default" and pruning.
DEFAULT_INITIATION_PROMPT = load_prompt("initiation")
PROMPT_DEFAULTS["initiation.prompt"] = DEFAULT_INITIATION_PROMPT


class PromptProfile(BaseModel):
    """One named prompt in a prompt library (``memory.retrieval.prompts``). A ``locked`` profile is
    code-owned (re-seeded from its constant on every load); the owner adds their own beside it."""

    label: str = Field(default="", min_length=1)
    locked: bool = False
    prompt: str = ""


# The locked chat retrieval-agent profile: ``memory.retrieval.prompts`` always holds it, and an
# unknown or blank ``memory.retrieval.active_prompt_id`` falls back to it.
DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID = "chat"


def default_chat_retrieval_prompts() -> dict[str, PromptProfile]:
    return {
        DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID: PromptProfile(
            label="Chat (history-aware, abstain-allowed)",
            locked=True,
            prompt=DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT,
        ),
    }


_ProfileT = TypeVar("_ProfileT", bound=BaseModel)


def reseed_locked_profiles(
    current: dict[str, _ProfileT], defaults: dict[str, _ProfileT]
) -> dict[str, _ProfileT]:
    """Re-seed code-owned (``locked``) profiles from ``defaults`` so edits to the BUILT-IN defaults
    reach EXISTING workspaces, not only fresh ones.

    Locked profiles can't be edited in the UI, so their content is owned by code — but the library
    dict is persisted in ``preferences.json`` and the field's ``default_factory`` only fills ABSENT
    keys, so a stored copy silently drifts from the constant after a code edit (the stale-default
    defect). This overwrites every locked default id with its live content while leaving
    user-created (non-locked) profiles untouched. Idempotent — a no-op when the persisted text
    already equals code, so it costs nothing on an up-to-date workspace."""
    merged = dict(current)
    for pid, profile in defaults.items():
        if getattr(profile, "locked", False):
            merged[pid] = profile
    return merged


def seed_default_profiles(current: dict[str, _ProfileT], defaults: dict[str, _ProfileT]) -> None:
    """Ensure every default profile is present and ``locked`` in ``current``, in-place.

    A missing default is added outright; an existing one is re-marked locked (it's code-owned) and
    gets the default label only when its own is blank — user-tuned values on a stored copy are left
    intact. Used by the image-profile validator (the seeding step, before the reference check)."""
    for profile_id, default_profile in defaults.items():
        existing = current.get(profile_id)
        if existing is None:
            current[profile_id] = default_profile
        else:
            existing.locked = True
            if not existing.label.strip():
                existing.label = default_profile.label
