"""STTService — model-centric speech-to-text orchestrator.

Aggregates multiple STTProvider instances into a single interface. Callers
think in terms of model IDs; the provider is resolved automatically.

Usage
-----
    from hirocli.services.stt import STTService, OpenAISTTProvider, GeminiSTTProvider

    stt = STTService(providers=[OpenAISTTProvider(), GeminiSTTProvider()])

    # Async (adapter pipeline, agent tools):
    transcript = await stt.transcribe(source)
    transcript = await stt.transcribe(source, model="gemini-3.1-flash-lite")

    # Sync (CLI tools):
    transcript = stt.transcribe_sync(source)

    # Introspection:
    for m in stt.list_models():
        print(m.model_id, m.display_name)

Configuration
-------------
    The default STT model is resolved from preferences.json via resolve_stt_model().
    Callers that construct STTService pass default_model explicitly;
    the service itself does not read env vars or config files.

    OPENAI_API_KEY      Enables OpenAISTTProvider.
    GOOGLE_API_KEY /
    GEMINI_API_KEY      Enables GeminiSTTProvider.
"""

from __future__ import annotations

import asyncio
import base64
import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hiro_commons.log import Logger

from ...domain.preferences.defaults import LISTEN_PROFILE_ID
from ..ai_ask.gate import Payer
from .hints import Hints
from .provider import ModelInfo, STTProvider, TranscriptionResult

log = Logger.get("STT.SERVICE")

# Speech to text has one model and no AI profile: its calls are filed, and limited, under its own daily limit
# (``llm.stt_max_cost_day``), as the gate reads a profile's.
LISTEN_PAYER = Payer("voice_notes", "listen", LISTEN_PROFILE_ID, "Speech to text")


