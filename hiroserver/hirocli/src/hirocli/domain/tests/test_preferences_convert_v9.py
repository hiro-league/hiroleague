"""The one-time preferences v8 → v9 conversion: speech to text on a transcription profile (``convert_v9``)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.preferences import load_preferences, picked_listen_profile, preferences_file
from hirocli.domain.preferences.convert_v9 import convert_preferences_v8_to_v9

V8 = {
    "version": 8,
    "llm": {
        "default_stt": "google:gemini-transcribe-1",
        "stt_max_cost_day": 2.5,
        "voice_hints": {"languages": ["ar-EG", "en-US"], "names_off": ["Sam"], "words": ["Frigate"], "free_text": "x"},
    },
}


def _loaded(ws: Path, data: dict[str, Any]) -> Any:
    ws.mkdir()
    preferences_file(ws).write_text(json.dumps(data), encoding="utf-8")
    return load_preferences(ws)


def test_the_model_the_limit_and_the_languages_become_one_profile_and_the_rest_stays(tmp_path: Path) -> None:
    prefs = _loaded(tmp_path / "ws", V8)
    profile = picked_listen_profile(prefs)
    # Its calls were counted under "listen": today's spending and the history stay with it
    assert prefs.version == 9 and prefs.llm.listen_profile == "listen" and profile is not None
    assert (profile.label, profile.model, profile.languages, profile.max_cost_day) == (
        "Transcription", "google:gemini-transcribe-1", ["ar-EG", "en-US"], 2.5)
    hints = prefs.llm.voice_hints
    assert (hints.names_off, hints.words, hints.free_text) == (["Sam"], ["Frigate"], "x")
    saved = json.loads(preferences_file(tmp_path / "ws").read_text(encoding="utf-8"))
    assert saved["version"] == 9 and not {"default_stt", "stt_max_cost_day"} & saved["llm"].keys()
    assert load_preferences(tmp_path / "ws") == prefs  # converted once


@pytest.mark.parametrize("model", [None, "", "no-provider"])
def test_with_no_usable_model_voice_messages_stay_unheard_and_the_log_says_what_is_left_out(
        tmp_path: Path, model: str | None, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    prefs = _loaded(tmp_path / "ws", {**V8, "llm": {**V8["llm"], "default_stt": model}})
    assert prefs.llm.listen_profile is None and prefs.listen.profiles == {}
    assert prefs.llm.voice_hints.words == ["Frigate"]
    assert "no transcription profile; languages left out: ar-EG, en-US" in caplog.text


def test_a_file_with_none_of_it_and_the_input_are_left_alone() -> None:
    before = json.dumps(V8, sort_keys=True)
    out, _ = convert_preferences_v8_to_v9(V8)
    assert json.dumps(V8, sort_keys=True) == before and out["version"] == 9
    assert convert_preferences_v8_to_v9({"version": 8})[0] == {"version": 9}
