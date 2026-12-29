"""The voice providers the core speaks with, one entry each (``PROVIDERS``): what the rest of the voice service asks of
one, without knowing which it is. A new provider is a client module, an entry here, its prompt in
``VOICE_PROMPTS`` (domain/preferences/models_voice.py) and its models in the catalog."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import audio_cpp_speech, elevenlabs_speech, gemini_speech, saved_voices
from .audio import wav_to_pcm
from .kit import Speech


@dataclass(frozen=True)
class Reach:
    """How a provider is reached: its key, or a home server's address."""

    workspace_path: Path
    key: str = ""
    address: str = ""


@dataclass(frozen=True)
class Ask:
    """One text to say."""

    text: str
    model: str
    voice: str
    style: str  # what the voice is told, its profile's prompt filled in


@dataclass(frozen=True)
class VoiceProvider:
    name: str
    speak: Callable[[Reach, Ask], Awaitable[Speech]]
    voices: Callable[[Reach, bool], Awaitable[list[dict[str, Any]]]]
    # A sample the provider keeps for the voice, free, as (PCM, rate); None: it is spoken once (``sample_model``)
    sample: Callable[[Reach, str], Awaitable[tuple[bytes, int] | None]]
    at_once: int  # how many pieces of a reply it is asked for at the same time
    sample_model: str = ""
    at_home: bool = False  # a server in the home, reached by its address: no key, nothing to pay


async def _google_speak(reach: Reach, ask: Ask) -> Speech:
    return await gemini_speech.speak(ask.text, api_key=reach.key, model=ask.model, voice=ask.voice, style=ask.style)


async def _google_voices(reach: Reach, refresh: bool) -> list[dict[str, Any]]:
    return await gemini_speech.voices(reach.key, refresh=refresh)


async def _google_sample(reach: Reach, voice_id: str) -> tuple[bytes, int] | None:
    if not voice_id.startswith("voice_"):
        return None
    _, pcm_rate = await gemini_speech.voice(reach.key, voice_id)
    if pcm_rate is None:
        raise gemini_speech.VoiceError("Gemini has no sample for this voice", 404)
    return pcm_rate


async def _elevenlabs_speak(reach: Reach, ask: Ask) -> Speech:
    return await elevenlabs_speech.speak(ask.text, api_key=reach.key, model=ask.model, voice=ask.voice, style=ask.style)


async def _elevenlabs_voices(reach: Reach, refresh: bool) -> list[dict[str, Any]]:
    return await elevenlabs_speech.voices(reach.key, refresh=refresh)


async def _elevenlabs_sample(reach: Reach, voice_id: str) -> tuple[bytes, int] | None:
    return await elevenlabs_speech.sample(reach.key, voice_id)


async def _audio_cpp_speak(reach: Reach, ask: Ask) -> Speech:
    return await audio_cpp_speech.speak(ask.text, workspace_path=reach.workspace_path, address=reach.address,
                                        model=ask.model, voice=ask.voice, style=ask.style)


async def _saved_voices(reach: Reach, _refresh: bool) -> list[dict[str, Any]]:
    nothing = dict.fromkeys(("language", "accent", "gender", "pitch", "persona", "expires"))
    return [{**nothing, "id": v.id, "name": v.name, "source": "mine", "description": v.words or None}
            for v in await asyncio.to_thread(saved_voices.all_voices, reach.workspace_path)]


async def _saved_sample(reach: Reach, voice_id: str) -> tuple[bytes, int] | None:
    saved = await asyncio.to_thread(saved_voices.get, reach.workspace_path, voice_id)
    return wav_to_pcm(await asyncio.to_thread(saved.wav.read_bytes))


PROVIDERS: dict[str, VoiceProvider] = {
    # 6 pieces at once: a reply of about 40 seconds
    "google": VoiceProvider("Google", _google_speak, _google_voices, _google_sample, at_once=6,
                            sample_model="gemini-3.8-flash-lite-tts"),  # the cheap model is plenty for a sample
    # Two at once is what the free plan was tried with; more only wait their turn there
    "elevenlabs": VoiceProvider("ElevenLabs", _elevenlabs_speak, _elevenlabs_voices, _elevenlabs_sample, at_once=2),
    # One graphics card: one piece after the other
    audio_cpp_speech.PROVIDER: VoiceProvider(audio_cpp_speech.NAME, _audio_cpp_speak, _saved_voices, _saved_sample,
                                             at_once=1, at_home=True),
}


def name_of(provider_id: str) -> str:
    return PROVIDERS[provider_id].name if provider_id in PROVIDERS else provider_id


__all__ = ["PROVIDERS", "Ask", "Reach", "VoiceProvider", "name_of"]
