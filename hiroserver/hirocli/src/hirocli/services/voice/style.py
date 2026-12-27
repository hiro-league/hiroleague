"""What a voice is told before a text: its profile's prompt, filled in. ``{style}`` is the profile's own speaking
style, ``{feeling}`` and ``{action}`` are the reply's. A reply's feeling takes the style's place. The one place these
words are put together. Pure."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ...domain.expression import ACTION_DURING, ACTION_VOICES, FEELINGS, NEUTRAL
from ...domain.preferences import VoiceProfile

_PLACE = re.compile(r"\{(style|feeling|action)\}")
# A feeling held less strongly than the first is "a little" so, one held more strongly than the second "very"
FAINT, STRONG = 0.35, 0.75


def feeling_words(expression: Mapping[str, Any] | None) -> str:
    """A reply's feeling with what it means; "" for a neutral one. A meaning stops at its colon: what follows says when
    to pick the feeling, not how it sounds."""
    felt = expression or {}
    feeling = str(felt.get("feeling") or "")
    if feeling not in FEELINGS or feeling == NEUTRAL:
        return ""
    kept = felt.get("strength")
    strength = float(kept) if isinstance(kept, (int, float)) else (FAINT + STRONG) / 2
    degree = "a little " if strength < FAINT else "very " if strength > STRONG else ""
    return f"{degree}{feeling}, {FEELINGS[feeling].partition(':')[0]}"


def action_words(expression: Mapping[str, Any] | None) -> str:
    """How a reply's action sounds; "" for none. Only an action that plays during the words is heard in them: before
    and after them, it is the face's alone."""
    action = (expression or {}).get("action") or {}
    return ACTION_VOICES.get(str(action.get("name") or ""), "") if action.get("when") == ACTION_DURING else ""


def told(profile: VoiceProfile, expression: Mapping[str, Any] | None = None) -> str:
    """The profile's prompt for a text said with ``expression``. A line whose places are all empty is left out, and so
    is a heading left with nothing under it."""
    feeling = feeling_words(expression)
    # A prompt with no place for the feeling keeps its style: the feeling could not be said instead
    style = "" if feeling and "{feeling}" in profile.prompt else profile.style.strip()
    words = {"style": style, "feeling": feeling, "action": action_words(expression)}
    sections = re.split(r"^(?=#)", profile.prompt, flags=re.MULTILINE)
    return "\n\n".join(text for text in (_filled(section, words) for section in sections) if text)


def _filled(section: str, words: Mapping[str, str]) -> str:
    lines = section.strip().splitlines()
    kept = [line for line in lines if not (places := _PLACE.findall(line)) or any(words[p] for p in places)]
    if len(kept) < len(lines) and not any(line.strip() and not line.startswith("#") for line in kept):
        return ""
    return _PLACE.sub(lambda place: words[place[1]], "\n".join(kept)).strip()
