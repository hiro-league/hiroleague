"""A channel plugin starts without the core's secrets (Ground B): the WhatsApp plugin got every AI provider's key."""

from __future__ import annotations

import pytest

from hirocli.runtime import service_secrets


def test_the_providers_keys_and_the_loaded_secrets_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_secrets, "LOADED", {"HIRO_SOME_SECRET"})
    env = {"OPENAI_API_KEY": "sk-x", "HIRO_SOME_SECRET": "s", "PATH": "/usr/bin", "HIRO_WORKSPACE": "home"}
    kept = service_secrets.without_secrets(env)
    assert kept == {"PATH": "/usr/bin", "HIRO_WORKSPACE": "home"}


def test_every_catalog_provider_key_is_a_secret() -> None:
    from hirocli.domain.model_catalog import get_model_catalog

    names = service_secrets.secret_names()
    for provider in get_model_catalog().list_providers():
        assert set(provider.credential_env_keys) <= names, provider
    assert "TAVILY_API_KEY" in names  # the web search's, which serves no models
