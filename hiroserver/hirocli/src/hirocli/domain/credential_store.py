"""Per-workspace provider credentials: OS keyring for secrets (a service's: its secrets file, ``service_keys``),
``credentials/credentials_index.json`` for metadata."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import keyring
from hiro_commons import files, switchboard
from hiro_commons.log import Logger
from keyring.errors import PasswordDeleteError
from pydantic import BaseModel, Field

from . import service_keys
from .model_catalog import get_model_catalog
from .workspace_layout import credentials_index_path, move_credentials

# The structured logger: the calls below pass fields (provider_id=, error=) that the stdlib logger
# rejects with a TypeError, which turned a locked keyring (SSH, no login session) into a crash.
logger = Logger.get("CREDENTIALS")

AuthMethod = Literal["api_key", "local_endpoint", "oauth"]

KEYRING_USERNAME = "api_key"


def _providers_file_mtime_ns(path: Path) -> int | None:
    """Best-effort nanosecond mtime for reload detection (cross-platform)."""
    if not path.exists():
        return None
    st = path.stat()
    return getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _service_name(workspace_id: str, provider_id: str) -> str:
    return f"hiroleague:{workspace_id}:{provider_id}"


# How many times this process wrote a credentials index. The AI gate's long-lived clients (an embedder, a reranker)
# compare it at each call and build again with the current key when it moved, so a saved key is used from the next
# call without rebuilding the services that hold them (services/ai_ask/gate.py).
_providers_generation = 0


def providers_generation() -> int:
    """This process's count of credential changes (see ``_providers_generation``)."""
    return _providers_generation


def _publish_providers_changed(workspace_path: Path, *, reason: str) -> None:
    """Notify runtime that the credentials index was written (secrets metadata changed).

    Handlers clear compiled-graph caches and rebuild STT/Vision bindings so the
    agent picks up new keys without restart. Safe from any thread when the domain
    bus loop is attached; dropped with a warning otherwise (CLI-only paths).
    """
    from .events import DomainEvent, DomainEventType, get_domain_event_bus

    global _providers_generation
    _providers_generation += 1
    get_domain_event_bus().publish(
        DomainEvent(
            type=DomainEventType.PROVIDERS_CHANGED,
            workspace_path=workspace_path,
            payload={"reason": reason},
        ),
    )


class ProviderMetadata(BaseModel):
    """Non-secret metadata for one configured provider (stored in the credentials index)."""

    provider_id: str
    auth_method: AuthMethod
    created_at: str
    updated_at: str
    base_url: str | None = None
    # Non-secret vendor account identifier (e.g. Cloudflare account id, part of the REST
    # URL). Secrets stay in the keyring; this is metadata only.
    account_id: str | None = None
    # What its provider last said of the saved key: when it took it, or when it refused it (one or the other). A new
    # key starts with neither, unless it was checked on its way in.
    verified_at: str | None = None
    refused_at: str | None = None
    token_expires_at: str | None = None
    oauth_scopes: list[str] | None = None


class ProvidersDocument(BaseModel):
    version: int = 1
    providers: list[ProviderMetadata] = Field(default_factory=list)


class EnvKeysRefused(Exception):
    """The API keys of this process's environment aren't taken for this workspace; the message is for people."""


@dataclass
class ProviderCredential:
    """Unified view of a configured provider (metadata + secret when applicable)."""

    provider_id: str
    auth_method: AuthMethod
    api_key: str | None = None
    base_url: str | None = None


