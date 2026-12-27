"""VoxCPM2 on a PC in the home, through audio.cpp's server (github.com/0xShug0/audio.cpp, ``docs/server_api``): free,
reached by its address like LM Studio, and only while that PC is on.

A voice is a clip the core keeps (``saved_voices``), sent with each text. How to say it goes in (parentheses) before the
text. VoxCPM2 copies a clip in one of two ways: by its sound, listening to the parentheses; or, given the clip's own
words too, more closely, ignoring them. So a voice told something is copied by its sound, and one told nothing by its
words when they are known. It tells no word times.

The server holds about 5 GB of graphics memory once it has spoken; ``services/ai_ask/local_servers.py`` frees it when
it is idle, as for the other home servers, and ``home_memory.py`` as soon as Hiro's replies no longer use it."""

from __future__ import annotations

import asyncio
import base64
import re
import wave
from pathlib import Path

from .audio import pcm_seconds, wav_to_pcm
from .kit import Speech
from .net import VoiceError, send
from .saved_voices import get

NAME = "VoxCPM2"
PROVIDER = "audio_cpp"
# The first clip after a rest loads the model, and a clip takes about a third of its own length after that
SPEAK_TIMEOUT_S = 90.0
CONNECT_TIMEOUT_S = 3.0  # a PC that is off answers nothing: its fallback speaks soon
SEED = 1234  # the same words in the same voice come out the same
# audio.cpp makes sounds of no tags: one left in would be read aloud
_SOUND = re.compile(r"\s*</?[a-z][a-z -]*>", re.IGNORECASE)


async def speak(text: str, *, workspace_path: Path, address: str, model: str, voice: str, style: str = "") -> Speech:
    said = _SOUND.sub("", text).strip()
    if not said:
        raise VoiceError("Nothing to say", 400)
    saved = await asyncio.to_thread(get, workspace_path, voice)
    clip = base64.b64encode(await asyncio.to_thread(saved.wav.read_bytes)).decode("ascii")
    body = {"model": model, "input": f"{style.strip()}{said}", "seed": SEED, "voice_ref": {"type": "base64", "data": clip}}
    if saved.words and not style.strip():
        body |= {"reference_text": saved.words, "options": {"ultimate_clone": True}}
    r = await send("POST", f"{base(address)}/v1/audio/speech", provider=NAME, json=body, timeout=SPEAK_TIMEOUT_S,
                   connect_timeout=CONNECT_TIMEOUT_S, attempts=1,
                   away=f"its program at {base(address)}: is it running?")
    try:
        pcm, rate = wav_to_pcm(r.content)
    except (ValueError, EOFError, wave.Error) as exc:
        raise VoiceError(f"{NAME}: an answer the core can't read ({type(exc).__name__})") from exc
    if not pcm:
        raise VoiceError(f"{NAME}: the answer had no audio")
    return Speech(pcm, rate, pcm_seconds(pcm, rate), 0.0, cost_exact=True)


def base(address: str) -> str:
    return address.rstrip("/").removesuffix("/v1")
