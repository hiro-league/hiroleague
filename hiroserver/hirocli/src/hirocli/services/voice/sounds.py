"""The sounds of words, for Hiro's mouth (Hiro Row 1 - Body, phase 3).

The face moves its mouth with each syllable of the words it shows; this turns words into their sounds (IPA) with
eSpeak NG, through ``espeakng_loader``, which brings its own copy of the library and its data for every language (no
program on the machine). It is light: about 7 MB of memory once loaded, and well under a millisecond a word.

- **One word at a time,** so each answer lines up with the word the page shows.
- **The language comes from the word's letters:** Arabic letters are read as Arabic, Cyrillic as Russian, and so on
  (``voice_for``); Latin letters as English. A word in letters eSpeak has no voice for gets no sounds (``""``), and
  the page times it evenly.
- **eSpeak is not thread-safe:** every call holds one lock. It loads once, on the first call.

eSpeak NG is under the GPL v3; it is used as its own library, loaded at run time, not mixed into Hiro's code.
"""

from __future__ import annotations

import ctypes
import threading
import unicodedata

from hiro_commons.log import Logger

log = Logger.get("VOICE.SOUNDS")

# The voice for a word, by the script of its first letter (unicodedata names it first: "ARABIC LETTER ALEF").
_SCRIPT_VOICES: tuple[tuple[str, str], ...] = (
    ("ARABIC", "ar"),
    ("HEBREW", "he"),
    ("CYRILLIC", "ru"),
    ("GREEK", "el"),
    ("DEVANAGARI", "hi"),
    ("THAI", "th"),
    ("HANGUL", "ko"),
    ("HIRAGANA", "ja"),
    ("KATAKANA", "ja"),
    ("CJK", "cmn"),
    ("LATIN", "en-us"),
)

# espeak_Initialize: give the sounds back, play nothing (AUDIO_OUTPUT_RETRIEVAL).
_RETRIEVAL = 1
# espeak_TextToPhonemes: the text is UTF-8 (espeakCHARS_UTF8), the answer IPA.
_UTF8 = 1
_IPA = 0x02


class SoundsError(Exception):
    """eSpeak NG couldn't be loaded: the face then times words evenly."""


def voice_for(word: str) -> str | None:
    """eSpeak's voice for a word, by the script of its first letter; None for a word with no letter (a number, a
    sign) or in a script with no voice here."""
    for ch in word:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        for script, voice in _SCRIPT_VOICES:
            if name.startswith(script):
                return voice
        return None
    # No letter at all ("16", "6"): eSpeak reads numbers in English.
    return "en-us" if any(ch.isdigit() for ch in word) else None


class _Espeak:
    """eSpeak NG, loaded once, one call at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lib: ctypes.CDLL | None = None
        self._voice: str | None = None
        self._voices_missing: set[str] = set()

    def _load(self) -> ctypes.CDLL:
        if self._lib is not None:
            return self._lib
        try:
            import espeakng_loader

            lib = ctypes.cdll.LoadLibrary(espeakng_loader.get_library_path())
            lib.espeak_Initialize.restype = ctypes.c_int
            rate = lib.espeak_Initialize(_RETRIEVAL, 0, espeakng_loader.get_data_path().encode(), 0)
        except (ImportError, OSError, AttributeError) as exc:
            raise SoundsError("The sounds of words can't be read: eSpeak NG didn't load.") from exc
        if rate <= 0:
            raise SoundsError("The sounds of words can't be read: eSpeak NG didn't start.")
        lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
        lib.espeak_SetVoiceByName.restype = ctypes.c_int
        lib.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]
        lib.espeak_TextToPhonemes.restype = ctypes.c_char_p
        self._lib = lib
        log.info("Voice: eSpeak NG loaded, for the sounds of words")
        return lib

    def _use(self, lib: ctypes.CDLL, voice: str) -> bool:
        if voice in self._voices_missing:
            return False
        if voice != self._voice:
            if lib.espeak_SetVoiceByName(voice.encode()) != 0:
                self._voices_missing.add(voice)
                log.warning("Voice: eSpeak NG has no voice for these words", voice=voice)
                return False
            self._voice = voice
        return True

    def sounds(self, words: list[str]) -> list[str]:
        with self._lock:
            lib = self._load()
            out: list[str] = []
            for word in words:
                voice = voice_for(word)
                if not voice or not self._use(lib, voice):
                    out.append("")
                    continue
                text = ctypes.c_char_p(word.encode("utf-8"))
                parts: list[str] = []
                # eSpeak reads up to a clause each call and moves the pointer on; a word may take more than one
                # (never more calls than it has letters, should it stop moving on).
                for _ in range(len(word) + 1):
                    if not text.value:
                        break
                    got = lib.espeak_TextToPhonemes(ctypes.pointer(text), _UTF8, _IPA)
                    if got:
                        parts.append(got.decode("utf-8", "replace").strip())
                out.append(" ".join(p for p in parts if p))
            return out


_espeak = _Espeak()


def sounds_of(words: list[str]) -> list[str]:
    """Each word's sounds in IPA, in order ("" for a word with none). Blocking: call it from a thread.

    Raises SoundsError when eSpeak NG can't be loaded."""
    return _espeak.sounds(words)