class CredentialStore:
    """Secrets in the OS keyring, or in the service's secrets file when Hiro runs as a service (``service_keys``);
    non-secret state in ``<workspace>/credentials/credentials_index.json``."""

    def __init__(
        self,
        workspace_path: Path,
        workspace_id: str,
        *,
        _test_secrets: dict[tuple[str, str], str] | None = None,
    ) -> None:
        self._workspace_path = workspace_path
        self._workspace_id = workspace_id
        self._test_secrets = _test_secrets
        move_credentials(workspace_path)  # an older workspace's providers.json, on its root
        self._doc = self._load_doc()
        self._providers_mtime_ns = _providers_file_mtime_ns(self.providers_file())
        if _test_secrets is None:
            kr = keyring.get_keyring()
            # DEBUG: CredentialStore is constructed frequently (resolvers, tools, STT);
            # INFO here would flood operational logs.
            logger.debug(
                "Credential store ready — HiroServer · keyring backend · %s",
                kr.__class__.__name__,
            )

    def providers_file(self) -> Path:
        return credentials_index_path(self._workspace_path)

    def _load_doc(self) -> ProvidersDocument:
        path = self.providers_file()
        if not path.exists():
            return ProvidersDocument()
        try:
            return ProvidersDocument.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:  # pydantic's ValidationError, for bad JSON too
            # Never an empty index: every provider would look unset, and the next save would write over the real one.
            broken = files.BrokenFileError(path, str(exc).splitlines()[0])
            logger.error(f"❌ Credentials index unreadable — {broken}")
            raise broken from exc

    def _save_doc(self, *, keys_changed: bool = True) -> None:
        # Saved safely: a new file swapped in, the previous one kept (hiro_commons.files). No secret is in it.
        path = self.providers_file()
        files.write_text(path, self._doc.model_dump_json(indent=2))
        self._providers_mtime_ns = _providers_file_mtime_ns(path)
        if keys_changed:
            _publish_providers_changed(self._workspace_path, reason="credential_store_save")

    def _ensure_doc_current(self) -> None:
        """Reload the credentials index when another process/store instance wrote it."""
        path = self.providers_file()
        cur = _providers_file_mtime_ns(path)
        if cur == self._providers_mtime_ns:
            return
        self._doc = self._load_doc()
        self._providers_mtime_ns = cur

    def sync_providers_document_from_disk(self) -> None:
        """Public alias for tests and runtime hooks (mtime-based reload)."""
        self._ensure_doc_current()

    def _meta_for(self, provider_id: str) -> ProviderMetadata | None:
        self._ensure_doc_current()
        for p in self._doc.providers:
            if p.provider_id == provider_id:
                return p
        return None

    def _set_password(self, provider_id: str, secret: str) -> None:
        svc = _service_name(self._workspace_id, provider_id)
        if self._test_secrets is not None:
            self._test_secrets[(svc, KEYRING_USERNAME)] = secret
            return
        if (path := service_keys.secrets_file()) is not None:
            # A fix: a service's keyring takes any key and keeps none, so a key typed in the admin was lost
            service_keys.keep(path, get_model_catalog().get_provider(provider_id).credential_env_keys, secret)
            return
        keyring.set_password(svc, KEYRING_USERNAME, secret)

    def _get_password(self, provider_id: str) -> str | None:
        svc = _service_name(self._workspace_id, provider_id)
        if self._test_secrets is not None:
            return self._test_secrets.get((svc, KEYRING_USERNAME))
        try:
            return keyring.get_password(svc, KEYRING_USERNAME)
        except Exception as exc:
            logger.warning(
                "⚠️ Keyring read failed — HiroServer · provider · falling back to env if any",
                provider_id=provider_id,
                error=str(exc),
            )
            return None

    def _delete_password(self, provider_id: str) -> None:
        svc = _service_name(self._workspace_id, provider_id)
        if self._test_secrets is not None:
            self._test_secrets.pop((svc, KEYRING_USERNAME), None)
            return
        if (path := service_keys.secrets_file()) is not None:
            prov = get_model_catalog().get_provider(provider_id)
            if prov is not None and prov.credential_env_keys:
                service_keys.forget(path, prov.credential_env_keys)
            return
        try:
            keyring.delete_password(svc, KEYRING_USERNAME)
        except PasswordDeleteError:
            pass
        except Exception as exc:
            logger.warning(
                "⚠️ Keyring delete failed — HiroServer · provider",
                provider_id=provider_id,
                error=str(exc),
            )

    def api_key_from_env(self, provider_id: str) -> str | None:
        """The key this process's environment holds for a provider, whether or not it was added here."""
        cat = get_model_catalog()
        prov = cat.get_provider(provider_id)
        if prov is None:
            return None
        for env_name in prov.credential_env_keys:
            val = os.environ.get(env_name)
            if val:
                return val
        return None

    def _account_id_from_env(self, provider_id: str) -> str | None:
        cat = get_model_catalog()
        prov = cat.get_provider(provider_id)
        if prov is None:
            return None
        for env_name in prov.account_env_keys:
            val = os.environ.get(env_name)
            if val:
                return val
        return None

    def set_api_key(
        self,
        provider_id: str,
        api_key: str,
        *,
        account_id: str | None = None,
        works: bool = False,
    ) -> None:
        """Keep a provider's key, in place of the one it had. `works`: its provider has just taken it."""
        cat = get_model_catalog()
        prov = cat.get_provider(provider_id)
        if prov is None:
            raise ValueError(f"Unknown catalog provider_id: {provider_id}")
        normalized_account = (account_id or "").strip() or None
        # Providers like Cloudflare embed the account id in the REST URL — refuse a key-only
        # configuration that would fail on first call, unless one is already stored
        # (key rotation) or an env fallback covers it.
        if prov.requires_account_id and normalized_account is None:
            if self.get_account_id(provider_id) is None:
                env_hint = ", ".join(prov.account_env_keys) or "an account env var"
                raise ValueError(
                    f"Provider {provider_id!r} requires an account id in addition to the API "
                    f"key. Pass account_id, or set {env_hint} in the environment."
                )
        now = _utc_now_iso()
        try:
            self._set_password(provider_id, api_key)
        except service_keys.KeyNotKept:
            raise  # logged where it failed
        except Exception as exc:
            logger.error(
                "❌ Could not store API key in keyring — HiroServer · provider\n"
                "Install a platform keyring backend or set API keys via environment variables.",
                provider_id=provider_id,
                error=str(exc),
                exc_info=True,
            )
            raise service_keys.KeyNotKept(
                "This computer's password store couldn't keep the key. Set it in the environment instead, or fix the "
                "password store."
            ) from exc

        existing = self._meta_for(provider_id)
        if existing is None:
            self._doc.providers.append(
                ProviderMetadata(
                    provider_id=provider_id,
                    auth_method="api_key",
                    created_at=now,
                    updated_at=now,
                    account_id=normalized_account,
                    verified_at=now if works else None,
                )
            )
        else:
            existing.auth_method = "api_key"
            existing.updated_at = now
            existing.base_url = None
            # Re-adding a key without an account id keeps the stored one (no silent unset).
            if normalized_account is not None:
                existing.account_id = normalized_account
            existing.verified_at = now if works else None
            existing.refused_at = None
        self._save_doc()

    def note_key_check(self, provider_id: str, api_key: str, *, works: bool) -> None:
        """What the provider said of its saved key. Nothing is kept when the key was replaced or removed meanwhile, and
        nobody is told the providers changed: the key is the same."""
        meta = self._meta_for(provider_id)
        if meta is None or self.get_api_key(provider_id) != api_key:
            return
        now = _utc_now_iso()
        meta.verified_at, meta.refused_at = (now, None) if works else (None, now)
        self._save_doc(keys_changed=False)

    def set_local_endpoint(self, provider_id: str, base_url: str) -> None:
        cat = get_model_catalog()
        prov = cat.get_provider(provider_id)
        if prov is None:
            raise ValueError(f"Unknown catalog provider_id: {provider_id}")
        now = _utc_now_iso()
        url = base_url.rstrip("/")
        existing = self._meta_for(provider_id)
        if existing is None:
            self._doc.providers.append(
                ProviderMetadata(
                    provider_id=provider_id,
                    auth_method="local_endpoint",
                    created_at=now,
                    updated_at=now,
                    base_url=url,
                )
            )
        else:
            existing.auth_method = "local_endpoint"
            existing.updated_at = now
            existing.base_url = url
        self._save_doc()

    def get(self, provider_id: str) -> ProviderCredential | None:
        meta = self._meta_for(provider_id)
        if meta is None:
            return None
        if meta.auth_method == "api_key":
            key = self.get_api_key(provider_id)
            return ProviderCredential(
                provider_id=provider_id,
                auth_method="api_key",
                api_key=key,
            )
        if meta.auth_method == "local_endpoint":
            return ProviderCredential(
                provider_id=provider_id,
                auth_method="local_endpoint",
                base_url=meta.base_url,
            )
        return ProviderCredential(
            provider_id=provider_id,
            auth_method=meta.auth_method,
            base_url=meta.base_url,
        )

    def list_configured(self) -> list[ProviderMetadata]:
        """The AI providers configured. One that serves no models (a web search's key) isn't among them:
        ``is_configured`` and ``get_api_key`` answer for it by its id."""
        self._ensure_doc_current()
        catalog = get_model_catalog()
        return sorted((p for p in self._doc.providers
                       if (known := catalog.get_provider(p.provider_id)) is None or known.serves == "models"),
                      key=lambda p: p.provider_id)

    def is_configured(self, provider_id: str) -> bool:
        return self._meta_for(provider_id) is not None

    def remove(self, provider_id: str) -> bool:
        meta = self._meta_for(provider_id)
        if meta is None:
            # A key somebody wrote in the service's file, never added here: it goes too
            if service_keys.secrets_file() is None or self.api_key_from_env(provider_id) is None:
                return False
            self._delete_password(provider_id)
            _publish_providers_changed(self._workspace_path, reason="credential_store_remove")
            return True
        if meta.auth_method == "api_key":
            self._delete_password(provider_id)
        self._doc.providers = [p for p in self._doc.providers if p.provider_id != provider_id]
        self._save_doc()
        return True

    def detected_env_keys(self) -> list[tuple[str, str, str, str | None]]:
        """The keys this process's environment holds for providers not configured yet: (provider id, the env
        variable, its key, the account id an account-id provider also needs), the first variable set per provider."""
        cat = get_model_catalog()
        self.refuse_env_import()
        found: list[tuple[str, str, str, str | None]] = []
        for p in cat.list_providers():
            if not p.credential_env_keys or self.is_configured(p.id):
                continue
            env_name = next((name for name in p.credential_env_keys if os.environ.get(name)), None)
            if env_name:
                found.append((p.id, env_name, os.environ[env_name], self._account_id_from_env(p.id)))
        return found

    def refuse_env_import(self) -> None:
        """A test environment with fake AI never takes the terminal's real keys (a key typed by hand still goes in:
        onboarding is tried there with any key). EnvKeysRefused says where its real keys come from."""
        board = switchboard.for_workspace(self._workspace_path)
        if board.mode("ai") != switchboard.FAKE:
            return
        env = board.place[3:] if re.fullmatch(r"env\d+", board.place) else "<env>"
        raise EnvKeysRefused(
            f"AI is fake in {board.place}: the API keys in this terminal aren't imported. An environment takes its "
            f"real keys from the PC's dev store: `hiro-work switch {env} --set ai=real`",
        )

    def import_detected_env_keys(self) -> int:
        """Configure providers for which a catalog env var is set (setup, with no core running yet).

        Skips providers that are already configured. Returns count of newly stored keys. EnvKeysRefused in a test
        environment whose AI is fake.
        """
        imported = 0
        for provider_id, env_name, val, account_id in self.detected_env_keys():
            try:
                # Account-id-requiring providers (Cloudflare) import both values from env.
                self.set_api_key(provider_id, val, account_id=account_id)
                imported += 1
            except RuntimeError:
                logger.warning(
                    "⚠️ Env key found but keyring store failed — HiroServer · provider · %s",
                    provider_id,
                    env_key=env_name,
                )
            except ValueError as exc:
                # e.g. API token in env but the required account id is not — skip, don't crash scan-env.
                logger.warning(
                    "⚠️ Env key found but provider config incomplete — HiroServer · provider · %s",
                    provider_id,
                    env_key=env_name,
                    error=str(exc),
                )
        return imported

    def get_api_key(self, provider_id: str) -> str | None:
        meta = self._meta_for(provider_id)
        if meta is None or meta.auth_method != "api_key":
            return None
        key = self._get_password(provider_id)
        if key:
            return key
        return self.api_key_from_env(provider_id)

    def get_account_id(self, provider_id: str) -> str | None:
        """Non-secret vendor account id: credentials index metadata, else catalog env fallback."""
        meta = self._meta_for(provider_id)
        if meta is not None and meta.account_id:
            return meta.account_id
        return self._account_id_from_env(provider_id)
