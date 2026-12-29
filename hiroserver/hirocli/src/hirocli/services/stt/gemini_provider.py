"""Gemini STT provider — audio transcription via Google GenAI SDK.

Models offered (must match the catalog's STT rows, ``model_kind: stt`` or ``extra_kinds: [stt]``):
  • gemini-3.8-flash       (default) — current Flash; 2.5 Flash auto-routes to newer models Dec 1, 2026
  • gemini-3.5-flash-lite  — cost-efficient, high-volume
  • gemini-transcribe-1    — Google's speech model

The Flash models are chat models that accept audio: we pass the audio bytes as a multimodal Part
alongside a verbatim-transcription instruction via generate_content(). The prompt is tuned to
suppress summarisation and return only the spoken text; the voice hints follow it. Gemini Transcribe 1
takes no instruction, only languages and a vocabulary, through the Interactions API.

The google-genai SDK is imported lazily inside methods so this module can be
imported even when the SDK is not installed (provider will report unavailable).

API key is injected by ``create_stt_service`` (credential store).
"""

from __future__ import annotations

import base64
from typing import Any

from hiro_commons.llm_usage import modality_token_count
from hiro_commons.log import Logger
from hirocli.domain.model_http import ProviderCallPolicy, gemini_single_attempt_http_options

from .hints import HintFields, Hints
from .provider import ModelInfo, STTProvider, TranscriptionResult

log = Logger.get("STT.GEMINI")

_DEFAULT_MODEL = "gemini-3.8-flash"


def _usage_dict(value: Any) -> dict[str, Any] | None:
    """Best-effort conversion of a Gemini ``usage_metadata`` SDK object to a plain dict."""
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(value, attr, None)
        if callable(fn):
            try:
                result = fn()
                if isinstance(result, dict):
                    return result
            except Exception as exc:
                log.debug("Could not read Gemini's usage data this way — trying the next", method=attr, error=str(exc))
                continue
    return None


def _gemini_stt_usage(usage_metadata: Any) -> dict[str, int] | None:
    """Normalize Gemini usage → ``{"audio_tokens", "output_tokens"}`` (None if absent).

    Per ``docs/model_pricing.md``: audio_tokens = AUDIO-modality tokens from
    ``promptTokensDetails``; output_tokens = ``candidatesTokenCount``.
    """
    data = _usage_dict(usage_metadata)
    if not data:
        return None
    audio_tokens = int(
        modality_token_count(
            data,
            detail_keys=("promptTokensDetails", "prompt_tokens_details"),
            modality="AUDIO",
        )
        or 0
    )
    output_tokens = int(data.get("candidatesTokenCount") or data.get("candidates_token_count") or 0)
    if not audio_tokens and not output_tokens:
        return None
    return {"audio_tokens": audio_tokens, "output_tokens": output_tokens}


def _interaction_usage(usage: Any) -> dict[str, int] | None:
    """The same for the Interactions API: a transcription's input is its audio, and its hints at the same price."""
    data = _usage_dict(usage) or {}
    audio_tokens, output_tokens = int(data.get("total_input_tokens") or 0), int(data.get("total_output_tokens") or 0)
    if not audio_tokens and not output_tokens:
        return None
    return {"audio_tokens": audio_tokens, "output_tokens": output_tokens}


def _interaction_audio_type(mime_type: str) -> str:
    """The audio type as the Interactions API lists it: no codec after it, and an MP4 recording is ``audio/m4a``."""
    base = mime_type.split(";", 1)[0].strip().lower()
    return "audio/m4a" if base in ("audio/mp4", "audio/x-m4a") else base


_TRANSCRIPTION_PROMPT = (
    "Transcribe the following audio clip verbatim. "
    "Return only the spoken words — no summaries, no commentary, no timestamps. "
    "If the audio is silent or contains no speech, return an empty string."
)

# Model IDs must match the actual Gemini API model codes exactly. The STT service routes a model
# to its provider through this list, so it must mirror the catalog's STT-capable Gemini rows.
_MODELS: list[ModelInfo] = [
    ModelInfo(
        model_id="gemini-3.8-flash",
        provider="gemini",
        display_name="Gemini 3.8 Flash",
    ),
    ModelInfo(
        model_id="gemini-3.5-flash-lite",
        provider="gemini",
        display_name="Gemini 3.5 Flash-Lite",
    ),
    ModelInfo(
        model_id="gemini-transcribe-1",
        provider="gemini",
        display_name="Gemini Transcribe 1",
    ),
]

