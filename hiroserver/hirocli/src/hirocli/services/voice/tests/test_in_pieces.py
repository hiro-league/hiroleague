"""A text said in pieces made at the same time and joined: what each piece keeps, what the clip says of them, and one
that fails. The provider is a stand-in: tones, no call."""

from __future__ import annotations

import array
import asyncio
import math
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.preferences import VoiceProfile
from hirocli.services.ai_ask.gate import Payer
from hirocli.services.voice import audio, engine, in_pieces
from hirocli.services.voice.kit import Speech, Word
from hirocli.services.voice.providers import PROVIDERS

RATE = 24000
PAYER = Payer("voice_replies", "voice", "hiro", "Hiro")
PROFILE = VoiceProfile(label="Hiro", model="google:gemini-3.8-flash-tts", voice="kore")
FIRST = "The rain stopped an hour ago, so the garden is yours again now."
SECOND = "Dinner is nearly ready, and there is a cake waiting for you both."
THIRD = "Bring the blue umbrella back in from the balcony when you come, please."
TEXT = f"{FIRST} {SECOND} {THIRD}"


def _tone(seconds: float, loud: int = 8000) -> bytes:
    return array.array("h", (int(loud * math.sin(2 * math.pi * 220 * n / RATE)) for n in range(round(seconds * RATE)))).tobytes()


def _silence(seconds: float) -> bytes:
    return bytes(2 * round(seconds * RATE))


def _loudness(pcm: bytes) -> float:
    samples = array.array("h", pcm)
    return math.sqrt(sum(v * v for v in samples) / len(samples))


class _Provider:
    """Says each piece as it is told; keeps what it was asked, and how many at once."""

    def __init__(self, clips: dict[str, Any]) -> None:
        self.clips, self.asked, self.now, self.most = clips, [], 0, 0

    async def synthesize(self, _path: Path, _profile: Any, text: str, payer: Payer) -> Speech:
        self.asked.append(text)
        self.now += 1
        self.most = max(self.most, self.now)
        await asyncio.sleep(0.01)
        self.now -= 1
        clip = self.clips.get(text, _tone(0.2))
        if isinstance(clip, Exception):
            raise clip
        if isinstance(clip, Speech):
            return clip
        return Speech(clip, RATE, len(clip) / 2 / RATE, 0.01, True, tokens_in=5, tokens_out=20)


def _said(monkeypatch: pytest.MonkeyPatch, provider: _Provider, text: str) -> in_pieces.Said:
    monkeypatch.setattr(engine, "synthesize", provider.synthesize)
    return asyncio.run(in_pieces.say(Path("."), PROFILE, text, PAYER))


def test_the_pieces_are_joined_without_their_silence_and_the_clip_says_where_each_is(monkeypatch) -> None:
    said = _said(monkeypatch, _Provider({
        FIRST: _silence(0.3) + _tone(1.0) + _silence(0.6), SECOND: _tone(0.5) + _silence(0.2), THIRD: _tone(0.8),
    }), TEXT)
    assert said.pieces == [{"text": FIRST, "start_ms": 0, "end_ms": 1000},
                           {"text": SECOND, "start_ms": 1500, "end_ms": 2000},
                           {"text": THIRD, "start_ms": 2500, "end_ms": 3300}]
    assert audio.pcm_seconds(said.speech.pcm, RATE) == pytest.approx(3.3)


def test_what_every_piece_used_is_counted(monkeypatch) -> None:
    provider = _Provider({FIRST: _silence(0.5) + _tone(1.0)})
    speech = _said(monkeypatch, provider, TEXT).speech
    assert sorted(provider.asked) == sorted([FIRST, SECOND, THIRD]) and provider.most == 3  # each once, side by side
    assert (speech.tokens_in, speech.tokens_out) == (15, 60)
    assert speech.cost_usd == pytest.approx(0.03) and speech.seconds == pytest.approx(1.9)


def test_the_pieces_are_brought_to_one_loudness(monkeypatch) -> None:
    said = _said(monkeypatch, _Provider({FIRST: _tone(0.5, 4000), SECOND: _tone(0.5, 8000), THIRD: _tone(0.5, 16000)}), TEXT)
    levels = [_loudness(said.speech.pcm[2 * RATE * p["start_ms"] // 1000: 2 * RATE * p["end_ms"] // 1000])
              for p in said.pieces]
    assert max(levels) / min(levels) < 1.02


def test_a_silent_piece_and_a_very_loud_one_join_without_breaking() -> None:
    pcm, spans = audio.join([_silence(0.1), _tone(0.1, 32767)], RATE)
    assert spans == [(0, 100, 0), (600, 700, 0)] and len(pcm) == 2 * round(0.7 * RATE)


def test_one_piece_is_left_as_the_provider_made_it(monkeypatch) -> None:
    clip = _silence(0.2) + _tone(0.5)
    said = _said(monkeypatch, _Provider({"Good night.": clip}), "Good night.")
    assert said.speech.pcm == clip and said.pieces == [{"text": "Good night.", "start_ms": 0, "end_ms": 700}]


def test_the_words_of_each_piece_are_told_in_the_whole_clips_time(monkeypatch) -> None:
    def clip(before: float, *words: Word) -> Speech:
        pcm = _silence(before) + _tone(1.0)
        return Speech(pcm, RATE, len(pcm) / 2 / RATE, 0.01, True, chars=50, words=words)

    said = _said(monkeypatch, _Provider({
        FIRST: clip(0.3, Word("The", 300, 500), Word("rain", 520, 1290)),
        # Its first word is told to start a little before its sound does: it is kept inside the piece
        SECOND: clip(0.2, Word("Dinner", 190, 600), Word("is", 650, 1300)), THIRD: _tone(0.5),
    }), TEXT)
    first, second, third = said.pieces
    assert first["words"] == [{"text": "The", "start_ms": 0, "end_ms": 200}, {"text": "rain", "start_ms": 220, "end_ms": 990}]
    assert (second["start_ms"], second["end_ms"]) == (1500, 2500)
    assert second["words"] == [{"text": "Dinner", "start_ms": 1500, "end_ms": 1900}, {"text": "is", "start_ms": 1950, "end_ms": 2500}]
    assert "words" not in third and said.speech.chars == 100


def test_one_piece_that_fails_fails_the_whole(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="the voice broke"):
        _said(monkeypatch, _Provider({SECOND: RuntimeError("the voice broke")}), TEXT)


def test_after_a_failure_no_more_pieces_are_asked_for_and_never_too_many_at_once(monkeypatch) -> None:
    many = " ".join([FIRST.replace("rain", f"rain number {n}") for n in range(20)])
    whole = _Provider({})
    _said(monkeypatch, whole, many)
    assert len(whole.asked) == 20 and whole.most == PROVIDERS["google"].at_once
    broken = _Provider({FIRST.replace("rain", "rain number 0"): RuntimeError("the voice broke")})
    with pytest.raises(RuntimeError, match="the voice broke"):
        _said(monkeypatch, broken, many)
    assert len(broken.asked) <= PROVIDERS["google"].at_once  # those already asked for; the rest cost nothing