class STTService:
    """Model-centric speech-to-text service.

    On construction, each provider is asked whether it is available.
    Only available providers contribute models to the registry. Unavailable
    providers (missing API key, missing SDK) are silently skipped.
    """

    def __init__(
        self,
        providers: list[STTProvider] | None = None,
        default_model: str | None = None,
        *,
        workspace_path: Path | None = None,
        catalog_providers: dict[str, str] | None = None,
        hints: Callable[[], Hints] | None = None,
    ) -> None:
        # The voice hints, read at each transcription (none: a test, nothing hinted)
        self._hints = hints
        # The AI gate counts each transcription in this workspace's AI usage (none: a test, nothing counted), under
        # the catalog's provider id for each provider's name ("gemini" speaks for the catalog's "google").
        self._workspace_path = workspace_path
        self._catalog_providers = dict(catalog_providers or {})
        # Keep accepted providers visible so factory tests can verify credential injection.
        self.providers: list[STTProvider] = []
        self._model_to_provider: dict[str, STTProvider] = {}
        self._models: list[ModelInfo] = []

        for provider in (providers or []):
            if not provider.is_available():
                log.debug("STT provider not available, skipping", provider=provider.name)
                continue
            self.providers.append(provider)
            for model_info in provider.supported_models():
                self._model_to_provider[model_info.model_id] = provider
                self._models.append(model_info)
            log.info(
                f"✅ STT provider loaded: {provider.name}",
                models=[m.model_id for m in provider.supported_models()],
            )

        # Default model is passed in by the caller (resolved from preferences.json).
        # No env var lookup — preferences is the single source of truth.
        if default_model and default_model in self._model_to_provider:
            self._default_model: str | None = default_model
        elif self._models:
            self._default_model = self._models[0].model_id
        else:
            self._default_model = None

        if self._default_model:
            log.info(f"STT default model: {self._default_model}")
        else:
            log.warning("No STT providers available — transcription disabled")

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """Return True when at least one provider is loaded."""
        return bool(self._model_to_provider)

    def list_models(self) -> list[ModelInfo]:
        """Return all models from all available providers."""
        return list(self._models)

    # ------------------------------------------------------------------
    # Transcription
    # ------------------------------------------------------------------

    async def transcribe(
        self,
        source: str,
        *,
        model: str | None = None,
        mime_type: str = "audio/mp4",
        audio_seconds: float | None = None,
        allow_url: bool = False,
        **kwargs: object,
    ) -> TranscriptionResult:
        """Transcribe audio and return the transcript + usage metadata.

        ``audio_seconds``: the clip's length when the caller knows it, for a model priced by the second (counted
        in AI usage by the gate; not sent to the provider).

        ``source`` may be:
          - A URL (``http://`` or ``https://``), only with ``allow_url`` (the transcribe command: Ground B, a voice
            message's address made the core fetch any address on the house's network)
          - A data URI (``data:<mime>;base64,...``)
          - A raw base64-encoded string

        ``model`` selects a specific model (must be one from list_models()).
        When omitted, the default model is used.

        ``mime_type`` declares the audio format (e.g. ``"audio/mp4"``,
        ``"audio/webm"``). Forwarded to the provider so it can inform the
        upstream API about the actual encoding.

        The workspace's voice hints go with the audio. Extra keyword arguments are forwarded to the provider.
        """
        if not source:
            raise ValueError("Audio source is empty")

        effective_model = model or self._default_model
        if not effective_model:
            raise RuntimeError(
                "No STT providers are available. "
                "Set OPENAI_API_KEY or GOOGLE_API_KEY to enable transcription."
            )

        provider = self._model_to_provider.get(effective_model)
        if provider is None:
            available = [m.model_id for m in self._models]
            raise ValueError(
                f"Unknown STT model {effective_model!r}. "
                f"Available: {available}"
            )

        log.info(
            "Transcribe request",
            model=effective_model,
            provider=provider.name,
            mime_type=mime_type,
            source_len=len(source),
        )
        audio_bytes = _resolve_audio_bytes(source, allow_url=allow_url)
        log.debug("Audio bytes resolved", byte_count=len(audio_bytes))
        if self._workspace_path is not None:
            # Speech to text's daily limit (llm.stt_max_cost_day) is checked before the provider: GateLimitReached.
            # Off the loop: it reads AI usage.
            from ..ai_ask.gate import check

            await asyncio.to_thread(check, self._workspace_path, LISTEN_PAYER, "api")
        hints = await self._current_hints()
        started = time.monotonic()
        try:
            try:
                result = await provider.transcribe(
                    audio_bytes, model=effective_model, mime_type=mime_type, hints=hints, **kwargs,
                )
            except Exception as exc:
                if not (hints and _refused(exc)):
                    raise
                # A hint the model doesn't accept must not cost the person their voice message. A refused request was
                # never transcribed, so it isn't paid twice.
                log.warning("⚠️ The voice message model refused the request: asking again without the voice hints",
                            model=effective_model, error=str(exc))
                result = await provider.transcribe(audio_bytes, model=effective_model, mime_type=mime_type, **kwargs)
        except Exception:
            self._count(provider, effective_model, started, audio_seconds, None, failed=True)
            raise
        self._count(provider, effective_model, started, audio_seconds, result)
        log.info(
            "Transcribe result",
            model=effective_model,
            transcript_len=len(result.text),
            is_empty=not result.text.strip(),
        )
        return result

    async def _current_hints(self) -> Hints:
        """The voice hints as they are now. Unread ones are left out: the voice message is heard all the same."""
        if self._hints is None:
            return Hints()
        try:
            hints = await asyncio.to_thread(self._hints)
        except (OSError, sqlite3.Error, ValueError) as exc:
            log.warning("⚠️ The voice hints couldn't be read: the voice message goes without them", error=str(exc))
            return Hints()
        log.debug("Voice hints", languages=len(hints.languages), terms=len(hints.terms),
                  free_text_chars=len(hints.free_text))
        return hints

    def _count(
        self,
        provider: STTProvider,
        model: str,
        started: float,
        audio_seconds: float | None,
        result: TranscriptionResult | None,
        *,
        failed: bool = False,
    ) -> None:
        """One transcription through the AI gate: counted under speech to text's limit (``LISTEN_PAYER``)."""
        if self._workspace_path is None:
            return
        from ..ai_ask.gate import record

        catalog_id = f"{self._catalog_providers.get(provider.name, provider.name)}:{model}"
        usage = (result.usage_metadata if result is not None else None) or {}
        audio_tokens, output_tokens = int(usage.get("audio_tokens") or 0), int(usage.get("output_tokens") or 0)
        cost: float | None = 0.0
        if not failed:
            from ...domain.model_catalog import get_model_catalog

            estimate = get_model_catalog().estimate_stt_usage_cost(
                provider_id=catalog_id.partition(":")[0], model_id=catalog_id,
                audio_seconds=float(audio_seconds or 0.0), audio_tokens=audio_tokens, output_tokens=output_tokens,
            )
            cost = estimate.estimated_total if estimate.pricing_available else None
        record(
            self._workspace_path, LISTEN_PAYER, kind="transcription", model_id=catalog_id,
            tokens_in=audio_tokens, tokens_out=output_tokens, ms=int((time.monotonic() - started) * 1000),
            cost=cost, result="failed" if failed else "ok",
        )

    def transcribe_sync(self, source: str, **kwargs: object) -> "TranscriptionResult":
        """Synchronous wrapper — safe to call from a tool or non-async context.

        Runs transcribe() in a dedicated thread so an existing event loop in
        the calling thread is not affected.
        """
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(asyncio.run, self.transcribe(source, **kwargs))
            return future.result()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _refused(exc: Exception) -> bool:
    """Whether the provider refused the request itself (a 400 or a 422), under either SDK's name for its status."""
    return (getattr(exc, "status_code", None) or getattr(exc, "code", None)) in (400, 422)


def _resolve_audio_bytes(source: str, *, allow_url: bool = False) -> bytes:
    """Convert a source value (data URI, URL, or raw base64) to raw bytes. A URL is fetched only with ``allow_url``:
    phones and WhatsApp send the audio itself, so a message's address is refused (Ground B)."""
    if source.startswith("data:"):
        _header, encoded = source.split(",", 1)
        return base64.b64decode(encoded)
    if source.startswith("http://") or source.startswith("https://"):
        if not allow_url:
            raise ValueError("A voice message carries its audio, not an address: an address isn't fetched.")
        import urllib.request
        with urllib.request.urlopen(source, timeout=30) as resp:  # noqa: S310
            return resp.read()
    try:
        return base64.b64decode(source)
    except Exception as exc:
        raise ValueError(
            f"Audio source is not a valid data URI, URL, or base64 string "
            f"(got {len(source)} chars, starts with {source[:40]!r})"
        ) from exc
