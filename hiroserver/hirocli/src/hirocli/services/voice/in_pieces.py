"""A long text said in pieces made at the same time, then joined into one clip.

A voice takes about as long to make as it is long to hear, so a long reply came late. Its parts (``spoken.pieces``:
whole sentences) are made side by side instead, each its own paid call, and joined: the silence at each part's ends
trimmed, their loudness evened, half a second between two (``audio.join``). A text of one piece is one call, and its
clip is left as the provider made it.

One piece that fails fails the whole: half a voice would say half a reply. Those not started yet then aren't, and those
already asked for are waited for, so what they cost is counted.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...domain.preferences import VoiceProfile
from ..ai_ask.gate import Payer
from . import audio, engine
from .kit import Speech
from .providers import PROVIDERS
from .spoken import pieces


@dataclass(frozen=True)
class Said:
    """The whole clip (``speech``: its seconds, tokens, letters and cost are what every piece used) and where each piece
    is in it: ``[{"text", "start_ms", "end_ms"}]``, with its ``words``, each the same way, when the provider tells."""

    speech: Speech
    pieces: list[dict[str, Any]]


class _NotAsked(Exception):
    """A piece never asked for: another had failed."""


async def say(workspace_path: Path, profile: VoiceProfile, text: str, payer: Payer) -> Said:
    """``text`` (already what is said aloud, ``spoken``) in ``profile``'s voice, through the AI gate; raises the first
    piece's failure."""
    parts = pieces(text) or [text]
    turns, failed = asyncio.Semaphore(PROVIDERS[profile.provider].at_once), asyncio.Event()

    async def one(part: str) -> Speech:
        async with turns:
            if failed.is_set():
                raise _NotAsked(part)
            try:
                return await engine.synthesize(workspace_path, profile, part, payer)
            except Exception:
                failed.set()
                raise

    made = await asyncio.gather(*(one(part) for part in parts), return_exceptions=True)
    speeches = [m for m in made if isinstance(m, Speech)]
    if len(speeches) < len(parts):
        raise next(m for m in made if isinstance(m, BaseException) and not isinstance(m, _NotAsked))
    return await asyncio.to_thread(_joined, parts, speeches)


def _joined(parts: list[str], speeches: list[Speech]) -> Said:
    """The pieces' speeches as one (blocking: it goes over every sample)."""
    first = speeches[0]
    if len(speeches) == 1:
        spans, pcm = [(0, _ms(first.pcm, first.rate), 0)], first.pcm
    else:
        if any(s.rate != first.rate for s in speeches):
            raise ValueError("The pieces of a voice came at different sample rates")
        pcm, spans = audio.join([s.pcm for s in speeches], first.rate)
    costs = [s.cost_usd for s in speeches]
    whole = Speech(
        pcm, first.rate, sum(s.seconds for s in speeches),
        None if None in costs else sum(c for c in costs if c is not None),
        cost_exact=all(s.cost_exact for s in speeches),
        tokens_in=sum(s.tokens_in for s in speeches), tokens_out=sum(s.tokens_out for s in speeches),
        chars=sum(s.chars for s in speeches))
    return Said(whole, [_piece(text, speech, *span) for text, speech, span in zip(parts, speeches, spans, strict=True)])


def _piece(text: str, speech: Speech, start: int, end: int, cut: int) -> dict[str, Any]:
    """One piece in the whole clip; its words are told in its own time, which began ``cut`` ms before it does here."""
    piece: dict[str, Any] = {"text": text, "start_ms": start, "end_ms": end}
    if speech.words:
        piece["words"] = [{"text": w.text, "start_ms": min(end, max(start, start + w.start_ms - cut)),
                           "end_ms": min(end, max(start, start + w.end_ms - cut))} for w in speech.words]
    return piece


def _ms(pcm: bytes, rate: int) -> int:
    return round(audio.pcm_seconds(pcm, rate) * 1000)


__all__ = ["Said", "say"]
