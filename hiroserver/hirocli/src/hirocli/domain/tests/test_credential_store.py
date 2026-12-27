"""Tests for workspace credential store (in-memory keyring shim)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import pytest_asyncio
import yaml

from hirocli.domain.credential_store import CredentialStore, EnvKeysRefused
from hirocli.domain.events import DomainEventType, get_domain_event_bus
from hirocli.domain.model_catalog import ModelCatalog, clear_model_catalog_cache


@pytest.fixture(autouse=True)
def _clear_cat() -> None:
    clear_model_catalog_cache()
    yield
    clear_model_catalog_cache()


def test_set_get_remove_api_key_round_trip(tmp_path: Path) -> None:
    secrets: dict[tuple[str, str], str] = {}
    store = CredentialStore(tmp_path, "ws-test-1", _test_secrets=secrets)
    store.set_api_key("openai", "sk-test")
    assert store.get_api_key("openai") == "sk-test"
    assert store.is_configured("openai")
    assert store.remove("openai")
    assert not store.is_configured("openai")
    assert store.get_api_key("openai") is None


def test_unknown_provider_rejected(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path, "ws-1", _test_secrets={})
    with pytest.raises(ValueError, match="Unknown catalog"):
        store.set_api_key("not_a_real_provider_xyz", "k")


def test_providers_json_round_trip(tmp_path: Path) -> None:
    secrets: dict[tuple[str, str], str] = {}
    store = CredentialStore(tmp_path, "ws-2", _test_secrets=secrets)
    store.set_api_key("openai", "k1")
    path = store.providers_file()
    assert path.exists()
    store2 = CredentialStore(tmp_path, "ws-2", _test_secrets=secrets)
    assert store2.is_configured("openai")


def test_reader_store_reloads_providers_json_after_other_instance_writes(
    tmp_path: Path,
) -> None:
    """Mtime-based reload: two CredentialStores for one workspace stay consistent."""
    secrets: dict[tuple[str, str], str] = {}
    reader = CredentialStore(tmp_path, "ws-mtime", _test_secrets=secrets)
    assert not reader.is_configured("openai")
    writer = CredentialStore(tmp_path, "ws-mtime", _test_secrets=secrets)
    writer.set_api_key("openai", "k-shared")
    assert reader.is_configured("openai")


@pytest_asyncio.fixture
async def _domain_bus_loop():
    bus = get_domain_event_bus()
    bus.reset()
    bus.attach_loop(asyncio.get_running_loop())
    yield bus
    bus.reset()


@pytest.mark.asyncio
async def test_save_doc_publishes_providers_changed(
    tmp_path: Path,
    _domain_bus_loop,
) -> None:
    received: list[str] = []

    async def capture(ev):
        received.append(ev.type)

    bus = get_domain_event_bus()
    bus.subscribe(DomainEventType.PROVIDERS_CHANGED, capture)
    try:
        secrets: dict[tuple[str, str], str] = {}
        store = CredentialStore(tmp_path, "ws-bus", _test_secrets=secrets)
        store.set_api_key("openai", "sk-test")
        await asyncio.sleep(0.06)
        assert received == [DomainEventType.PROVIDERS_CHANGED]
    finally:
        bus.unsubscribe(DomainEventType.PROVIDERS_CHANGED, capture)


def test_local_endpoint_no_keyring_secret(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path, "ws-3", _test_secrets={})
    store.set_local_endpoint("ollama", "http://localhost:11434")
    assert store.is_configured("ollama")
    cred = store.get("ollama")
    assert cred is not None
    assert cred.auth_method == "local_endpoint"
    assert cred.base_url == "http://localhost:11434"


def _catalog_with_env_provider(tmp_path: Path) -> ModelCatalog:
    doc = {
        "catalog_version": "1.0.0",
        "providers": [
            {
                "id": "pa",
                "display_name": "PA",
                "hosting": "cloud",
                "credential_env_keys": ["PA_KEY"],
                "metadata_updated_at": "2026-01-01",
            },
        ],
        "models": [],
    }
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return ModelCatalog.load_from_path(p)


def test_import_detected_env_keys_imports_when_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _catalog_with_env_provider(tmp_path)
    monkeypatch.setattr("hirocli.domain.credential_store.get_model_catalog", lambda: cat)
    monkeypatch.setenv("PA_KEY", "secret-from-env")
    secrets: dict[tuple[str, str], str] = {}
    store = CredentialStore(tmp_path, "ws-env", _test_secrets=secrets)
    n = store.import_detected_env_keys()
    assert n == 1
    assert store.is_configured("pa")
    assert store.get_api_key("pa") == "secret-from-env"


def test_import_detected_env_keys_skips_already_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cat = _catalog_with_env_provider(tmp_path)
    monkeypatch.setattr("hirocli.domain.credential_store.get_model_catalog", lambda: cat)
    monkeypatch.setenv("PA_KEY", "from-env")
    secrets: dict[tuple[str, str], str] = {}
    store = CredentialStore(tmp_path, "ws-skip", _test_secrets=secrets)
    store.set_api_key("pa", "stored-first")
    n = store.import_detected_env_keys()
    assert n == 0
    assert store.get_api_key("pa") == "stored-first"


def _env_workspace(tmp_path: Path, ai: str) -> Path:
    """A workspace laid out as hiro-work's envN: its switchboard two folders above it (data/env3)."""
    env = tmp_path / "env3"
    ws = env / "core" / "default"
    ws.mkdir(parents=True)
    (env / "switchboard.json").write_text(json.dumps({"place": "env3", "modes": {"ai": ai}}), encoding="utf-8")
    return ws


