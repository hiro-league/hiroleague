"""ElevenLabs speech (v4 and v4 Turbo) and the voices of the owner's ElevenLabs account.

Speech: how to say it goes in tags, natural words in [square brackets] before the text, which the voice acts on and
doesn't say (elevenlabs.io/docs, "Prompting Eleven v4"). Raw PCM back (24 kHz, 16-bit mono) with the time of each
letter, the tags' own included; the words' times are read from it. Paid by the letter, tags included.

Voices: those saved in the account: designed or cloned there, ElevenLabs' own, and ones added from its library. The
free plan can't speak a library voice through the API (it answers 402), so they are left out on it. The list is read
again after a minute: a voice designed on ElevenLabs' site is there when the person comes back.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import re
import time
from typing import Any

from hiro_commons.log import Logger

from .audio import decoded, pcm_seconds
from .kit import Speech, Word, speech_cost
from .net import VoiceError, send

log = Logger.get("VOICE")

BASE = "https://api.elevenlabs.io"
RATE = 24000
CATALOG_TTL_S = 60
FREE = "free"
UNREADABLE = (ValueError, KeyError, TypeError, IndexError, AttributeError, binascii.Error)

# A sound tag as a text carries it ("<sigh>"), and ElevenLabs' own word for the ones it names another way
_SOUND = re.compile(r"</?([a-z][a-z -]*)>", re.IGNORECASE)
_SOUNDS = {"laugh": "laughs", "chuckle": "chuckles", "whispers": "whispers", "whispering": "whispers", "sigh": "sighs"}
_ARABIC = re.compile(r"[\u0600-\u06ff]")

# Per API key (hashed): (when read, the voices)
_voices: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_voices_lock = asyncio.Lock()


def _headers(api_key: str) -> dict[str, str]:
    return {"xi-api-key": api_key}


async def speak(text: str, *, api_key: str, model: str, voice: str, style: str = "") -> Speech:
    said = _SOUND.sub(lambda tag: f"[{_SOUNDS.get(tag[1].lower(), tag[1].lower())}]", text)
    if style.strip():
        said = f"{style.strip()} {said}"
    body: dict[str, Any] = {"text": said, "model_id": model}
    if _ARABIC.search(text):  # a reply in Arabic with English words in it is said as Arabic, the way it was tried
        body["language_code"] = "ar"
    r = await send(
        "POST", f"{BASE}/v1/text-to-speech/{voice}/with-timestamps", provider="ElevenLabs", json=body,
        params={"output_format": f"pcm_{RATE}"}, headers=_headers(api_key),
    )
    try:
        data = r.json()
        pcm = base64.b64decode(data["audio_base64"], validate=True)
        if not pcm:
            raise VoiceError("ElevenLabs: the answer had no audio")
        words = words_of(data.get("alignment") or {})
    except UNREADABLE as exc:
        raise VoiceError(f"ElevenLabs: an answer the core can't read ({type(exc).__name__})") from exc
    return Speech(pcm, RATE, pcm_seconds(pcm, RATE), speech_cost("elevenlabs", model, characters=len(said)),
                  cost_exact=True, chars=len(said), words=words)


def words_of(alignment: dict[str, Any]) -> tuple[Word, ...]:
    """The words said, from each letter's time; the tags' letters are left out. Pure."""
    letters = zip(alignment.get("characters") or [], alignment.get("character_start_times_seconds") or [],
                  alignment.get("character_end_times_seconds") or [], strict=True)
    words: list[Word] = []
    text, start, end, in_tag = "", 0.0, 0.0, False
    for letter, begins, ends in [*letters, (" ", 0.0, 0.0)]:
        if text and (letter == "[" or letter.isspace()):
            words.append(Word(text, round(start * 1000), round(end * 1000)))
            text = ""
        if letter == "[":
            in_tag = True
        elif letter == "]" and in_tag:
            in_tag = False
        elif not in_tag and not letter.isspace():
            start, end = (start if text else float(begins)), float(ends)
            text += letter
    return tuple(words)


# --- Voices ---------------------------------------------------------------------------------------


def _slim(v: dict[str, Any]) -> dict[str, Any]:
    labels = v.get("labels") or {}
    library = (v.get("sharing") or {}).get("status") == "copied"
    return {
        "id": v["voice_id"],
        "name": v.get("name") or v["voice_id"],
        "source": "library" if library else "studio" if v.get("category") == "premade" else "mine",
        "language": labels.get("language"),
        "accent": labels.get("accent"),
        "gender": labels.get("gender"),
        "pitch": None,
        "persona": labels.get("descriptive"),
        "description": v.get("description"),
        "expires": None,
        "sample_url": v.get("preview_url"),
    }


async def voices(api_key: str, refresh: bool = False) -> list[dict[str, Any]]:
    """The account's voices that its plan can use, the person's own first."""
    key = hashlib.sha256(api_key.encode()).hexdigest()[:16]
    async with _voices_lock:
        held = _voices.get(key)
        if held is None or refresh or time.monotonic() - held[0] > CATALOG_TTL_S:
            found, free = await asyncio.gather(_all_voices(api_key), _on_free_plan(api_key))
            usable = [v for v in found if not (free and v["source"] == "library")]
            order = ("mine", "library", "studio")
            held = _voices[key] = (time.monotonic(), sorted(usable, key=lambda v: order.index(v["source"])))
            log.info(f"✅ ElevenLabs voices read — {len(usable)} of {len(found)} usable", free_plan=free)
        return held[1]


async def _all_voices(api_key: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        params = {"page_size": "100", **({"next_page_token": token} if token else {})}
        r = await send("GET", f"{BASE}/v2/voices", provider="ElevenLabs", params=params, headers=_headers(api_key))
        try:
            page = r.json()
            found += [_slim(v) for v in page["voices"]]
            token = page.get("next_page_token") if page.get("has_more") else None
        except UNREADABLE as exc:
            raise VoiceError(f"ElevenLabs: a voice list the core can't read ({type(exc).__name__})") from exc
        if not token:
            return found


async def _on_free_plan(api_key: str) -> bool:
    """Whether the account is on the free plan. A key that may not read the account is taken as one that is: a voice
    shown and then refused is worse than a library voice left out."""
    try:
        r = await send("GET", f"{BASE}/v1/user/subscription", provider="ElevenLabs", headers=_headers(api_key))
        return r.json().get("tier") == FREE
    except (VoiceError, *UNREADABLE) as exc:
        log.warning("⚠️ ElevenLabs plan unreadable — library voices left out", error=str(exc))
        return True


async def sample(api_key: str, voice_id: str) -> tuple[bytes, int]:
    """The voice's own sample as (PCM, rate): ElevenLabs keeps one for each, so hearing it is free."""
    found = next((v for v in await voices(api_key) if v["id"] == voice_id), None)
    if found is None or not found["sample_url"]:
        raise VoiceError("ElevenLabs has no sample for this voice", 404)
    r = await send("GET", found["sample_url"], provider="ElevenLabs", follow_redirects=True)
    return await asyncio.to_thread(decoded, r.content)
