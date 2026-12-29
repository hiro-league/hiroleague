"""Join catalog models with workspace credential state → available models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from .credential_store import CredentialStore, ProviderMetadata
from .model_catalog import (
    ModelCatalog,
    ModelSpec,
    get_model_catalog,
)


# How long a check that passed says "the key works": past it, a key may have been revoked or run out without a word
KEY_WORKS_FOR = timedelta(days=7)
# "" for a provider with no key (a local server)
KeyStatus = Literal["works", "saved", "refused", ""]


def key_status(meta: ProviderMetadata, now: datetime | None = None) -> KeyStatus:
    """What is known of a saved key: its provider took it lately, refused it, or it is only saved."""
    if meta.auth_method != "api_key":
        return ""
    if meta.refused_at:
        return "refused"
    if meta.verified_at and (now or datetime.now(UTC)) - datetime.fromisoformat(meta.verified_at) < KEY_WORKS_FOR:
        return "works"
    return "saved"


def key_ending(key: str | None) -> str:
    """What a page may show of a key, so a person can tell which one it is: its last four characters, and nothing of a
    key so short that four would give much of it away."""
    return key[-4:] if key and len(key) >= 16 else ""


@dataclass
class ConfiguredProviderSummary:
    provider_id: str
    display_name: str
    hosting: str
    auth_method: str
    available_model_count: int
    has_chat: bool
    has_tts: bool
    has_stt: bool
    has_embedding: bool
    has_rerank: bool
    has_decision: bool
    has_image_gen: bool
    key_status: KeyStatus = ""
    key_checked_at: str | None = None  # when its provider last took it or refused it
    key_ending: str = ""  # its last four characters, never more of it


class AvailableModelsService:
    """Catalog models filtered to providers with workspace credentials."""

    def __init__(self, catalog: ModelCatalog, store: CredentialStore) -> None:
        self._catalog = catalog
        self._store = store

    def list_configured_providers(self) -> list[ConfiguredProviderSummary]:
        summaries: list[ConfiguredProviderSummary] = []
        for meta in self._store.list_configured():
            prov = self._catalog.get_provider(meta.provider_id)
            # Hidden providers are suppressed even when credentials are configured (user
            # decision): the Providers page / CLI list must not show them. The credential
            # stays in the store and keeps resolving for existing model selections.
            if prov is None or prov.hidden:
                continue
            models = self._catalog.list_models(provider_id=meta.provider_id)
            has_chat = any(m.supports_kind("chat") for m in models)
            has_tts = any(m.supports_kind("tts") for m in models)
            has_stt = any(m.supports_kind("stt") for m in models)
            has_embedding = any(m.supports_kind("embedding") for m in models)
            has_rerank = any(m.supports_kind("rerank") for m in models)
            has_decision = any(m.supports_kind("decision") for m in models)
            has_image_gen = any(m.supports_kind("image_gen") for m in models)
            summaries.append(
                ConfiguredProviderSummary(
                    provider_id=meta.provider_id,
                    display_name=prov.display_name,
                    hosting=prov.hosting,
                    auth_method=meta.auth_method,
                    available_model_count=len(models),
                    has_chat=has_chat,
                    has_tts=has_tts,
                    has_stt=has_stt,
                    has_embedding=has_embedding,
                    has_rerank=has_rerank,
                    has_decision=has_decision,
                    has_image_gen=has_image_gen,
                    key_status=key_status(meta),
                    key_checked_at=meta.refused_at or meta.verified_at,
                    key_ending=key_ending(self._store.get_api_key(meta.provider_id)),
                )
            )
        return sorted(summaries, key=lambda s: s.provider_id)

    def list_available_models(
        self,
        *,
        model_kind: str | None = None,
        model_class: str | None = None,
    ) -> list[ModelSpec]:
        out: list[ModelSpec] = []
        for m in self._catalog.list_models(model_kind=model_kind, model_class=model_class):
            if self._store.is_configured(m.provider_id):
                out.append(m)
        return out

    def is_model_available(self, model_id: str) -> bool:
        spec = self._catalog.get_model(model_id)
        if spec is None:
            return False
        return self._store.is_configured(spec.provider_id)


def build_available_models_service(
    workspace_path,
    workspace_id: str,
    *,
    store: CredentialStore | None = None,
) -> AvailableModelsService:
    """Convenience: bundled catalog + credential store for a workspace."""
    from pathlib import Path

    ws = Path(workspace_path)
    st = store or CredentialStore(ws, workspace_id)
    return AvailableModelsService(get_model_catalog(), st)
