"""Speech-to-text provider package.

Public API
----------
    STTProvider     — ABC for all STT providers
    ModelInfo       — dataclass describing a single model
    STTService      — orchestrator that aggregates providers and routes by model ID
    OpenAISTTProvider — OpenAI gpt-transcribe
    GeminiSTTProvider — Google Gemini multimodal transcription
    create_stt_service — factory that builds an STTService from workspace preferences
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from hiro_commons.log import Logger

from .gemini_provider import GeminiSTTProvider
from .openai_provider import OpenAISTTProvider
from .provider import ModelInfo, STTProvider, TranscriptionResult
from .service import STTService

if TYPE_CHECKING:
    from hirocli.domain.preferences import WorkspacePreferences

__all__ = [
    "STTProvider",
    "ModelInfo",
    "TranscriptionResult",
    "STTService",
    "OpenAISTTProvider",
    "GeminiSTTProvider",
    "create_stt_service",
]

_log = Logger.get("STT")

# Catalog provider_id → STT implementation (API key from credential store via factory).
_PROVIDER_MAP: dict[str, type[STTProvider]] = {
    "openai": OpenAISTTProvider,
    "google": GeminiSTTProvider,
    "google_genai": GeminiSTTProvider,
    "gemini": GeminiSTTProvider,
}


def provider_class(model_id: str) -> tuple[type[STTProvider], str] | None:
    """Who transcribes with this catalog model, and the model's name there; None for one no provider here speaks for."""
    provider_id, _, model = model_id.partition(":")
    cls = _PROVIDER_MAP.get(provider_id)
    return (cls, model) if cls is not None else None


def create_stt_service(
    workspace_path: Path,
    *,
    prefs: "WorkspacePreferences | None" = None,
) -> STTService:
    """Build an STTService from workspace preferences.

    Moved here from server_process.py so the STT package owns its own
    construction logic.
    """
    from hirocli.domain.credential_store import CredentialStore
    from hirocli.domain.model_catalog import get_model_catalog
    from hirocli.domain.model_http import ProviderCallPolicy
    from hirocli.domain.preferences import load_preferences, resolve_stt_model
    from hirocli.domain.workspace import workspace_id_for_path

    from ..ai_ask.gate import profile_payer
    from . import hints
    from .service import USE

    prefs = prefs or load_preferences(workspace_path)
    wid = workspace_id_for_path(workspace_path)
    store = CredentialStore(workspace_path, wid) if wid is not None else None
    stt_model_id = resolve_stt_model(prefs, workspace_path, credential_store=store)

    default_model: str | None = None
    providers: list[STTProvider] = []
    catalog_providers: dict[str, str] = {}

    if stt_model_id is not None:
        spec = get_model_catalog().get_model(stt_model_id)
        if spec is None:
            _log.warning("STT model id not in catalog", model_id=stt_model_id)
        else:
            cls = _PROVIDER_MAP.get(spec.provider_id)
            if cls is None:
                _log.warning(
                    "Unknown STT provider in catalog for preferences",
                    provider_id=spec.provider_id,
                )
            else:
                default_model = stt_model_id.split(":", 1)[1]
                key = store.get_api_key(spec.provider_id) if store else None
                # Workspace timeout/retry policy (llm.request_timeout_s / max_retries).
                providers = [cls(api_key=key, policy=ProviderCallPolicy.from_prefs(prefs))]
                catalog_providers = {p.name: spec.provider_id for p in providers}

    return STTService(
        providers=providers,
        default_model=default_model,
        workspace_path=workspace_path,
        catalog_providers=catalog_providers,
        hints=lambda: hints.current(workspace_path),
        payer=profile_payer(prefs, "listen", prefs.llm.listen_profile, USE),
    )
