"""The names of the secrets the core holds in its environment: every AI provider's key and account id the catalog
names, and every name the service's secrets file loaded. A channel plugin starts without them (Ground B: the WhatsApp
plugin was started with every AI provider key, and uses none). A layer, not a wall: a plugin runs as the core's own
account, so a plugin under an account of its own is a later step."""

from __future__ import annotations

from collections.abc import Mapping

# Filled when the service's secrets file is loaded (server_process._load_service_secrets)
LOADED: set[str] = set()


def secret_names() -> set[str]:
    """Every provider variable the catalog names, and what the secrets file loaded."""
    from hirocli.domain.model_catalog import get_model_catalog

    names = set(LOADED)
    for provider in get_model_catalog().list_providers():
        names.update(provider.credential_env_keys)
        names.update(provider.account_env_keys)
    return names


def without_secrets(environment: Mapping[str, str]) -> dict[str, str]:
    """The environment with the core's secrets left out."""
    hidden = secret_names()
    return {k: v for k, v in environment.items() if k not in hidden}
