"""The voice hints: which names go, what each model gets, and a message heard even when its hints can't be used."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.people import add_person
from hirocli.domain.preferences.models_llm import VoiceHintsPreferences
from hirocli.runtime.preferences_runtime import preferences_runtime_for
from hirocli.services.stt import create_stt_service, provider_class
from hirocli.services.stt.gemini_provider import _TRANSCRIPTION_PROMPT, GeminiSTTProvider
from hirocli.services.stt.hints import Hints, current, gather, known_names
from hirocli.services.stt.languages import BY_CODE, LANGUAGES
from hirocli.services.stt.openai_provider import OpenAISTTProvider
from hirocli.services.stt.provider import ModelInfo, STTProvider, TranscriptionResult
from hirocli.services.stt.service import STTService

HINTS = Hints(languages=(BY_CODE["ar-EG"], BY_CODE["en-US"], BY_CODE["en-GB"]), terms=("Hiro", "Maya"),
              free_text="Two languages in one sentence.")


def test_names_come_from_the_workspace_and_the_ones_taken_out_stay_out(tmp_path: Path) -> None:
    add_person(tmp_path, name="Sam Smith", role_ids=["adult"], calls_them="Sam")
    assert known_names(tmp_path) == ["Hiro", "Sam Smith", "Sam"]
    prefs = VoiceHintsPreferences(names_off=["sam smith"], words=["  Frigate ", "hiro", "", "two\nlines"],
                                  free_text=" x ")
    hints = gather(prefs, ["en-US", "xx", "en-US"], known_names(tmp_path))
    assert hints == Hints(languages=(BY_CODE["en-US"],), terms=("Hiro", "Sam", "Frigate", "two lines"), free_text="x")


def test_a_saved_hint_counts_from_the_next_voice_message(tmp_path: Path) -> None:
    assert current(tmp_path).terms == ("Hiro",)
    preferences_runtime_for(tmp_path).update_many({"llm.voice_hints.words": ["Frigate"], "llm.voice_hints.names_off": ["Hiro"]})
    assert current(tmp_path).terms == ("Frigate",)
    service = create_stt_service(tmp_path)
    assert asyncio.run(service._current_hints()).terms == ("Frigate",)


def test_the_languages_are_the_transcription_profiles_hiro_listens_with(tmp_path: Path) -> None:
    prefs = preferences_runtime_for(tmp_path)
    prefs.update_many({"listen.profiles": {
        "home": {"label": "Home", "model": "google:gemini-transcribe-1", "languages": ["ar-EG"]},
        "work": {"label": "Work", "model": "openai:gpt-transcribe", "languages": ["en-US"]}}})
    assert current(tmp_path).languages == ()  # none is picked
    prefs.update_many({"llm.listen_profile": "home"})
    assert current(tmp_path).languages == (BY_CODE["ar-EG"],)
    prefs.update_many({"listen.profiles.home": {"label": "Home", "model": "google:gemini-transcribe-1",
                                                "languages": ["ar-EG", "en-GB"]}})
    assert current(tmp_path).languages == (BY_CODE["ar-EG"], BY_CODE["en-GB"])


def test_transcribe_1_takes_languages_and_a_vocabulary_and_says_free_text_stays() -> None:
    sent = GeminiSTTProvider.hint_fields("gemini-transcribe-1", HINTS)
    assert sent.fields == {"language_codes": ["ar-EG", "en-US", "en-GB"], "custom_vocabulary": ["Hiro", "Maya"]}
    assert sent.not_sent == ("Free text is not sent: Gemini Transcribe 1 takes none.",)
    assert GeminiSTTProvider.hint_fields("gemini-transcribe-1", Hints()).fields == {}


def test_a_gemini_chat_model_gets_the_hints_after_its_instruction() -> None:
    sent = GeminiSTTProvider.hint_fields("gemini-3.8-flash", HINTS)
    assert sent.fields == {"prompt": "\n".join([
        _TRANSCRIPTION_PROMPT, "Languages: Arabic (Egypt), English (US), English (UK).",
        "Names and words that may come up: Hiro, Maya.", "Two languages in one sentence."])}
    assert GeminiSTTProvider.hint_fields("gemini-3.8-flash", Hints()).fields == {"prompt": _TRANSCRIPTION_PROMPT}


def test_gpt_transcribe_gets_its_own_codes_and_never_a_keyword_it_refuses() -> None:
    hints = Hints(languages=(*HINTS.languages, BY_CODE["ceb"]), terms=("a<b>c", "<>", "Maya"), free_text="x")
    sent = OpenAISTTProvider.hint_fields("gpt-transcribe", hints)
    assert sent.fields == {"languages": ["ar", "en"], "keywords": ["a b c", "Maya"], "prompt": "x"}
    assert sent.not_sent == ("Not sent, since GPT Transcribe doesn't take it: Cebuano.",)
    assert OpenAISTTProvider.hint_fields("gpt-transcribe", Hints()).fields == {}


def test_every_language_is_whole_and_every_speech_model_has_someone_to_ask() -> None:
    assert len(BY_CODE) == len(LANGUAGES) and all(x.code and x.name for x in LANGUAGES)
    assert all(provider_class(m.id) for m in get_model_catalog().list_models(model_kind="stt"))


class _Refused(Exception):
    def __init__(self, status: int) -> None:
        super().__init__("no")
        self.status_code = status


class _Provider(STTProvider):
    """Refuses a request that carries hints with this status; hears "hello" otherwise."""

    name = "fake"

    def __init__(self, status: int = 0) -> None:
        self.status, self.got = status, []

    def is_available(self) -> bool:
        return True

    def supported_models(self) -> list[ModelInfo]:
        return [ModelInfo("m", "fake", "M")]

    async def transcribe(self, audio_bytes: bytes, *, model: str | None = None, hints: Hints = Hints(), **_: Any) -> TranscriptionResult:
        self.got.append(hints)
        if hints and self.status:
            raise _Refused(self.status)
        return TranscriptionResult(text="hello")


def test_hints_the_model_refuses_never_cost_the_voice_message(caplog: pytest.LogCaptureFixture) -> None:
    provider = _Provider(400)
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(STTService([provider], hints=lambda: HINTS).transcribe("aGVsbG8=")).text == "hello"
    assert provider.got == [HINTS, Hints()]
    assert "asking again without the voice hints" in caplog.text


def test_any_other_failure_is_not_sent_again() -> None:
    provider = _Provider(500)
    with pytest.raises(_Refused):
        asyncio.run(STTService([provider], hints=lambda: HINTS).transcribe("aGVsbG8="))
    assert provider.got == [HINTS]


def test_hints_that_cannot_be_read_are_left_out(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> Hints:
        raise OSError("disk")

    provider = _Provider()
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(STTService([provider], hints=broken).transcribe("aGVsbG8=")).text == "hello"
    assert provider.got == [Hints()]
    assert "The voice hints couldn't be read" in caplog.text
