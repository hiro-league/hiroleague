"""Catalog-driven default model suggestions for empty preference slots (Phase 3c).

First provider in ``provider_ids_ordered`` wins per kind (chat / stt). Embedding and
image_gen recommendations are ignored — no matching preference slots yet.

Phase 7b step 5: the chat slot is Hiro's chat AI profile (``llm.chat_profile``: a ``hiro-chat``
profile with the chat preset tuning is made for the model), and with it the background jobs' profiles on the same
model: the default profile and the few jobs it doesn't fit (``jobs.set_background_profiles``); a job for which a
provider that is set up recommends a model of its own runs on that one (``recommended_job_models``). The speech-to-text
slot is the transcription profile Hiro listens with (``llm.listen_profile``).

A key never picks Hiro's voice (``voice.hiro_profile``): spoken replies wait until the person picks a voice, there or
later (``voice_choices``, ``pick_voice``). A speech model picked from a key made every voice
reply a paid call nobody asked for.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .available_models import AvailableModelsService
from .credential_store import CredentialStore
from .model_catalog import ModelCatalog, get_model_catalog
from .preferences import ListenProfile, WorkspacePreferences, picked_listen_profile
from .preferences.defaults import LISTEN_LABEL, LISTEN_PROFILE_ID
from .preferences.jobs import preset_profile, set_background_profiles, unique_profile_id
from .preferences.models_voice import VOICE_PROVIDERS, VoiceProfile
from .reply_ways import RANDOM, SAME

# The kinds a key picks a model for. A provider's recommended speech model (tts) is left out: module notes.
PICKED_KINDS = ("chat", "stt")
HIRO_VOICE_ID = "hiro"


@dataclass(frozen=True)
class DefaultSuggestion:
    """One catalog recommendation that passed availability and empty-slot checks."""

    catalog_kind: str  # chat, stt
    model_id: str
    display_name: str
    provider_id: str
    provider_display_name: str


def compute_suggested_defaults(
    provider_ids_ordered: list[str],
    catalog: ModelCatalog,
    available: AvailableModelsService,
    current_prefs: WorkspacePreferences,
) -> list[DefaultSuggestion]:
    """Build suggestions from providers in order; first provider wins each kind.

    Skips kinds already set in ``current_prefs``, unavailable models, and every catalog kind a key
    doesn't pick (``PICKED_KINDS``: so embedding, image_gen and the speech model, tts).
    """
    claimed_kinds: set[str] = set()
    out: list[DefaultSuggestion] = []

    for pid in provider_ids_ordered:
        prov = catalog.get_provider(pid)
        # Hidden providers must not seed default suggestions, even when already configured
        # (suggestions are an "offering" surface like pickers).
        if prov is None or prov.hidden:
            continue

        for kind, mid in catalog.suggested_defaults(pid).items():
            if kind not in PICKED_KINDS:
                continue
            if kind in claimed_kinds:
                continue

            if _slot_filled(current_prefs, kind):
                continue
            if not available.is_model_available(mid):
                continue
            spec = catalog.get_model(mid)
            if spec is None:
                continue

            out.append(
                DefaultSuggestion(
                    catalog_kind=kind,
                    model_id=mid,
                    display_name=spec.display_name,
                    provider_id=prov.id,
                    provider_display_name=prov.display_name,
                )
            )
            claimed_kinds.add(kind)

    return out


def recommended_job_models(catalog: ModelCatalog, available: AvailableModelsService) -> dict[str, str]:
    """The model for each background job that has one of its own: the first provider, in the catalog's order, that is
    set up and recommends one."""
    picks: dict[str, str] = {}
    for prov in catalog.list_providers():
        for job, model in prov.recommended_job_models.items():
            if job not in picks and available.is_model_available(model):
                picks[job] = model
    return picks


def _slot_filled(prefs: WorkspacePreferences, kind: str) -> bool:
    if kind == "chat":
        return prefs.llm.chat_profile is not None
    return prefs.llm.listen_profile is not None


def pick_listen_model(prefs: WorkspacePreferences, model: str | None) -> None:
    """Hiro listens with ``model``: the transcription profile it has moves to it (its languages and limit kept), or
    one is made. None: it listens with nothing, and its profile stays for later."""
    if model is None:
        prefs.llm.listen_profile = None
        return
    profiles = prefs.listen.profiles
    if (profile := picked_listen_profile(prefs)) is not None:
        profile.model = model
        return
    # Listening back on with the model a profile already has: that one, with its languages
    kept = next((pid for pid, p in profiles.items() if p.model == model), None)
    if kept is None:
        kept = unique_profile_id(profiles, LISTEN_PROFILE_ID)
        profiles[kept] = ListenProfile(label=LISTEN_LABEL, model=model)
    prefs.llm.listen_profile = kept


@dataclass(frozen=True)
class VoiceChoice:
    """A voice setup offers: ``value`` ("google:kore") names its provider and the voice."""

    value: str
    label: str
    provider_id: str


def voice_choices(catalog: ModelCatalog, provider_ids: list[str]) -> list[VoiceChoice]:
    """The voices of those providers that can speak: each has a speech model recommended in the catalog, its preset
    voices there, and is one the core speaks with."""
    out: list[VoiceChoice] = []
    for pid in provider_ids:
        prov = catalog.get_provider(pid)
        if prov is None or prov.hidden or pid not in VOICE_PROVIDERS or "tts" not in catalog.suggested_defaults(pid):
            continue
        out += [VoiceChoice(f"{pid}:{v.id.lower()}", f"{v.id} ({v.description})" if v.description else v.id, pid)
                for v in prov.tts_voices]
    return out


def picked_voice(prefs: WorkspacePreferences) -> str | None:
    """The voice Hiro's own profile speaks with, as :class:`VoiceChoice` names it; None with no profile."""
    profile = prefs.voice.profiles.get(prefs.voice.hiro_profile or "")
    return f"{profile.provider}:{profile.voice}" if profile is not None else None


