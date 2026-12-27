"""A voice that can't speak hands the words to its profile's fallback: no letters left at its provider, its limit for
the day reached, its server off."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import TypeVar

from hiro_commons.log import Logger

from ...domain.preferences import VoiceProfile, fallback_chain
from .net import VoiceError

log = Logger.get("VOICE")

T = TypeVar("T")


async def first_to_speak(
    profiles: Mapping[str, VoiceProfile], profile_id: str, say: Callable[[str, VoiceProfile], Awaitable[T]]
) -> tuple[str, VoiceProfile, T]:
    """``say`` with ``profile_id``, else with each of its fallbacks in turn: the profile that spoke, and its answer.
    When none can, the first one's VoiceError: that is the voice the person picked."""
    first: VoiceError | None = None
    chain = fallback_chain(profiles, profile_id)
    for pid, after in zip(chain, [*chain[1:], None], strict=True):
        try:
            return pid, profiles[pid], await say(pid, profiles[pid])
        except VoiceError as exc:
            first = first or exc
            if after is not None:
                log.warning(f"⚠️ Voice couldn't speak — {profiles[pid].label}; {profiles[after].label} speaks instead",
                            error=exc.message)
    raise first or VoiceError(f"There's no voice profile {profile_id!r}.", 404)


__all__ = ["first_to_speak"]
