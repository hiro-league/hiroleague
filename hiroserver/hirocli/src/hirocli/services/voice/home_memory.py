"""The graphics memory a home server's voice holds: freed as soon as Hiro's replies no longer use it. (While they do, it
goes after the server's idle minutes, like a chat model's: ``services/ai_ask/local_servers.py``.)"""

from __future__ import annotations

from pathlib import Path

from ...domain.credential_store import CredentialStore
from ...domain.preferences import WorkspacePreferences, fallback_chain
from ...domain.reply_ways import TEXT
from ..ai_ask import local_servers
from .providers import PROVIDERS


def used_by_replies(prefs: WorkspacePreferences) -> set[str]:
    """The providers Hiro's voice replies may speak with now: none while they are off."""
    if not prefs.media.output.voice or prefs.voice.replies_with == TEXT:
        return set()
    profiles = prefs.voice.profiles
    return {profiles[pid].provider for pid in fallback_chain(profiles, prefs.voice.hiro_profile or "")}


async def free_unused(workspace_path: Path, prefs: WorkspacePreferences, store: CredentialStore | None) -> None:
    """Unload every home voice Hiro's replies don't use."""
    used = used_by_replies(prefs)
    for provider_id, provider in PROVIDERS.items():
        if provider.at_home and provider_id not in used:
            await local_servers.unload_all(workspace_path, provider_id, store)


__all__ = ["free_unused", "used_by_replies"]