def test_a_test_environment_with_fake_ai_never_imports_the_terminals_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The command runs with no core and its terminal names no switchboard: the workspace's own says AI is fake
    cat = _catalog_with_env_provider(tmp_path)
    monkeypatch.setattr("hirocli.domain.credential_store.get_model_catalog", lambda: cat)
    monkeypatch.setenv("PA_KEY", "real-key-from-the-terminal")
    monkeypatch.delenv("HIRO_SWITCHBOARD", raising=False)
    store = CredentialStore(_env_workspace(tmp_path, "fake"), "ws-env3", _test_secrets={})
    with pytest.raises(EnvKeysRefused, match=r"AI is fake in env3.*`hiro-work switch 3 --set ai=real`"):
        store.import_detected_env_keys()
    with pytest.raises(EnvKeysRefused):
        store.detected_env_keys()  # what `hiro provider scan-env --import-keys` sends to the core
    assert not store.is_configured("pa")
    store.set_api_key("pa", "typed-by-hand")  # a key typed by hand still goes in (onboarding is tried with any key)
    assert store.get_api_key("pa") == "typed-by-hand"


def test_a_test_environment_with_real_ai_imports_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cat = _catalog_with_env_provider(tmp_path)
    monkeypatch.setattr("hirocli.domain.credential_store.get_model_catalog", lambda: cat)
    monkeypatch.setenv("PA_KEY", "from-env")
    store = CredentialStore(_env_workspace(tmp_path, "real"), "ws-env3", _test_secrets={})
    assert store.import_detected_env_keys() == 1


def test_what_a_provider_said_of_a_key_goes_with_the_key(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from hirocli.domain.available_models import KEY_WORKS_FOR, key_status

    store = CredentialStore(tmp_path, "ws-check", _test_secrets={})
    store.set_api_key("openai", "k1", works=True)
    [meta] = store.list_configured()
    assert key_status(meta) == "works"
    assert key_status(meta, datetime.now(UTC) + KEY_WORKS_FOR + timedelta(minutes=1)) == "saved"
    store.set_api_key("openai", "k2")
    store.note_key_check("openai", "k1", works=False)  # the answer about the key it had came late
    assert key_status(store.list_configured()[0]) == "saved"
    store.note_key_check("openai", "k2", works=False)
    assert key_status(CredentialStore(tmp_path, "ws-check", _test_secrets={}).list_configured()[0]) == "refused"
