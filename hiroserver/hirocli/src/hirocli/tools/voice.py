"""Voice tools (Phase 7b) — what the Catalog's Voice profiles tab, ``hiro voice …`` and HTTP call.

Voice profiles themselves are created, changed and deleted through the preferences API
(``voice.profiles``, like ``ai.profiles``); these tools read them, and work with voices:

- ``voice_profiles_list`` — the profiles, each with whether its provider still has its voice;
- ``voice_catalog`` — the speech models, each provider's prompt, the sound tags, the length limit, which keys are set;
- ``voice_voices`` — a provider's voices (studio, library, ours), filtered, with the languages and their counts;
- ``voice_design`` / ``voice_add`` / ``voice_delete`` — our own Gemini voices;
- ``voice_clip_add`` / ``voice_clip_delete`` — the clips a home server copies (``services/voice/saved_voices.py``);
- ``voice_try`` — Try it: speak a text with a saved profile or a draft (kept a while for the page);
- ``voice_uses_list`` / ``voice_uses_set`` — the voice uses extensions declare and their picks;
- ``voice_clip_cache`` — what the spoken-clip cache holds and saved;
- ``voice_sounds`` — the sounds of words (IPA), for the face's mouth (eSpeak NG, no AI).

Paid speech (Try it, designing, samples) is counted in AI usage under ``hiro``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from pydantic import ValidationError

from ..domain.preferences import VoiceProfile
from ..domain.workspace import resolve_workspace
from .base import Tool, ToolParam

log = Logger.get("TOOL.VOICE")

DRAFT_ID = "__draft__"
DESIGN_LANGUAGES = ("en-US", "en-GB", "ar-001", "ar-EG", "fr-FR", "es-ES", "de-DE")
VOICE_SOURCES = ("studio", "library", "mine")


def _workspace(workspace: str | None) -> tuple[str, Path]:
    entry, _ = resolve_workspace(workspace)
    return entry.id, Path(entry.path)


def _prefs(workspace_path: Path) -> Any:
    from ..runtime.preferences_runtime import preferences_runtime_for

    return preferences_runtime_for(workspace_path).current


def _write_prefs(workspace_path: Path, edits: dict[str, Any]) -> None:
    from ..runtime.preferences_runtime import preferences_runtime_for

    preferences_runtime_for(workspace_path).update_many(edits)


def _gemini_key(workspace_path: Path) -> str:
    from ..services.voice.engine import api_key

    return api_key(workspace_path, "google")


def _clip_out(clip: Any) -> dict[str, Any]:
    return {
        "id": clip.id,
        "seconds": round(clip.seconds, 2),
        "bytes": len(clip.ogg),
        "took_s": round(clip.took_s, 2),
        "cost_usd": clip.cost_usd,
        "cost_exact": clip.cost_exact,
    }


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class VoiceProfilesResult:
    profiles: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class VoiceCatalogResult:
    models: list[dict[str, Any]] = field(default_factory=list)
    common_tags: list[str] = field(default_factory=list)
    tag_groups: dict[str, list[str]] = field(default_factory=dict)
    max_chars: int = 0
    design_languages: list[str] = field(default_factory=list)
    providers: dict[str, dict[str, str]] = field(default_factory=dict)  # id → its name, the prompt a profile starts with


@dataclass
class VoiceVoicesResult:
    voices: list[dict[str, Any]] = field(default_factory=list)
    total: int = 0
    languages: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class VoiceDesignResult:
    voice: dict[str, Any] = field(default_factory=dict)
    clip: dict[str, Any] = field(default_factory=dict)


@dataclass
class VoiceDoneResult:
    voice_id: str = ""
    done: bool = True


@dataclass
class VoiceTryResult:
    clip: dict[str, Any] = field(default_factory=dict)


@dataclass
class VoiceUsesResult:
    extensions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class VoiceUseSetResult:
    key: str = ""
    profile_id: str | None = None


@dataclass
class VoiceClipCacheResult:
    clips: int = 0
    bytes: int = 0
    hits: int = 0
    saved_usd: float = 0.0
    since: str | None = None
    max_mb: int = 0


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


class VoiceProfilesListTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_profiles_list"
    description = "List the voice profiles: model, voice, style, what uses each, and whether its voice still exists"
    params = {"workspace": ToolParam(str, "Workspace name (default: registry default)", required=False)}

    def execute(self, workspace: str | None = None) -> VoiceProfilesResult:
        return asyncio.run(self.execute_async(workspace=workspace))

    async def execute_async(self, workspace: str | None = None) -> VoiceProfilesResult:
        from ..services.voice import line

        _wid, path = _workspace(workspace)
        prefs = await asyncio.to_thread(_prefs, path)
        speakers = sorted({p.provider for p in prefs.voice.profiles.values()})
        known = dict(zip(speakers, await asyncio.gather(*(_voice_ids(path, pid) for pid in speakers)), strict=True))
        used_by: dict[str, list[str]] = {}
        for key, pid in prefs.voice.uses.items():
            if pid:
                used_by.setdefault(pid, []).append(key)
        rows = []
        for pid, p in prefs.voice.profiles.items():
            there = known[p.provider]
            voice_ok = None if there is None else p.voice.lower() in there
            rows.append(
                {"id": pid, **p.model_dump(), "provider": p.provider, "line": line(p), "voice_ok": voice_ok,
                 "used_by": used_by.get(pid, [])}
            )
        return VoiceProfilesResult(profiles=rows)


async def _voice_ids(path: Path, provider: str) -> set[str] | None:
    """The ids of the voices ``provider`` has, in small letters; None when it can't say."""
    from ..services.voice import VoiceError
    from ..services.voice.engine import reach
    from ..services.voice.providers import PROVIDERS, name_of

    try:
        return {v["id"].lower() for v in await PROVIDERS[provider].voices(reach(path, provider), False)}
    except VoiceError as exc:  # the list shows without the check
        log.warning(f"⚠️ Voice profiles — {name_of(provider)}'s voices unreadable; not checked", error=exc.message)
        return None


