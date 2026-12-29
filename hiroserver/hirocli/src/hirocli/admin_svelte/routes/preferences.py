"""Workspace preferences routes."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.admin_svelte.schemas import PreferencesPatchRequest
from hirocli.domain.features import owner_off
from hirocli.domain.preferences import (
    PREFERENCE_SECTIONS,
    PROMPT_DEFAULTS,
)
from hirocli.domain.preferences.models_llm import VoiceHintsPreferences
from hirocli.domain.preferences.computed_fields import COMPUTED_PREFERENCE_FIELDS
from hirocli.domain.preferences_schema import workspace_preferences_schema_payload
from hirocli.domain.workspace import resolve_workspace
from hirocli.runtime.preferences_runtime import (
    PreferencePathError,
    WorkspacePreferencesRuntime,
)

preferences_router = APIRouter()

logger = logging.getLogger(__name__)


def _preferences_runtime(request: Request, workspace_id: str | None) -> WorkspacePreferencesRuntime:
    if not workspace_id:
        raise PreferencePathError("No workspace selected.")
    entry, _ = resolve_workspace(workspace_id)
    workspace_path = Path(entry.path)
    ctx = getattr(request.app.state, "ctx", None)
    runtime = getattr(ctx, "preferences", None) if ctx is not None else None
    ctx_workspace_path = getattr(ctx, "workspace_path", None) if ctx is not None else None
    if (
        runtime is not None
        and ctx_workspace_path is not None
        and Path(ctx_workspace_path).resolve() == workspace_path.resolve()
    ):
        return runtime
    return WorkspacePreferencesRuntime(workspace_path)


def _set_payload_path(payload: dict[str, Any], path: str, value: Any) -> None:
    """Set a dotted path in the GET payload, creating intermediate dicts as needed."""
    parts = path.split(".")
    node = payload
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _prefs_payload(
    runtime: WorkspacePreferencesRuntime,
    *,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    prefs = runtime.current
    payload = prefs.model_dump(mode="json")
    # Enrich with the computed read-only fields (single source — see preferences/computed_fields.py).
    for field in COMPUTED_PREFERENCE_FIELDS:
        _set_payload_path(
            payload, field.path, field.compute(prefs, runtime._workspace_path, workspace_id)
        )
    return payload


def _sections_payload() -> list[dict[str, Any]]:
    return [section.model_dump(mode="json") for section in PREFERENCE_SECTIONS]


@preferences_router.get("/preferences/schema")
async def get_preferences_schema() -> Any:
    """Static field metadata for the admin preferences UI (bounds, defaults, hints)."""
    try:
        return workspace_preferences_schema_payload()
    except Exception as exc:
        logger.warning("Preferences schema build failed: %s", exc, exc_info=True)
        return api_failure(str(exc))


class HiroToolView(BaseModel):
    """One of Hiro's tools, for its switch in Settings (Skills and tools) and the chat window's "Tools off" box."""

    name: str
    label: str
    help: str
    # "always": used with agent tools on or off; "with_tools": only while the main tools switch is on
    available: str
    # Not switched off in the saved settings (chat.tools_off); for a tool that follows a feature, the feature is on
    on: bool
    # The feature whose switch it follows (Settings → Features), "" when it has its own switch
    follows: str = ""
    # Part of how Hiro works: always on, with no switch
    built_in: bool = False


def _follows(tool: Any) -> str:
    """The feature the owner switches as a whole that this tool belongs to (its right's feature), or ""."""
    from hirocli.domain.features import FEATURES

    right = type(tool).right
    spec = FEATURES.get(right.feature) if right is not None else None
    return spec.id if spec is not None and spec.owner_switch else ""


def hiro_tool_views(tools_off: list[str], features_off: frozenset[str] = frozenset()) -> list[HiroToolView]:
    """Hiro's tools, in name order: the commands available to Hiro, each with whether the saved settings keep it on.
    A tool of a feature the owner switches as a whole (reminders) has no switch of its own: it is on with the feature.
    A built-in one is always on."""
    from hirocli.tools import all_tools

    off = set(tools_off)
    views = []
    for t in sorted(all_tools(), key=lambda t: t.name):
        if type(t).available_to_hiro == "never":
            continue
        follows = _follows(t)
        built_in = type(t).built_in
        on = follows not in features_off if follows else built_in or t.name not in off
        views.append(HiroToolView(name=t.name, label=t.shown_as or t.name, help=t.shown_help,
                                  available=type(t).available_to_hiro, on=on, follows=follows,
                                  built_in=built_in))
    return views


@preferences_router.get("/preferences/hiro-tools", response_model=list[HiroToolView])
async def get_hiro_tools(request: Request, workspace_id: WorkspaceIdDep) -> Any:
    """Hiro's tools for their switches. Each switch saves to ``chat.tools_off``."""
    try:
        runtime = _preferences_runtime(request, workspace_id)
        prefs = runtime.current
        return hiro_tool_views(list(prefs.chat.tools_off), owner_off(prefs.features.off))
    except PreferencePathError as exc:
        return api_failure(str(exc))


class HiroSkillView(BaseModel):
    """One of Hiro's skills, for its switch in Settings (Skills and tools), and to read it."""

    id: str
    name: str
    # When it applies, and its text: what Hiro reads
    when: str
    text: str
    # Not switched off in the saved settings (chat.skills_off)
    on: bool


@preferences_router.get("/preferences/hiro-skills", response_model=list[HiroSkillView])
async def get_hiro_skills(request: Request, workspace_id: WorkspaceIdDep) -> Any:
    """Hiro's skills for their switches, the ones switched off too. Each switch saves to ``chat.skills_off``."""
    from hirocli.services.skills import registry

    try:
        runtime = _preferences_runtime(request, workspace_id)
        off = set(runtime.current.chat.skills_off)
        skills = await run_in_threadpool(registry.load, runtime._workspace_path)
        return [HiroSkillView(id=s.id, name=s.name, when=s.when, text=s.text, on=s.id not in off) for s in skills]
    except PreferencePathError as exc:
        return api_failure(str(exc))


class SpeechLanguage(BaseModel):
    code: str
    name: str


class VoiceHintChoices(BaseModel):
    """What the voice hints are picked from: the names Hiro knows (the ones taken out too)."""

    names: list[str]


class VoiceHintsDraft(VoiceHintsPreferences):
    """The hints as the page holds them, saved or not, with the picked transcription profile's model and languages."""

    model: str | None = None
    languages: list[str] = Field(default_factory=list, max_length=20)


class SentField(BaseModel):
    name: str
    value: list[str] | str


class VoiceHintsSent(BaseModel):
    """What the model gets with a voice message, beside the audio."""

    model: str  # its name, "" = no model is picked
    fields: list[SentField]
    not_sent: list[str]  # what this model can't take, in words


@preferences_router.get("/preferences/speech-languages", response_model=list[SpeechLanguage])
async def get_speech_languages() -> list[SpeechLanguage]:
    """Every language a transcription profile can expect."""
    from hirocli.services.stt.languages import LANGUAGES

    return [SpeechLanguage(code=x.code, name=x.name) for x in LANGUAGES]


@preferences_router.get("/preferences/voice-hints", response_model=VoiceHintChoices)
async def get_voice_hint_choices(request: Request, workspace_id: WorkspaceIdDep) -> Any:
    from hirocli.services.stt.hints import known_names

    try:
        workspace_path = _preferences_runtime(request, workspace_id)._workspace_path
        names = await run_in_threadpool(known_names, workspace_path)
        return VoiceHintChoices(names=names)
    except PreferencePathError as exc:
        return api_failure(str(exc))


@preferences_router.post("/preferences/voice-hints/sent", response_model=VoiceHintsSent)
async def voice_hints_sent(body: VoiceHintsDraft, request: Request, workspace_id: WorkspaceIdDep) -> Any:
    """What would be sent with these hints, from the same function the transcription uses. It sends and saves nothing."""
    from hirocli.domain.model_catalog import get_model_catalog
    from hirocli.services.stt import provider_class
    from hirocli.services.stt.hints import gather, known_names

    try:
        workspace_path = _preferences_runtime(request, workspace_id)._workspace_path
        spec = get_model_catalog().get_model(body.model) if body.model else None
        speaks = provider_class(spec.id) if spec is not None and spec.supports_kind("stt") else None
        if spec is None or speaks is None:
            return VoiceHintsSent(model="", fields=[], not_sent=[])
        names = await run_in_threadpool(known_names, workspace_path)
        provider, model = speaks
        sent = provider.hint_fields(model, gather(body, body.languages, names))
        return VoiceHintsSent(model=spec.display_name, not_sent=list(sent.not_sent),
                              fields=[SentField(name=k, value=v) for k, v in sent.fields.items()])
    except PreferencePathError as exc:
        return api_failure(str(exc))


@preferences_router.get("/preferences")
async def get_preferences(
    request: Request,
    workspace_id: WorkspaceIdDep,
) -> Any:
    try:
        runtime = _preferences_runtime(request, workspace_id)
        # Reconcile the graph-embedder lock with LIVE graph data before reading it: backfills a
        # graph that was populated before the marker existed, and clears it after a full wipe.
        from hiro_memory.graph.graph_index_marker import sync_graph_indexed_marker

        await sync_graph_indexed_marker(runtime._workspace_path)
        return {
                "preferences": _prefs_payload(runtime, workspace_id=workspace_id),
                "sections": _sections_payload(),
                # Built-in default texts for the editable system prompts, so the UI can offer
                # "Restore default" (a cleared prompt persists "" and the pydantic default never
                # re-applies — the default text is otherwise unrecoverable from the admin UI).
                "prompt_defaults": dict(PROMPT_DEFAULTS),
            }
    except Exception as exc:
        logger.warning("Preferences load failed for workspace %s: %s", workspace_id, exc, exc_info=True)
        return api_failure(str(exc))


@preferences_router.patch("/preferences")
async def patch_preferences(
    body: PreferencesPatchRequest,
    request: Request,
    workspace_id: WorkspaceIdDep,
) -> Any:
    # Human-first breadcrumb: prefs edits change runtime behavior, so log who changed which paths on
    # every PATCH. Computed before the try so the failure branches can report the attempted paths too.
    changed = sorted(str(path).strip() for path in body.edits)
    try:
        runtime = _preferences_runtime(request, workspace_id)
        runtime.update_many(body.edits)
        # Keep the graph-embedder lock in sync with live data for the returned payload.
        from hiro_memory.graph.graph_index_marker import sync_graph_indexed_marker

        await sync_graph_indexed_marker(runtime._workspace_path)
        logger.info(
            "✅ Preferences updated — %s · %s",
            workspace_id or "?",
            ", ".join(changed) if changed else "(none)",
            extra={"changed": changed, "workspace_id": workspace_id},
        )
        return {
                "changed": changed,
                "preferences": _prefs_payload(runtime, workspace_id=workspace_id),
                "sections": _sections_payload(),
                # Same map as GET — the controller refreshes its state from the PATCH response.
                "prompt_defaults": dict(PROMPT_DEFAULTS),
            }
    except (PreferencePathError, ValidationError) as exc:
        # Expected user-facing rejections (unknown path / failed bounds) — WARNING, not a stack trace.
        logger.warning(
            "⚠️ Preferences update rejected — %s · %s",
            workspace_id or "?",
            ", ".join(changed) if changed else "(none)",
            extra={"error": str(exc), "changed": changed, "workspace_id": workspace_id},
        )
        return api_failure(str(exc))
    except Exception as exc:
        # Unexpected failure — log with traceback instead of swallowing it silently.
        logger.exception("❌ Preferences update failed — %s", workspace_id or "?")
        return api_failure(str(exc))
