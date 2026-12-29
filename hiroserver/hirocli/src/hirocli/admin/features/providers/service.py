"""Provider operations for the admin API."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from hirocli.domain.credential_store import CredentialStore, EnvKeysRefused
from hirocli.domain.model_catalog import get_model_catalog
from hirocli.domain.service_keys import KeyNotKept
from hirocli.domain.workspace import resolve_workspace
from hirocli.tools.provider import (
    ProviderAddApiKeyTool,
    ProviderCheckEndpointTool,
    ProviderCheckKeyTool,
    ProviderEnvKeysAddTool,
    ProviderEnvKeysTool,
    ProviderListConfiguredTool,
    ProviderRemoveTool,
    ProviderSetEndpointTool,
)

from hirocli.admin.shared.result import Result
from hiro_commons.log import Logger

log = Logger.get("ADMIN.PROVIDERS")


class ProvidersPageService:
    """Configured providers and credential mutations for the selected workspace."""

    def list_configured(self, workspace_id: str | None) -> Result[list[dict[str, Any]]]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            raw = ProviderListConfiguredTool().execute(workspace=workspace_id)
        except Exception as exc:
            log.warning("⚠️ Providers list failed — HiroAdmin · providers", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))
        return Result.success(list(raw.providers))

    def list_addable_providers(self, workspace_id: str | None) -> Result[list[dict[str, Any]]]:
        """Catalog providers not yet configured (Add-provider dropdown).

        Includes both cloud (API key) and local (HTTP endpoint) providers; the ``auth_method``
        field tells the add dialog which form to render. The synthetic in-process ``local``
        provider is not a catalog row, so it never appears here.
        """
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            entry, _ = resolve_workspace(workspace_id)
            store = CredentialStore(Path(entry.path), entry.id)
            configured = {p.provider_id for p in store.list_configured()}
            cat = get_model_catalog()
            addable: list[dict[str, Any]] = []
            for p in cat.list_providers():
                # Plan tools sign in on the Catalog's AI tabs (plan_sign_in), not with a key or an address.
                if p.id in configured or p.hosting == "plan":
                    continue
                addable.append(
                    {
                        "id": p.id,
                        "display_name": p.display_name,
                        "hosting": p.hosting,
                        # Drives the add dialog's form: API key vs local HTTP endpoint.
                        "auth_method": "local_endpoint" if p.hosting == "local" else "api_key",
                        "default_base_url": p.default_base_url,
                        # Cloudflare-style: the add dialog shows an extra account-id input.
                        "requires_account_id": p.requires_account_id,
                    }
                )
            return Result.success(sorted(addable, key=lambda x: x["id"]))
        except Exception as exc:
            log.warning("⚠️ Addable providers list failed — HiroAdmin · providers", workspace_id=workspace_id, error=str(exc), exc_info=True)
            return Result.failure(str(exc))

    def add_api_key(
        self,
        workspace_id: str | None,
        provider_id: str,
        api_key: str,
        account_id: str | None = None,
        *,
        check: bool = True,
    ) -> Result[dict[str, Any]]:
        """Keep a provider's key once its provider took it (``check``), or as it is."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        pid = provider_id.strip()
        key = api_key.strip()
        if not pid or not key:
            return Result.failure("Provider and API key are required.")
        try:
            result = ProviderAddApiKeyTool().execute(
                provider_id=pid,
                api_key=key,
                account_id=account_id,
                check=check,
                workspace=workspace_id,
            )
        except (ValueError, KeyNotKept) as refused:  # an account id missing, a password store that keeps nothing
            log.warning("⚠️ Provider key not kept — HiroAdmin · providers", provider_id=pid, error=str(refused))
            return Result.failure(str(refused))
        except Exception as exc:
            log.warning(
                "⚠️ Provider API key add failed — HiroAdmin · providers",
                workspace_id=workspace_id,
                provider_id=provider_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure("Something went wrong while saving the key. The logs say what.")
        return Result.success(asdict(result))

    def check_key(self, workspace_id: str | None, provider_id: str) -> Result[dict[str, Any]]:
        """Whether a provider's saved key still works: asked now."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            return Result.success(asdict(ProviderCheckKeyTool().execute(provider_id=provider_id, workspace=workspace_id)))
        except ValueError as refused:  # no such provider, or no key kept for it
            return Result.failure(str(refused))

    def set_local_endpoint(
        self,
        workspace_id: str | None,
        provider_id: str,
        base_url: str,
    ) -> Result[None]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        pid = provider_id.strip()
        url = base_url.strip()
        if not pid or not url:
            return Result.failure("Provider and base URL are required.")
        try:
            ProviderSetEndpointTool().execute(
                provider_id=pid,
                base_url=url,
                workspace=workspace_id,
            )
        except Exception as exc:
            log.warning(
                "⚠️ Provider endpoint set failed — HiroAdmin · providers",
                workspace_id=workspace_id,
                provider_id=provider_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(None)

    def check_endpoint(
        self,
        workspace_id: str | None,
        provider_id: str,
        base_url: str | None = None,
    ) -> Result[dict[str, Any]]:
        """Probe a local provider's endpoint (reachability + installed-model reconciliation).

        ``base_url`` is optional — when omitted the stored/catalog endpoint is probed; pass a
        candidate URL to test before saving. Offline is a successful Result with ``online: false``.
        """
        if not workspace_id:
            return Result.failure("No workspace selected.")
        pid = provider_id.strip()
        if not pid:
            return Result.failure("Provider is required.")
        try:
            result = ProviderCheckEndpointTool().execute(
                provider_id=pid,
                base_url=base_url,
                workspace=workspace_id,
            )
        except Exception as exc:
            log.warning(
                "⚠️ Provider endpoint check failed — HiroAdmin · providers",
                workspace_id=workspace_id,
                provider_id=provider_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(asdict(result))

    def remove_provider(self, workspace_id: str | None, provider_id: str) -> Result[bool]:
        if not workspace_id:
            return Result.failure("No workspace selected.")
        pid = provider_id.strip()
        if not pid:
            return Result.failure("provider_id is required.")
        try:
            raw = ProviderRemoveTool().execute(provider_id=pid, workspace=workspace_id)
        except Exception as exc:
            log.warning(
                "⚠️ Provider remove failed — HiroAdmin · providers",
                workspace_id=workspace_id,
                provider_id=provider_id,
                error=str(exc),
                exc_info=True,
            )
            return Result.failure(str(exc))
        return Result.success(bool(raw.removed))

    def env_keys(self, workspace_id: str | None) -> Result[list[dict[str, Any]]]:
        """The providers not connected yet whose key the server's environment holds: names only."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            found = ProviderEnvKeysTool().execute(workspace=workspace_id).found
        except EnvKeysRefused as refused:  # expected in a test environment with fake AI: its words, no traceback
            return Result.failure(str(refused))
        return Result.success([asdict(f) for f in found])

    def add_env_keys(
        self, workspace_id: str | None, provider_ids: list[str], *, check: bool = True
    ) -> Result[list[dict[str, Any]]]:
        """Connect the providers picked from ``env_keys``; each says whether its key was kept."""
        if not workspace_id:
            return Result.failure("No workspace selected.")
        try:
            done = ProviderEnvKeysAddTool().execute(provider_ids=provider_ids, check=check, workspace=workspace_id)
        except EnvKeysRefused as refused:
            return Result.failure(str(refused))
        return Result.success([asdict(r) for r in done.results])
