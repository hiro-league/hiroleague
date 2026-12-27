"""Voices (Phase 7b): voice profiles spoken into OGG/Opus clips, Gemini's voices and designed voices,
the spoken-clip cache, and counting speech in AI usage.

- ``engine``: speak with a profile (cached), Try it (kept in memory), voice samples, the cache's stats;
- ``gemini_speech``: Gemini's Interactions and Voices APIs (Gemini is the one voice provider);
- ``spoken``: what of a written reply is said aloud (its web addresses aren't);
- ``style``: how a voice is told to say a reply: the profile's note, then what is known of the moment;
- ``in_pieces``: a reply said in pieces made at the same time, joined into one clip;
- ``profiles``: which profile speaks (a use or a named profile), a profile in a line, usage counting;
- ``audio``: PCM → OGG/Opus (PyAV), PCM → MP3 (Hiro's voice replies) and WhatsApp's waveform; ``kit``: voices, sound tags, limits, prices.

Keys are the core's providers' (Catalog → Providers). Hiro's own spoken replies use voice profiles
too (Phase 7b step 5): the graph's tts node calls ``in_pieces.say`` and ``audio.to_mp3``.
"""

from .engine import Clip, cache_stats, kept, sample, speak, try_it
from .net import VoiceError
from .profiles import NoVoiceProfile, extension_rows, line, pick

__all__ = [
    "Clip",
    "NoVoiceProfile",
    "VoiceError",
    "cache_stats",
    "extension_rows",
    "kept",
    "line",
    "pick",
    "sample",
    "speak",
    "try_it",
]