class VoiceCatalogTool(Tool):
    surfaces = frozenset({"http"})
    name = "voice_catalog"
    description = "What a voice profile can use: the speech models (with whether their key is set), sound tags"
    params = {"workspace": ToolParam(str, "Workspace name (default: registry default)", required=False)}

    def execute(self, workspace: str | None = None) -> VoiceCatalogResult:
        from ..domain.credential_store import CredentialStore
        from ..domain.model_catalog import get_model_catalog
        from ..domain.preferences import VOICE_PROMPTS
        from ..services.voice.kit import COMMON_TAGS, MAX_CHARS, TAG_GROUPS
        from ..services.voice.providers import name_of

        wid, path = _workspace(workspace)
        store = CredentialStore(path, wid)
        models = []
        for m in get_model_catalog().list_models(model_kind="tts"):
            provider = m.id.partition(":")[0]
            if provider in VOICE_PROMPTS:
                models.append(
                    {"id": m.id, "provider": provider, "name": m.display_name or m.id, "key_set": store.is_configured(provider)}
                )
        return VoiceCatalogResult(
            models=models,
            common_tags=list(COMMON_TAGS),
            tag_groups={k: list(v) for k, v in TAG_GROUPS.items()},
            max_chars=MAX_CHARS,
            design_languages=list(DESIGN_LANGUAGES),
            providers={pid: {"name": name_of(pid), "prompt": prompt} for pid, prompt in VOICE_PROMPTS.items()},
        )


class VoiceVoicesTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_voices"
    description = (
        "A provider's voices: its own (studio), its library's or ours, filtered by language, gender and words"
    )
    params = {
        "provider": ToolParam(str, "google, elevenlabs or audio_cpp (default: google)", required=False),
        "source": ToolParam(str, "studio, library or mine (default: all)", required=False),
        "language": ToolParam(str, "A language code, e.g. ar-EG (library)", required=False),
        "gender": ToolParam(str, "female or male", required=False),
        "q": ToolParam(str, "Words to look for (name, accent, persona, description, language)", required=False),
        "limit": ToolParam(int, "How many to return (default 60)", required=False),
        "refresh": ToolParam(bool, "Read the list from the provider again", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> VoiceVoicesResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(
        self,
        provider: str | None = None,
        source: str | None = None,
        language: str | None = None,
        gender: str | None = None,
        q: str | None = None,
        limit: int | None = None,
        refresh: bool = False,
        workspace: str | None = None,
    ) -> VoiceVoicesResult:
        from ..services.voice import VoiceError
        from ..services.voice.engine import reach
        from ..services.voice.providers import PROVIDERS

        _wid, path = _workspace(workspace)
        pid = provider or "google"
        if pid not in PROVIDERS:
            raise VoiceError(f"The core doesn't speak with {pid!r}: {', '.join(PROVIDERS)}.", 404)
        everything = await PROVIDERS[pid].voices(reach(path, pid), bool(refresh))
        pool = [v for v in everything if not source or v["source"] == source]
        langs = Counter(v["language"] for v in pool if v.get("language"))
        found = [v for v in pool if _matches(v, language, gender, q)]
        return VoiceVoicesResult(
            voices=found[: max(1, int(limit or 60))],
            total=len(found),
            languages=[{"code": code, "count": n} for code, n in sorted(langs.items())],
        )


def _matches(v: dict[str, Any], language: str | None, gender: str | None, q: str | None) -> bool:
    if language and (v.get("language") or "").lower() != language.lower():
        return False
    if gender and (v.get("gender") or "").lower() != gender.lower():
        return False
    if q:
        hay = " ".join(str(v.get(k) or "") for k in ("name", "id", "accent", "persona", "description", "language")).lower()
        return all(word in hay for word in q.lower().split())
    return True


class VoiceDesignTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_design"
    description = (
        "Design a Gemini voice from a description of who is speaking (about 2¢, about 30 s; Google keeps it a year). "
        "Answers the voice and a sample clip"
    )
    params = {
        "name": ToolParam(str, "The voice's name, e.g. Grandpa"),
        "description": ToolParam(str, "Who is speaking: age, gender, accent, what the voice sounds like"),
        "language": ToolParam(str, "A language code, e.g. ar-EG", required=False),
        "gender": ToolParam(str, "female or male", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> VoiceDesignResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(
        self,
        name: str,
        description: str,
        language: str | None = None,
        gender: str | None = None,
        workspace: str | None = None,
    ) -> VoiceDesignResult:
        from ..services.ai_ask.gate import Payer, record, spending
        from ..services.voice import VoiceError, gemini_speech
        from ..services.voice.engine import encode, keep, remember_sample
        from ..services.voice.kit import Speech

        _wid, path = _workspace(workspace)
        name, description = " ".join((name or "").split()), (description or "").strip()
        if not 1 <= len(name) <= 80:
            raise VoiceError("A voice needs a name of 1 to 80 characters.", 400)
        if not 10 <= len(description) <= 2000:
            raise VoiceError("Say who is speaking in 10 to 2,000 characters.", 400)
        if gender and gender not in ("female", "male"):
            raise VoiceError("gender must be female or male.", 400)
        started = time.monotonic()
        voice, (pcm, rate), cost = await gemini_speech.design(_gemini_key(path), name, description, language or None, gender or None)
        # Through the AI gate: counted (no voice profile yet, so no limit), the voice's name as its label.
        with spending(label=name):
            record(path, Payer("design_voice", ""), kind="speech", model_id=f"google:{gemini_speech.DESIGN_MODEL}",
                   billing="api", ms=int((time.monotonic() - started) * 1000), cost=cost)
        clip = keep(await encode(Speech(pcm, rate, len(pcm) / 2 / rate, cost, True)))
        remember_sample(path, voice["id"], clip.ogg)
        log.info(f"✅ Voice designed — {name}", voice_id=voice["id"], cost=cost)
        return VoiceDesignResult(voice=voice, clip=_clip_out(clip))


class VoiceAddTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_add"
    description = "Add a voice designed in Google AI Studio by its id (voice_…) to our voices"
    params = {
        "voice_id": ToolParam(str, "The voice id, voice_…"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> VoiceDoneResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, voice_id: str, workspace: str | None = None) -> VoiceDoneResult:
        from ..services.voice import VoiceError, gemini_speech

        _wid, path = _workspace(workspace)
        vid = (voice_id or "").strip()
        if not vid.startswith("voice_"):
            raise VoiceError("A designed voice's id starts with voice_.", 400)
        key = _gemini_key(path)
        await gemini_speech.voice(key, vid)  # VoiceError 404 when this account has no such voice
        await gemini_speech.voices(key, refresh=True)
        log.info("✅ Voice added from AI Studio", voice_id=vid)
        return VoiceDoneResult(voice_id=vid)


class VoiceDeleteTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_delete"
    description = "Delete one of our designed voices at Google (refused while a voice profile uses it). Can't be undone"
    params = {
        "voice_id": ToolParam(str, "The voice id, voice_…"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> VoiceDoneResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, voice_id: str, workspace: str | None = None) -> VoiceDoneResult:
        from ..services.voice import VoiceError, gemini_speech

        _wid, path = _workspace(workspace)
        vid = (voice_id or "").strip()
        if not vid.startswith("voice_"):
            raise VoiceError("Only our own designed voices (voice_…) can be deleted.", 400)
        await asyncio.to_thread(_refuse_used, path, vid)
        await gemini_speech.delete(_gemini_key(path), vid)
        log.info("✅ Voice deleted at Google", voice_id=vid)
        return VoiceDoneResult(voice_id=vid)


class VoiceClipAddTool(Tool):
    surfaces = frozenset({"http"})
    name = "voice_clip_add"
    description = "Keep a clip of someone speaking (3 to 30 s) as a voice for the home's own speech server to copy"
    params = {
        "name": ToolParam(str, "The voice's name"),
        "clip_b64": ToolParam(str, "The sound file (WAV, MP3...), base64"),
        "words": ToolParam(str, "The words the clip says, as they are said", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, name: str, clip_b64: str, words: str = "", workspace: str | None = None) -> VoiceDoneResult:
        from ..services.voice import VoiceError, saved_voices

        _wid, path = _workspace(workspace)
        try:
            clip = base64.b64decode(clip_b64, validate=True)
        except ValueError as exc:
            raise VoiceError("The clip didn't arrive whole: choose it again.", 400) from exc
        return VoiceDoneResult(voice_id=saved_voices.add(path, name, words or "", clip).id)


class VoiceClipDeleteTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_clip_delete"
    description = "Delete a saved voice clip (refused while a voice profile uses it). Can't be undone"
    params = {
        "voice_id": ToolParam(str, "The voice id, clip-…"),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, voice_id: str, workspace: str | None = None) -> VoiceDoneResult:
        from ..services.voice import saved_voices

        _wid, path = _workspace(workspace)
        vid = (voice_id or "").strip()
        _refuse_used(path, vid)
        saved_voices.delete(path, vid)
        return VoiceDoneResult(voice_id=vid)


def _refuse_used(path: Path, voice_id: str) -> None:
    from ..services.voice import VoiceError

    using = [p.label for p in _prefs(path).voice.profiles.values() if p.voice == voice_id]
    if using:
        raise VoiceError(f"Used by {', '.join(using)}: pick another voice there first.", 409)


class VoiceTryTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_try"
    description = "Try a voice profile: speak a text with a saved profile or a draft (kept a while to play, download or send)"
    params = {
        "text": ToolParam(str, "What to say (sound tags like <sigh> are made as sounds)"),
        "profile_id": ToolParam(str, "A saved voice profile id (or give draft)", required=False),
        "draft": ToolParam(str, "A profile not saved yet, as JSON (voice profile fields)", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, **kwargs: Any) -> VoiceTryResult:
        return asyncio.run(self.execute_async(**kwargs))

    async def execute_async(self, **kwargs: Any) -> Any:
        """The logging plan's phase 6a: one try_voice is a named story (VOICE step `voice.try`), under the
        admin request that asked, or of its own from the CLI."""
        from ..runtime import stories

        with stories.started(stories.TRY_VOICE, "voice.try", title=kwargs.get("profile_id") or "a draft voice", area="VOICE"):
            return await self._execute_async(**kwargs)

    async def _execute_async(
        self,
        text: str,
        profile_id: str | None = None,
        draft: str | dict[str, Any] | None = None,
        workspace: str | None = None,
    ) -> VoiceTryResult:
        from ..services import voice

        _wid, path = _workspace(workspace)
        pid, profile = await asyncio.to_thread(_tried_profile, path, profile_id, draft)
        from ..services.ai_ask.gate import Payer

        # Through the AI gate: a saved profile within its limit; a draft has none. Counted as Try it.
        payer = Payer("try_it", "voice", "" if pid == DRAFT_ID else pid, profile.label)
        clip = await voice.try_it(path, profile, text, payer)
        return VoiceTryResult(clip=_clip_out(clip))


def _tried_profile(path: Path, profile_id: str | None, draft: str | dict[str, Any] | None) -> tuple[str, VoiceProfile]:
    from ..services.voice import VoiceError

    if draft:
        try:
            data = json.loads(draft) if isinstance(draft, str) else draft
            return DRAFT_ID, VoiceProfile.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise VoiceError(f"draft isn't a valid voice profile: {exc}", 400) from exc
    pid = (profile_id or "").strip()
    profile = _prefs(path).voice.profiles.get(pid)
    if profile is None:
        raise VoiceError(f"There's no voice profile {pid!r}.", 404)
    return pid, profile


class VoiceUsesListTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_uses_list"
    description = "List each extension's voice uses (what it asks the core to say) and the voice profile each speaks with"
    params = {"workspace": ToolParam(str, "Workspace name (default: registry default)", required=False)}

    def execute(self, workspace: str | None = None) -> VoiceUsesResult:
        from ..domain.extensions import list_paired_extensions

        _wid, path = _workspace(workspace)
        uses = _prefs(path).voice.uses
        out: list[dict[str, Any]] = []
        named: set[str] = set()
        for ext in list_paired_extensions(path):
            named.add(ext.name)
            rows = []
            declared = set()
            for use in ext.declared_voice_uses():
                key = f"{ext.name}:{use['id']}"
                declared.add(key)
                rows.append({"key": key, "id": use["id"], "name": str(use.get("name") or use["id"]),
                             "profile_id": uses.get(key), "status": "ok"})
            for key, pid in sorted(uses.items()):
                if key.startswith(f"{ext.name}:") and key not in declared:
                    rows.append({"key": key, "id": key.partition(":")[2], "name": key.partition(":")[2],
                                 "profile_id": pid, "status": "removed"})
            out.append({"extension": ext.name, "uses": rows})
        for key, pid in sorted(uses.items()):
            ext_name, _, use_id = key.partition(":")
            if ext_name not in named:
                out.append({"extension": ext_name, "uses": [
                    {"key": key, "id": use_id, "name": use_id, "profile_id": pid, "status": "removed"}]})
        return VoiceUsesResult(extensions=out)


class VoiceUsesSetTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_uses_set"
    description = "Point an extension's voice use (e.g. home:speak) at a voice profile, or clear its pick"
    params = {
        "key": ToolParam(str, "The use, '<extension>:<use id>' (e.g. home:speak)"),
        "profile_id": ToolParam(str, "The voice profile id; empty to clear the pick", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, key: str, profile_id: str | None = None, workspace: str | None = None) -> VoiceUseSetResult:
        _wid, path = _workspace(workspace)
        use_key = key.strip()
        pid = (profile_id or "").strip() or None
        _write_prefs(path, {f"voice.uses.{use_key}": pid})  # validated by VoicePreferences
        log.info(f"✅ Voice use set — {use_key} · {pid or 'no profile'}")
        return VoiceUseSetResult(key=use_key, profile_id=pid)


class VoiceClipCacheTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_clip_cache"
    description = "What the spoken-clip cache holds (clips, size) and what it saved since it started"
    params = {"workspace": ToolParam(str, "Workspace name (default: registry default)", required=False)}

    def execute(self, workspace: str | None = None) -> VoiceClipCacheResult:
        from ..services.voice import cache_stats

        _wid, path = _workspace(workspace)
        stats = cache_stats(path)
        return VoiceClipCacheResult(**stats, max_mb=_prefs(path).voice.clip_cache_mb)  # type: ignore[arg-type]


@dataclass
class VoiceImportResult:
    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    written: bool = False
    dry_run: bool = False


class VoiceImportHomeHiroTool(Tool):
    surfaces = frozenset({"cli", "http"})
    name = "voice_import_homehiro"
    description = (
        "Import HomeHiro's TTS profiles (a copy of homehiro.db) as voice profiles hh-<HomeHiro id>, once. "
        "dry_run shows what it would write"
    )
    params = {
        "db_path": ToolParam(str, "Path to a copy of HomeHiro's homehiro.db"),
        "dry_run": ToolParam(bool, "Only show what would be written", required=False),
        "workspace": ToolParam(str, "Workspace name (default: registry default)", required=False),
    }

    def execute(self, db_path: str, dry_run: bool = False, workspace: str | None = None) -> VoiceImportResult:
        from ..services.voice.import_homehiro import read_plan

        _wid, path = _workspace(workspace)
        plan = read_plan(Path(db_path).expanduser())
        if not dry_run and plan.profiles:
            _write_prefs(path, {f"voice.profiles.{pid}": fields for pid, fields in plan.profiles.items()})
            plan.written = True
            log.info(f"✅ HomeHiro voice profiles imported — {len(plan.profiles)} profiles")
        return VoiceImportResult(**plan.to_dict(), dry_run=bool(dry_run))


# More words than a long reply has: one request can't keep eSpeak busy.
MAX_SOUND_WORDS = 400


@dataclass
class VoiceSoundsResult:
    sounds: list[str] = field(default_factory=list)


class VoiceSoundsTool(Tool):
    """The sounds of words (Hiro Row 1 - Body, phase 3): Hiro's face moves its mouth with them, a syllable at a time,
    and lights each word as it is said. One answer per word, in order; "" for a word with none. No AI, no cost."""

    surfaces = frozenset({"http"})
    name = "voice_sounds"
    description = "The sounds of words (IPA), one per word, for Hiro's mouth; any language eSpeak NG reads"
    params = {
        "words": ToolParam(list, "The words, as the face shows them", required=True),
    }

    def execute(self, words: list[str] | None = None, **_: Any) -> VoiceSoundsResult:
        from ..services.voice.sounds import sounds_of

        return VoiceSoundsResult(sounds=sounds_of([str(w) for w in (words or [])][:MAX_SOUND_WORDS]))

