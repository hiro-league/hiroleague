"""The voices a home server copies: each a clip of someone speaking, kept in ``<workspace>/data/voices`` as a WAV beside
a small file with its name and, when known, the words it says. Nothing here is a cache: a voice stays until the owner
deletes it, and the folder is in the nightly backup with the rest of the workspace's data."""

from __future__ import annotations

import io
import json
import re
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path

from hiro_commons.constants.storage import DATA_DIR
from hiro_commons.files import write_bytes, write_text
from hiro_commons.log import Logger

from .audio import decoded, pcm_seconds
from .net import VoiceError

log = Logger.get("VOICE")

FOLDER = "voices"
_ID = re.compile(r"^clip-[0-9a-f]{12}$")
# A copied voice needs a few seconds to be itself, and more than this only costs time at every reply
SHORTEST_S, LONGEST_S = 3.0, 30.0
MAX_NAME, MAX_WORDS = 80, 1000


@dataclass(frozen=True)
class SavedVoice:
    id: str
    name: str
    words: str  # what the clip says; "" when not given
    wav: Path


def _folder(workspace_path: Path) -> Path:
    return workspace_path / DATA_DIR / FOLDER


def all_voices(workspace_path: Path) -> list[SavedVoice]:
    folder = _folder(workspace_path)
    found = [_read(path) for path in folder.glob("clip-*.json")] if folder.exists() else []
    return sorted((v for v in found if v is not None), key=lambda v: v.name.lower())


def _read(path: Path) -> SavedVoice | None:
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        return SavedVoice(path.stem, str(kept["name"]), str(kept.get("words") or ""), path.with_suffix(".wav"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning(f"⚠️ Saved voices — one can't be read: {path.stem}", error=str(exc))
        return None


def get(workspace_path: Path, voice_id: str) -> SavedVoice:
    path = _folder(workspace_path) / f"{voice_id}.json"
    voice = _read(path) if _ID.match(voice_id) and path.exists() else None
    if voice is None or not voice.wav.exists():
        raise VoiceError("That saved voice isn't here anymore: pick another.", 404)
    return voice


def add(workspace_path: Path, name: str, words: str, clip: bytes) -> SavedVoice:
    """Keep ``clip`` (a sound file of any usual kind) as a voice."""
    name, words = " ".join(name.split()), " ".join(words.split())
    if not 1 <= len(name) <= MAX_NAME:
        raise VoiceError(f"A voice needs a name of 1 to {MAX_NAME} characters.", 400)
    if len(words) > MAX_WORDS:
        raise VoiceError(f"The clip's words are too long: {len(words)} characters, the limit is {MAX_WORDS}.", 400)
    try:
        pcm, rate = decoded(clip)
    except ValueError as exc:
        raise VoiceError("That file has no sound the core can read. Use a WAV or MP3 clip.", 400) from exc
    seconds = pcm_seconds(pcm, rate)
    if not SHORTEST_S <= seconds <= LONGEST_S:
        raise VoiceError(f"The clip is {seconds:.0f} s long: use one of {SHORTEST_S:.0f} to {LONGEST_S:.0f} s.", 400)
    voice_id = f"clip-{uuid.uuid4().hex[:12]}"
    folder = _folder(workspace_path)
    held = io.BytesIO()
    with wave.open(held, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    # The sound first: a voice is there once its small file is
    write_bytes(folder / f"{voice_id}.wav", held.getvalue())
    write_text(folder / f"{voice_id}.json", json.dumps({"name": name, "words": words}, ensure_ascii=False))
    log.info(f"✅ Voice saved — {name}", seconds=round(seconds, 1), voice_id=voice_id)
    return SavedVoice(voice_id, name, words, folder / f"{voice_id}.wav")


def delete(workspace_path: Path, voice_id: str) -> None:
    voice = get(workspace_path, voice_id)
    voice.wav.with_suffix(".json").unlink(missing_ok=True)
    voice.wav.unlink(missing_ok=True)
    log.info(f"✅ Saved voice deleted — {voice.name}", voice_id=voice_id)


__all__ = ["SavedVoice", "add", "all_voices", "delete", "get"]
