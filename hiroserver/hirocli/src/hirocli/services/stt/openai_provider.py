"""OpenAI STT provider — direct AsyncOpenAI integration.

Models offered:
  • gpt-transcribe (default) — OpenAI's current file transcription model ($0.0045/min). It
    replaced gpt-4o-transcribe / -mini / -diarize and whisper-1, which shut down Feb 26, 2027.

The openai SDK is imported lazily inside methods so this module can be imported
even when the openai package is not installed (provider will report unavailable).

API key is injected by ``create_stt_service`` (credential store).

Supported audio formats: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm (max 25 MB).
The API infers the format from the filename extension on the uploaded BytesIO.
"""

from __future__ import annotations

import io
import re
from typing import Any

from hiro_commons.log import Logger
from hirocli.domain.model_http import ProviderCallPolicy

from .hints import HintFields, Hints
from .provider import ModelInfo, STTProvider, TranscriptionResult

log = Logger.get("STT.OPENAI")

_DEFAULT_MODEL = "gpt-transcribe"


def _openai_stt_usage(usage: Any) -> dict[str, int] | None:
    """Normalize OpenAI transcription usage → ``{"audio_tokens", "output_tokens"}`` (None if absent).

    Per ``docs/model_pricing.md``: audio_tokens = ``usage.input_token_details.audio_tokens``,
    output_tokens = ``usage.output_tokens``. Handles both SDK objects and dicts.
    """
    if usage is None:
        return None

    def _get(obj: Any, key: str) -> Any:
        return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)

    details = _get(usage, "input_token_details")
    audio_tokens = int(_get(details, "audio_tokens") or 0) if details is not None else 0
    output_tokens = int(_get(usage, "output_tokens") or 0)
    if not audio_tokens and not output_tokens:
        return None
    return {"audio_tokens": audio_tokens, "output_tokens": output_tokens}

_MIME_TO_EXT: dict[str, str] = {
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".m4a",
    "audio/x-aac": ".m4a",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/flac": ".flac",
}


def _ext_for_mime(mime_type: str | None) -> str:
    """Map an audio MIME type to the filename extension OpenAI infers from.

    Browsers (e.g. Chrome's MediaRecorder) send parameterized MIME strings such
    as ``audio/webm;codecs=opus``. A naive dict lookup misses, falls through to
    ``.m4a``, and OpenAI then tries to parse WebM/Opus bytes as MP4 — returning
    400 "Audio file might be corrupted or unsupported". Strip parameters and
    fall back to substring matching for resilience.
    """
    base = (mime_type or "").split(";", 1)[0].strip().lower()
    if not base:
        return ".m4a"
    if base in _MIME_TO_EXT:
        return _MIME_TO_EXT[base]
    if "webm" in base:
        return ".webm"
    if "ogg" in base:
        return ".ogg"
    if "wav" in base:
        return ".wav"
    if "flac" in base:
        return ".flac"
    if "mp3" in base or "mpeg" in base or "mpga" in base:
        return ".mp3"
    if "mp4" in base or "m4a" in base or "aac" in base:
        return ".m4a"
    return ".m4a"

_MODELS: list[ModelInfo] = [
    ModelInfo(
        model_id="gpt-transcribe",
        provider="openai",
        display_name="GPT Transcribe",
    ),
]


# OpenAI refuses the whole request for a keyword holding one of these
_KEYWORD_REFUSED = re.compile(r"[<>\r\n]+")


class OpenAISTTProvider(STTProvider):
    """Speech-to-text via OpenAI /audio/transcriptions endpoint.

    Uses AsyncOpenAI directly — no LangChain wrapper, no thread-pool hacks.
    Retries on transient RateLimitError / APIError with exponential backoff.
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
        return "openai"

    def is_available(self) -> bool:
        if not self._api_key:
            return False
        try:
            import openai  # noqa: F401
            return True
        except ImportError:
            return False

    def supported_models(self) -> list[ModelInfo]:
        return list(_MODELS)

    @classmethod
    def hint_fields(cls, model: str, hints: Hints) -> HintFields:
        """gpt-transcribe's own fields: ``languages`` (a list; never ``language`` beside it), ``keywords`` for literal
        terms, ``prompt`` for free text. Only what is set is there: the SDK marks unset ones ``Omit``, never null."""
        fields: dict[str, list[str] | str] = {
            "languages": list(dict.fromkeys(lang.iso for lang in hints.languages if lang.iso)),
            "keywords": [k for term in hints.terms if (k := _KEYWORD_REFUSED.sub(" ", term).strip())],
            "prompt": hints.free_text,
        }
        unknown = [lang.name for lang in hints.languages if not lang.iso]
        return HintFields(
            fields={name: value for name, value in fields.items() if value},
            not_sent=(f"Not sent, since GPT Transcribe doesn't take it: {', '.join(unknown)}.",) if unknown else (),
        )

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        model: str | None = None,
        mime_type: str = "audio/mp4",
        hints: Hints = Hints(),
        **kwargs: object,
    ) -> str:
        """Transcribe audio bytes via the OpenAI transcriptions endpoint.

        Args:
            audio_bytes: Raw audio data.
            model:       One of the model_ids from supported_models(). Defaults to
                         gpt-transcribe.
            mime_type:   MIME type of the audio data. Mapped to a filename extension
                         so OpenAI can infer the format correctly.
            hints:       What to expect in the audio (``hint_fields``).
        """
        from openai import AsyncOpenAI, APIError, RateLimitError
        from tenacity import retry, stop_after_attempt, wait_exponential

        effective_model = model or _DEFAULT_MODEL
        # Policy timeout; SDK retries off (max_retries=0) — the tenacity wrapper below retries.
        client = AsyncOpenAI(
            api_key=self._api_key, timeout=self._policy.timeout_s, max_retries=0
        )

        ext = _ext_for_mime(mime_type)
        audio_file = io.BytesIO(audio_bytes)
        audio_file.name = f"audio{ext}"

        log.info(
            "Transcribing via OpenAI",
            model=effective_model,
            mime_type=mime_type,
            filename=audio_file.name,
            bytes=len(audio_bytes),
        )

        @retry(
            reraise=True,
            wait=wait_exponential(min=1, max=20, multiplier=2),
            stop=stop_after_attempt(self._policy.attempts),
            retry=lambda exc: isinstance(exc, (RateLimitError, APIError)),
        )
        async def _call():
            return await client.audio.transcriptions.create(
                file=audio_file, model=effective_model, **self.hint_fields(effective_model, hints).fields,
            )

        resp = await _call()
        transcript = resp.text
        log.info("Transcription complete", model=effective_model, chars=len(transcript))
        return TranscriptionResult(
            text=transcript,
            model=effective_model,
            provider="openai",
            # Token usage when the API reports it; gpt-transcribe is billed per minute, so a
            # duration-only usage falls back to the catalog per_second rate.
            usage_metadata=_openai_stt_usage(getattr(resp, "usage", None)),
        )
