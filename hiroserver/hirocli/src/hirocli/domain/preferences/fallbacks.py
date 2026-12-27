"""Profiles that fall back to another one (AI profiles, voice profiles): the order they are tried in, and what a chain
may not do. Pure."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

MAX_FALLBACKS = 3


class FallsBack(Protocol):
    @property
    def fallback(self) -> str | None: ...


def fallback_chain(profiles: Mapping[str, FallsBack], profile_id: str) -> list[str]:
    """``profile_id`` then its fallbacks in order (stops at a missing id or a repeat)."""
    chain: list[str] = []
    current: str | None = profile_id
    while current and current not in chain and current in profiles:
        chain.append(current)
        current = profiles[current].fallback
    return chain


def check_fallbacks(profiles: Mapping[str, FallsBack], kind: str) -> None:
    """ValueError unless every fallback exists, no chain loops, and each has at most MAX_FALLBACKS after the profile
    itself. ``kind`` names the profiles in the words ("AI profile")."""
    for pid, profile in profiles.items():
        if profile.fallback == pid:
            raise ValueError(f"{kind} {pid!r} can't fall back to itself")
        if profile.fallback is not None and profile.fallback not in profiles:
            raise ValueError(f"{kind} {pid!r} falls back to an unknown profile {profile.fallback!r}")
    for pid in profiles:
        _check_chain(profiles, pid, kind)


def _check_chain(profiles: Mapping[str, FallsBack], profile_id: str, kind: str) -> None:
    seen = [profile_id]
    current = profiles[profile_id].fallback
    while current is not None:
        if current in seen:
            raise ValueError(f"{kind} fallbacks loop: {' → '.join([*seen, current])}")
        seen.append(current)
        if len(seen) - 1 > MAX_FALLBACKS:
            raise ValueError(f"{kind} {profile_id!r} has more than {MAX_FALLBACKS} fallbacks: {' → '.join(seen)}")
        current = profiles[current].fallback


__all__ = ["MAX_FALLBACKS", "FallsBack", "check_fallbacks", "fallback_chain"]
