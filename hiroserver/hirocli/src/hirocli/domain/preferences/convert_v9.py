"""One-time conversion of ``preferences.json`` v8 → v9: speech to text on a transcription profile.

In v8 the model Hiro listens with, its daily limit and the languages to expect were three loose settings
(``llm.default_stt``, ``llm.stt_max_cost_day``, ``llm.voice_hints.languages``). From v9 they are one transcription
profile (``listen.profiles``), which ``llm.listen_profile`` points at. Runs from ``load_preferences`` on the RAW JSON,
before validation, when ``version < 9`` (after the older conversions); a v9 file is never touched.

Nothing runs differently after the upgrade. The profile is named ``LISTEN_PROFILE_ID``, the id its calls were already
counted under, so what was spent today still counts against its limit and the AI usage page keeps its history. With no
model picked, voice messages weren't heard and still aren't: there is no profile, and the limit and the languages have
nothing to go on; the summary line says so when languages were picked. The caller validates the result, saves it as
version 9 and logs one summary line.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .defaults import LISTEN_LABEL, LISTEN_PROFILE_ID
from .jobs import unique_profile_id

V9 = 9


@dataclass
class ListenConversionSummary:
    """What the conversion did (one INFO line from the caller)."""

    profile: str | None = None  # the profile made; None = no model was picked
    model: str = ""
    languages_left: list[str] = field(default_factory=list)  # picked with no model: no profile to hold them

    def line(self) -> str:
        if self.profile:
            return f"transcription profile {self.profile} made on {self.model}"
        words = "no speech-to-text model picked, so no transcription profile"
        return f"{words}; languages left out: {', '.join(self.languages_left)}" if self.languages_left else words


def convert_preferences_v8_to_v9(data: dict[str, Any]) -> tuple[dict[str, Any], ListenConversionSummary]:
    """Convert the raw v8 dict (a copy is returned; ``data`` is not changed). See the module notes."""
    summary = ListenConversionSummary()
    out: dict[str, Any] = json.loads(json.dumps(data))  # deep copy of plain JSON
    out["version"] = V9
    llm = out.get("llm")
    if not isinstance(llm, dict):
        return out, summary  # nothing was picked, or validation reports it
    model = llm.pop("default_stt", None)
    limit = llm.pop("stt_max_cost_day", None)
    hints = llm.get("voice_hints")
    languages = (hints.pop("languages", None) if isinstance(hints, dict) else None) or []

    provider, _, name = model.strip().partition(":") if isinstance(model, str) else ("", "", "")
    if not provider or not name.strip():  # none, or an id no provider could be found for: it was never heard with
        summary.languages_left = list(languages)
        return out, summary
    profiles = out.setdefault("listen", {}).setdefault("profiles", {})
    pid = unique_profile_id(profiles, LISTEN_PROFILE_ID)
    profiles[pid] = {"label": LISTEN_LABEL, "model": model.strip(), "languages": languages}
    if limit is not None:
        profiles[pid]["max_cost_day"] = limit
    llm["listen_profile"] = pid
    summary.profile, summary.model = pid, model.strip()
    return out, summary


__all__ = ["V9", "ListenConversionSummary", "convert_preferences_v8_to_v9"]
