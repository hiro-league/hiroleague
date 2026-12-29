"""Voice hints: what Hiro tells the voice message model to expect: the languages of the transcription profile it
listens with, and the names Hiro knows, the owner's own words and free text (``prefs.llm.voice_hints``).

``current`` gathers them at each transcription, so a new person's name or a saved change counts from the next voice
message. Each provider turns them into its own request fields (``STTProvider.hint_fields``); the settings page shows
those same fields, so it never tells anything but what is sent.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .languages import BY_CODE, Language

if TYPE_CHECKING:
    from hirocli.domain.preferences.models_llm import VoiceHintsPreferences


@dataclass(frozen=True)
class Hints:
    languages: tuple[Language, ...] = ()
    terms: tuple[str, ...] = ()  # names, then the owner's words
    free_text: str = ""

    def __bool__(self) -> bool:
        return bool(self.languages or self.terms or self.free_text)


@dataclass(frozen=True)
class HintFields:
    """The hints as one model takes them: its request's fields by their own names, and what it can't take, in words."""

    fields: dict[str, list[str] | str] = field(default_factory=dict)
    not_sent: tuple[str, ...] = ()


def _once_each(words: Iterable[str]) -> list[str]:
    """The words on one line each, without blanks and repeats (capitals don't make another word)."""
    kept: dict[str, str] = {}
    for word in words:
        clean = " ".join(word.split())
        if clean:
            kept.setdefault(clean.casefold(), clean)
    return list(kept.values())


def known_names(workspace_path: Path) -> list[str]:
    """The names Hiro knows: its own, each person's name and nickname, and the apps' as people see them."""
    from hirocli.domain.character import list_characters_detailed
    from hirocli.domain.extensions import list_paired_extensions, title_of
    from hirocli.domain.people import list_people

    people = list_people(workspace_path)
    return _once_each([
        *(c["name"] for c in list_characters_detailed(workspace_path)),
        *(name for p in people for name in (p.name, p.calls_them)),
        *(title_of(app) for app in list_paired_extensions(workspace_path)),
    ])


def gather(prefs: "VoiceHintsPreferences", languages: Iterable[str], names: list[str]) -> Hints:
    """The saved hints with the profile's ``languages`` and the names Hiro knows, less the ones taken out. A language
    no longer listed is ignored."""
    off = {" ".join(n.split()).casefold() for n in prefs.names_off}
    return Hints(
        languages=tuple(BY_CODE[code] for code in dict.fromkeys(languages) if code in BY_CODE),
        terms=tuple(_once_each([*(n for n in names if n.casefold() not in off), *prefs.words])),
        free_text=prefs.free_text.strip(),
    )


def current(workspace_path: Path) -> Hints:
    from hirocli.domain.preferences import picked_listen_profile
    from hirocli.runtime.preferences_runtime import preferences_runtime_for

    prefs = preferences_runtime_for(workspace_path).current
    profile = picked_listen_profile(prefs)
    return gather(prefs.llm.voice_hints, profile.languages if profile is not None else (), known_names(workspace_path))