# The speech models, asked through the Interactions API; the others are chat models (module notes).
_SPEECH_MODELS = frozenset({"gemini-transcribe-1"})


class GeminiSTTProvider(STTProvider):
    """Speech-to-text via Google Gemini: generate_content(), or the Interactions API for a speech model.

    Uses the async google-genai client directly.
    Retries on transient errors with exponential backoff.
    """

    def __init__(
        self, *, api_key: str | None = None, policy: ProviderCallPolicy | None = None
    ) -> None:
        self._api_key = api_key
        # Workspace timeout/retry policy (llm.request_timeout_s / max_retries); was a fixed 4
        # tenacity attempts stacked on the SDK's own retries, with no timeout on Gemini.
        self._policy = policy or ProviderCallPolicy()

    @property
    def name(self) -> str:
        return "gemini"

    def is_available(self) -> bool:
        if not self._api_key:
            return False
        try:
            import google.genai  # noqa: F401
            return True
        except ImportError:
            return False

    def supported_models(self) -> list[ModelInfo]:
        return list(_MODELS)

    @classmethod
    def hint_fields(cls, model: str, hints: Hints) -> HintFields:
        """A speech model's own fields, or, for a chat model, the whole instruction with the hints after it."""
        if model in _SPEECH_MODELS:
            fields: dict[str, list[str] | str] = {
                "language_codes": [lang.code for lang in hints.languages],
                "custom_vocabulary": list(hints.terms),
            }
            return HintFields(
                fields={name: value for name, value in fields.items() if value},
                not_sent=("Free text is not sent: Gemini Transcribe 1 takes none.",) if hints.free_text else (),
            )
        lines = [_TRANSCRIPTION_PROMPT]
        if hints.languages:
            lines.append(f"Languages: {', '.join(lang.name for lang in hints.languages)}.")
        if hints.terms:
            lines.append(f"Names and words that may come up: {', '.join(hints.terms)}.")
        if hints.free_text:
            lines.append(hints.free_text)
        return HintFields(fields={"prompt": "\n".join(lines)})

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        model: str | None = None,
        mime_type: str = "audio/mp4",
        hints: Hints = Hints(),
        **kwargs: object,
    ) -> str:
        """Transcribe audio bytes using Gemini.

        Args:
            audio_bytes: Raw audio data.
            model:       One of the model_ids from supported_models(). Defaults to
                         gemini-3.8-flash.
            mime_type:   MIME type of the audio data (e.g. "audio/mp4",
                         "audio/webm"). Passed to Gemini's Part.from_bytes().
            hints:       What to expect in the audio (``hint_fields``).
        """
        from google import genai
        from google.genai import types
        from tenacity import retry, stop_after_attempt, wait_exponential

        effective_model = model or _DEFAULT_MODEL
        hinted = self.hint_fields(effective_model, hints).fields
        speech = effective_model in _SPEECH_MODELS

        # Policy timeout; the SDK's own retry is off — the tenacity wrapper below is the one layer.
        http_options = gemini_single_attempt_http_options(self._policy)
        if speech:
            http_options.retry_options.attempts = 0  # the Interactions API reads it as retries, not attempts
        client = genai.Client(api_key=self._api_key, http_options=http_options)

        log.info(
            "Transcribing via Gemini",
            model=effective_model,
            mime_type=mime_type,
            bytes=len(audio_bytes),
        )

        @retry(
            reraise=True,
            wait=wait_exponential(min=1, max=20, multiplier=2),
            stop=stop_after_attempt(self._policy.attempts),
        )
        async def _call():
            if speech:
                return await client.aio.interactions.create(
                    model=effective_model,
                    input=[{
                        "type": "audio",
                        "data": base64.b64encode(audio_bytes).decode(),
                        "mime_type": _interaction_audio_type(mime_type),
                    }],
                    **({"generation_config": {"transcription_config": hinted}} if hinted else {}),
                    store=False,  # Google keeps an interaction for weeks otherwise: a voice message is the family's
                )
            return await client.aio.models.generate_content(
                model=effective_model,
                contents=[
                    hinted["prompt"],
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                ],
            )

        response = await _call()
        transcript = ((response.output_text if speech else response.text) or "").strip()
        log.info("Transcription complete", model=effective_model, chars=len(transcript))
        return TranscriptionResult(
            text=transcript,
            model=effective_model,
            provider="gemini",
            usage_metadata=(
                _interaction_usage(getattr(response, "usage", None))
                if speech
                else _gemini_stt_usage(getattr(response, "usage_metadata", None))
            ),
        )
