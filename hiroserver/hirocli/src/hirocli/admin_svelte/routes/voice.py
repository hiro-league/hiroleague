"""Voice routes (Phase 7b) — the Catalog's Voice profiles tab over the voice tools (tools/voice.py).

Profiles are created, changed and deleted through the preferences API (``voice.profiles.<id>``, like
``ai.profiles``); these routes read them, list a provider's voices, design / add / delete our own at Google, Try a
profile, manage ``voice.uses`` and read the clip cache. ``/voice/sounds`` gives the sounds of words for Hiro's mouth
on the chat (Hiro Row 1 - Body, phase 3). Audio comes back as OGG: a voice's sample, and a
Try it take (to play or download); a take can also be sent to a family member as a WhatsApp voice note.
"""

from __future__ import annotations

import base64
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Request, Response
from hiro_commons.log import Logger
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from hirocli.admin_svelte.deps import WorkspaceIdDep
from hirocli.admin_svelte.result_payload import api_failure
from hirocli.admin_svelte.routes.ai import _ok, _workspace_path
from hirocli.domain.people import get_person
from hirocli.domain.workspace import WorkspaceError
from hirocli.runtime.preferences_runtime import PreferencePathError
from hirocli.services.voice import VoiceError, kept, sample
from hirocli.services.voice.sounds import SoundsError
from hirocli.tools.voice import (
    VoiceAddTool,
    VoiceCatalogTool,
    VoiceClipAddTool,
    VoiceClipCacheTool,
    VoiceClipDeleteTool,
    VoiceDeleteTool,
    VoiceDesignTool,
    VoiceProfilesListTool,
    VoiceSoundsTool,
    VoiceTryTool,
    VoiceUsesListTool,
    VoiceUsesSetTool,
    VoiceVoicesTool,
)

log = Logger.get("ADMIN.VOICE")

voice_router = APIRouter()


class VoiceDesignBody(BaseModel):
    name: str
    description: str
    language: str | None = None
    gender: str | None = None


class VoiceSoundsBody(BaseModel):
    words: list[str] = Field(max_length=400)


class VoiceSoundsAnswer(BaseModel):
    sounds: list[str]


class VoiceIdBody(BaseModel):
    voice_id: str


class VoiceClipBody(BaseModel):
    name: str = Field(max_length=200)
    words: str = Field(default="", max_length=4000)
    clip_b64: str = Field(max_length=14_000_000)  # a sound file of about 10 MB


class VoiceDone(BaseModel):
    voice_id: str
    done: bool


class VoiceTryBody(BaseModel):
    text: str
    profile_id: str | None = None
    draft: dict[str, Any] | None = None  # a profile not saved yet (voice profile fields)


class VoiceUseBody(BaseModel):
    profile_id: str | None = None


class ClipSendBody(BaseModel):
    person_id: str


def _failure(exc: Exception) -> Any:
    message = exc.message if isinstance(exc, VoiceError) else str(exc)
    return api_failure(message)


_ERRORS = (VoiceError, WorkspaceError, ValueError, OSError)


