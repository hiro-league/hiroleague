"""Gemini Transcribe 1 through the Interactions API: what is sent, what is read back, and its price."""

from __future__ import annotations

import asyncio
import base64
from types import SimpleNamespace
from typing import Any

import pytest
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.model_http import ProviderCallPolicy
from hirocli.services.stt import gemini_provider
from hirocli.services.stt.gemini_provider import GeminiSTTProvider, _interaction_audio_type
from hirocli.services.stt.hints import Hints
from hirocli.services.stt.languages import BY_CODE


class _FakeClient:
    """google-genai's client, standing in for a paid provider."""

    made: list["_FakeClient"]
    answer: Any = None

    def __init__(self, *, api_key: str, http_options: Any) -> None:
        self.http_options, self.sent = http_options, []
        self.aio = SimpleNamespace(interactions=SimpleNamespace(create=self._create))
        type(self).made.append(self)

    async def _create(self, **body: Any) -> Any:
        self.sent.append(body)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> type[_FakeClient]:
    from google import genai

    fake = type("Client", (_FakeClient,), {"made": []})
    monkeypatch.setattr(genai, "Client", fake)
    return fake


def _transcribe(mime_type: str = "audio/ogg; codecs=opus", hints: Hints = Hints()) -> Any:
    provider = GeminiSTTProvider(api_key="k", policy=ProviderCallPolicy(timeout_s=30, max_retries=0))
    return asyncio.run(provider.transcribe(b"sound", model="gemini-transcribe-1", mime_type=mime_type, hints=hints))


def test_transcribe_1_gets_the_audio_alone_and_nothing_is_kept_at_google(client: type[_FakeClient]) -> None:
    client.answer = SimpleNamespace(output_text=" hello \n", usage={"total_input_tokens": 250, "total_output_tokens": 4})
    result = _transcribe()
    (made,) = client.made
    assert made.sent == [{
        "model": "gemini-transcribe-1",
        "input": [{"type": "audio", "data": base64.b64encode(b"sound").decode(), "mime_type": "audio/ogg"}],
        "store": False,
    }]
    assert made.http_options.timeout == 30_000
    assert (result.text, result.provider, result.model) == ("hello", "gemini", "gemini-transcribe-1")
    assert result.usage_metadata == {"audio_tokens": 250, "output_tokens": 4}


def test_transcribe_1_gets_the_hints_as_its_transcription_settings(client: type[_FakeClient]) -> None:
    client.answer = SimpleNamespace(output_text="hello", usage=None)
    _transcribe(hints=Hints(languages=(BY_CODE["ar-EG"],), terms=("Hiro",)))
    assert client.made[0].sent[0]["generation_config"] == {
        "transcription_config": {"language_codes": ["ar-EG"], "custom_vocabulary": ["Hiro"]}}


def test_the_sdk_never_sends_a_paid_transcription_again_by_itself(client: type[_FakeClient]) -> None:
    from google.genai._gaos.google_genai import _translate_retry_config

    client.answer = SimpleNamespace(output_text=None, usage=None)
    result = _transcribe()
    assert _translate_retry_config(client.made[0].http_options).max_retries == 0
    assert (result.text, result.usage_metadata) == ("", None)


def test_a_failed_transcription_raises(client: type[_FakeClient]) -> None:
    client.answer = RuntimeError("away")
    with pytest.raises(RuntimeError, match="away"):
        _transcribe()
    assert len(client.made[0].sent) == 1


@pytest.mark.parametrize(("given", "sent"), [
    ("audio/webm;codecs=opus", "audio/webm"), ("audio/mp4", "audio/m4a"), ("audio/m4a", "audio/m4a"), ("audio/wav", "audio/wav"),
])
def test_the_audio_type_is_one_the_api_lists(given: str, sent: str) -> None:
    assert _interaction_audio_type(given) == sent


def test_every_speech_model_the_catalog_lists_is_one_the_provider_knows() -> None:
    known = {m.model_id for m in gemini_provider._MODELS}
    assert known == {m.id.split(":", 1)[1] for m in get_model_catalog().list_models(model_kind="stt") if m.provider_id == "google"}


def test_transcribe_1_is_priced_by_its_tokens() -> None:
    cost = get_model_catalog().estimate_stt_usage_cost(
        provider_id="google", model_id="google:gemini-transcribe-1", audio_tokens=1500, output_tokens=200)
    assert cost.pricing_available and cost.estimated_total == pytest.approx(1500 * 1.25e-6 + 200 * 7.5e-6)
