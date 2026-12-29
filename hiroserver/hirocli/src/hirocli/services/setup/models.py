"""The model for each thing Hiro does, as the welcome wizard's models screen shows and saves it (Onboarding, phase 4).

What it shows is the core's own rule for a key's picks (``domain/onboarding_defaults.py``: the first provider in the
list that recommends a model for a job gets it), extended to memory's model: the model already picked when its
provider is still kept, else the first kept provider's recommended one, else none (the job off for now). Nothing is
picked unseen: the screen shows these, the person changes any, and the save is the AI item's own
(``core_items.set_models``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...domain.available_models import AvailableModelsService
from ...domain.credential_store import CredentialStore
from ...domain.model_catalog import get_model_catalog
from ...domain.onboarding_defaults import VoiceChoice, picked_voice, voice_choices
from ...domain.preferences import WorkspacePreferences, load_preferences, picked_listen_profile
from .core_items import MEMORY_LATER, Context, memory_locked, set_models
from .providers import configured

# A job, its catalog kind, and how much it is needed (shown beside it): chat is needed, memory recommended, voice
# messages optional.
JOBS = (("chat", "chat", "needed"), ("memory", "embedding", "recommended"), ("listen", "stt", "optional"))


class ModelsError(ValueError):
    """A pick the save can't take. Its message is for people."""


@dataclass
class Picks:
    chat: str | None = None
    memory: str | None = None
    listen: str | None = None
    # Memory already keeps what it learns with this model: it can't change here.
    memory_locked: bool = False
    # The voice Hiro speaks with (None: off, as nothing is spoken unless picked), and those the kept providers have
    voice: str | None = None
    voices: list[VoiceChoice] = field(default_factory=list)


def _provider_of(model_id: str) -> str:
    spec = get_model_catalog().get_model(model_id)
    return spec.provider_id if spec is not None else ""


def _voices(kept: list[str], prefs: WorkspacePreferences) -> list[VoiceChoice]:
    """The kept providers' voices, and the one Hiro has when it is none of the catalog's (one designed, or from the
    provider's library)."""
    voices = voice_choices(get_model_catalog(), list(kept))
    has = picked_voice(prefs)
    if has is not None and has not in {v.value for v in voices} and has.partition(":")[0] in kept:
        profile = prefs.voice.profiles[prefs.voice.hiro_profile or ""]
        voices.insert(0, VoiceChoice(has, profile.voice_label or profile.voice, profile.provider))
    return voices


def suggested(ctx: Context) -> Picks:
    """The picks the models screen shows: kept ones whose provider is still kept, else each job's default."""
    catalog = get_model_catalog()
    store = CredentialStore(ctx.path, ctx.workspace_id)
    available = AvailableModelsService(catalog, store)
    kept = configured(ctx)
    prefs = load_preferences(ctx.path)
    chat = prefs.ai.profiles.get(prefs.llm.chat_profile or "")
    listen = picked_listen_profile(prefs)
    locked = memory_locked(ctx)
    now = {"chat": chat.model if chat else None, "listen": listen.model if listen else None, "memory": locked}
    picks = Picks(memory_locked=locked is not None, voices=_voices(kept, prefs))
    has = picked_voice(prefs)
    picks.voice = has if has in {v.value for v in picks.voices} else None
    for job, kind, _level in JOBS:
        current = now[job]
        if current and _provider_of(current) in kept:
            setattr(picks, job, current)
            continue
        for pid in kept:
            model = catalog.suggested_defaults(pid).get(kind)
            if model and available.is_model_available(model):
                setattr(picks, job, model)
                break
    return picks


def save(ctx: Context, chat: str, memory: str | None, listen: str | None, voice: str | None = None) -> str:
    """Save the picks (None: that job, or the voice, off for now); what was set, in words. Each model must be in the catalog, of its
    job's kind, from a kept provider; memory that has its model keeps it."""
    catalog = get_model_catalog()
    kept = configured(ctx)
    for job, kind, level in JOBS:
        model = {"chat": chat, "memory": memory, "listen": listen}[job]
        if not model:
            if level == "needed":
                raise ModelsError("Pick the model Hiro chats with.")
            continue
        spec = catalog.get_model(model)
        if spec is None or not spec.supports_kind(kind):
            raise ModelsError(f"{model} isn't a model for this in Hiro's catalog: pick another.")
        if spec.provider_id not in kept:
            raise ModelsError(f"{spec.display_name}'s provider isn't one you use: add it on the providers screen.")
    locked = memory_locked(ctx)
    if locked and memory and memory != locked:
        raise ModelsError("Memory keeps what it learns with its model already: changing it starts memory over, on the "
                          "AI Models & Profiles page.")
    if voice and voice not in {v.value for v in _voices(kept, load_preferences(ctx.path))}:
        raise ModelsError("That voice isn't one of the providers' you use: pick another.")
    return set_models(ctx, chat, listen or "", memory or MEMORY_LATER, voice or "")
