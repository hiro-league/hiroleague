"""The one-time preferences v5 → v6 conversion: every voice profile speaks with Gemini (``convert_v6``).

OpenAI retires its speech models on January 6, 2027; a profile left on one would fail every spoken reply after it.
"""

from __future__ import annotations

import json
from pathlib import Path

from hirocli.domain.preferences import load_preferences, preferences_file
from hirocli.domain.preferences.convert_v6 import convert_preferences_v5_to_v6

V5 = {
    "version": 5,
    "voice": {
        "profiles": {
            "door": {
                "label": "Door alert", "model": "openai:gpt-4o-mini-tts", "voice": "sage", "voice_label": "Sage",
                "style": "Brisk.", "speed": 1.1,
            },
            "old-hd": {"label": "Old HD", "model": "openai:tts-1-hd", "voice": "onyx", "speed": 1.0},
            "hiro": {
                "label": "Hiro's voice", "model": "google:gemini-3.8-flash-tts", "voice": "voice_abc",
                "voice_label": "Hiro", "style": "Warm.", "speed": 1.0,
            },
        },
        "uses": {"home:speak": "door"},
        "hiro_profile": "hiro",
    },
}


def test_an_openai_voice_profile_moves_to_gemini_and_keeps_its_id_name_and_style(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    preferences_file(ws).write_text(json.dumps(V5), encoding="utf-8")

    prefs = load_preferences(ws)

    assert prefs.version == 7  # converted on to v7 in the same load
    door = prefs.voice.profiles["door"]
    assert (door.label, door.model, door.voice, door.voice_label, door.style) == (
        "Door alert", "google:gemini-3.8-flash-tts", "kore", "Kore", "Brisk."
    )
    assert prefs.voice.profiles["old-hd"].model == "google:gemini-3.8-flash-tts"
    # A Gemini profile is left as it was, and what points at the profiles still does.
    hiro = prefs.voice.profiles["hiro"]
    assert (hiro.model, hiro.voice, hiro.style) == ("google:gemini-3.8-flash-tts", "voice_abc", "Warm.")
    assert prefs.voice.uses == {"home:speak": "door"} and prefs.voice.hiro_profile == "hiro"
    # Saved as v6, with no OpenAI model and no speed left anywhere.
    saved = json.loads(preferences_file(ws).read_text(encoding="utf-8"))
    assert saved["version"] == 7
    assert all(not p["model"].startswith("openai:") and "speed" not in p for p in saved["voice"]["profiles"].values())


def test_the_summary_names_each_profile_moved_and_the_input_is_not_changed() -> None:
    before = json.dumps(V5, sort_keys=True)
    out, summary = convert_preferences_v5_to_v6(V5)
    assert json.dumps(V5, sort_keys=True) == before
    assert summary.moved == {"door": "openai:gpt-4o-mini-tts", "old-hd": "openai:tts-1-hd"}
    assert "door (openai:gpt-4o-mini-tts)" in summary.line()
    assert out["version"] == 6


def test_a_file_with_no_voices_converts_with_nothing_moved() -> None:
    out, summary = convert_preferences_v5_to_v6({"version": 5})
    assert out == {"version": 6} and summary.moved == {}
    assert summary.line() == "no voice profile was on OpenAI"