@voice_router.get("/voice/profiles")
async def voice_profiles(workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await VoiceProfilesListTool().execute_async(workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.get("/voice/catalog")
async def voice_catalog(workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await run_in_threadpool(VoiceCatalogTool().execute, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.get("/voice/voices")
async def voice_voices(
    workspace_id: WorkspaceIdDep,
    provider: str = "google",
    source: str | None = None,
    language: str | None = None,
    gender: str | None = None,
    q: str | None = None,
    limit: int = 60,
    refresh: bool = False,
) -> Any:
    try:
        result = await VoiceVoicesTool().execute_async(
            provider=provider, source=source, language=language, gender=gender, q=q, limit=limit, refresh=refresh,
            workspace=workspace_id,
        )
        return _ok(asdict(result))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.get("/voice/voices/{voice_id}/sample")
async def voice_sample(voice_id: str, workspace_id: WorkspaceIdDep, provider: str = "google") -> Response:
    path = _workspace_path(workspace_id)
    if path is None:
        return Response(status_code=404)
    try:
        ogg, _paid = await sample(path, voice_id, provider)
    except VoiceError as exc:
        return Response(exc.message, status_code=exc.status, media_type="text/plain")
    # A sample just paid for (``paid``) is counted by the AI gate where it is spoken (engine.sample).
    return Response(ogg, media_type="audio/ogg", headers={"Cache-Control": "private, max-age=86400"})


@voice_router.post("/voice/voices")
async def voice_design(body: VoiceDesignBody, workspace_id: WorkspaceIdDep) -> Any:
    try:
        result = await VoiceDesignTool().execute_async(
            name=body.name, description=body.description, language=body.language, gender=body.gender,
            workspace=workspace_id,
        )
        return _ok(asdict(result))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.post("/voice/voices/add")
async def voice_add(body: VoiceIdBody, workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await VoiceAddTool().execute_async(voice_id=body.voice_id, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.delete("/voice/voices/{voice_id}")
async def voice_delete(voice_id: str, workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await VoiceDeleteTool().execute_async(voice_id=voice_id, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.post("/voice/saved-clips", response_model=VoiceDone)
async def voice_clip_add(body: VoiceClipBody, workspace_id: WorkspaceIdDep) -> Any:
    """Keep a clip as a voice for the home's own speech server."""
    try:
        return _ok(asdict(await run_in_threadpool(
            VoiceClipAddTool().execute, name=body.name, words=body.words, clip_b64=body.clip_b64, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.delete("/voice/saved-clips/{voice_id}", response_model=VoiceDone)
async def voice_clip_delete(voice_id: str, workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await run_in_threadpool(VoiceClipDeleteTool().execute, voice_id=voice_id, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.post("/voice/try")
async def voice_try(body: VoiceTryBody, workspace_id: WorkspaceIdDep) -> Any:
    try:
        result = await VoiceTryTool().execute_async(
            text=body.text, profile_id=body.profile_id, draft=body.draft, workspace=workspace_id
        )
        return _ok(asdict(result))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.get("/voice/clips/{clip_id}.ogg")
async def voice_clip(clip_id: str, download: bool = False) -> Response:
    clip = kept(clip_id)
    if clip is None:
        return Response("This take is gone (only the last 30 are kept).", status_code=404, media_type="text/plain")
    headers = {"Cache-Control": "private, max-age=3600"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="hiro-voice-{clip_id[:8]}.ogg"'
    return Response(clip.ogg, media_type="audio/ogg", headers=headers)


@voice_router.post("/voice/clips/{clip_id}/send")
async def voice_clip_send(
    clip_id: str, body: ClipSendBody, request: Request, workspace_id: WorkspaceIdDep
) -> Any:
    """Send a Try it take to a family member as a WhatsApp voice note (through the core's WhatsApp)."""
    path = _workspace_path(workspace_id)
    clip = kept(clip_id)
    if path is None or clip is None:
        return api_failure("This take is gone (only the last 30 are kept).")
    person = await run_in_threadpool(get_person, path, body.person_id)
    if person is None or not person.whatsapp:
        return api_failure("That person has no WhatsApp number in the family list.")
    ctx = getattr(request.app.state, "ctx", None)
    if ctx is None or getattr(ctx, "extension_manager", None) is None:
        return api_failure("WhatsApp isn't running in HiroLeague.")
    from ...runtime.speak import VOICE_TRY, Saying, speak

    # Through the one way to speak (Ground B, phase 8): kept in their conversation as the owner's voice try
    media = {
        "voice_b64": base64.b64encode(clip.ogg).decode("ascii"),
        "voice_seconds": clip.seconds,
        "waveform_b64": base64.b64encode(clip.waveform).decode("ascii"),
    }
    spoken = await speak(ctx, Saying(kind=VOICE_TRY.name, for_person=person.person_id, media=media))
    if not spoken.sent:
        log.warning(f"⚠️ Voice note not sent — {person.name}", error=spoken.error)
        return api_failure(f"Not sent: {spoken.error or 'WhatsApp could not send it'}")
    log.info(f"⬆️ Voice note sent — {person.name} · Try it take", seconds=round(clip.seconds, 1))
    return _ok({"sent": True, "name": person.name})


@voice_router.get("/voice/uses")
async def voice_uses(workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await run_in_threadpool(VoiceUsesListTool().execute, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.put("/voice/uses/{key}")
async def voice_use_set(key: str, body: VoiceUseBody, workspace_id: WorkspaceIdDep) -> Any:
    try:
        result = await run_in_threadpool(
            VoiceUsesSetTool().execute, key=key, profile_id=body.profile_id, workspace=workspace_id
        )
        return _ok(asdict(result))
    except (*_ERRORS, PreferencePathError) as exc:
        return _failure(exc)


@voice_router.get("/voice/clip-cache")
async def voice_clip_cache(workspace_id: WorkspaceIdDep) -> Any:
    try:
        return _ok(asdict(await run_in_threadpool(VoiceClipCacheTool().execute, workspace=workspace_id)))
    except _ERRORS as exc:
        return _failure(exc)


@voice_router.post("/voice/sounds", response_model=VoiceSoundsAnswer)
async def voice_sounds(body: VoiceSoundsBody) -> Any:
    """Each word's sounds, for Hiro's mouth and the word lit in its subtitles. No AI, no cost."""
    try:
        result = await run_in_threadpool(VoiceSoundsTool().execute, words=body.words)
    except SoundsError as exc:
        # The face goes on without them, timing the words evenly: said once here, with the reason.
        log.warning("Voice: the sounds of words couldn't be read; the face times words evenly", error=str(exc.__cause__ or exc))
        return api_failure(str(exc), 503)
    return VoiceSoundsAnswer(sounds=result.sounds)