def pick_voice(prefs: WorkspacePreferences, choice: VoiceChoice | None, catalog: ModelCatalog) -> None:
    """Hiro speaks with ``choice``: the voice profile it has moves to it (its style and limit kept), or one is made on
    its provider's recommended speech model. None: it doesn't speak, and its profile stays for later. The first voice
    a home picks makes Hiro reply in text or voice, at random, unless how it replies was chosen already."""
    voice = prefs.voice
    if choice is None:
        voice.hiro_profile = None
        return
    name = choice.label.split(" (")[0]
    spoken = choice.value.partition(":")[2]
    profile = voice.profiles.get(voice.hiro_profile or "")
    if profile is not None and profile.provider == choice.provider_id:
        profile.voice, profile.voice_label = spoken, name
        return
    if not voice.profiles and voice.replies_with == SAME:
        voice.replies_with = RANDOM
    pid = unique_profile_id(voice.profiles, HIRO_VOICE_ID)
    voice.profiles[pid] = VoiceProfile(label="Hiro", model=catalog.suggested_defaults(choice.provider_id)["tts"],
                                       voice=spoken, voice_label=name)
    voice.hiro_profile = pid


def apply_suggested_defaults(
    prefs: WorkspacePreferences,
    suggestions: list[DefaultSuggestion],
    job_models: Mapping[str, str],
) -> list[DefaultSuggestion]:
    """Write suggestions into empty slots (chat → a hiro-chat AI profile and the background jobs' profiles, those in
    ``job_models`` on their own model; stt → a transcription profile, ``pick_listen_model``)."""
    applied: list[DefaultSuggestion] = []
    for s in suggestions:
        if s.catalog_kind not in PICKED_KINDS or _slot_filled(prefs, s.catalog_kind):
            continue
        if s.catalog_kind == "chat":
            pid = unique_profile_id(prefs.ai.profiles, "hiro-chat")
            prefs.ai.profiles[pid] = preset_profile("chat", s.model_id)
            prefs.llm.chat_profile = pid
            set_background_profiles(prefs, s.model_id, job_models=job_models)
        else:
            pick_listen_model(prefs, s.model_id)
        applied.append(s)
    return applied


def fill_onboarding_defaults(
    prefs: WorkspacePreferences,
    workspace_path: Path,
    workspace_id: str,
    provider_ids_ordered: list[str],
) -> list[DefaultSuggestion]:
    """Compute suggestions and write them into ``prefs``' empty slots; returns what applied. Nothing is saved here:
    the caller saves through the preferences' one writer (``preferences_runtime_for(...).change``), so a running
    core's next save keeps them."""
    cat = get_model_catalog()
    store = CredentialStore(workspace_path, workspace_id)
    ams = AvailableModelsService(cat, store)
    suggestions = compute_suggested_defaults(
        provider_ids_ordered, cat, ams, prefs,
    )
    if not suggestions:
        return []
    return apply_suggested_defaults(prefs, suggestions, recommended_job_models(cat, ams))
