"""The keys of a Hiro that runs as a service (domain/service_keys.py): a key typed in the admin is saved in the
service's hiro.env and works at once; before, the service's empty keyring took it and kept nothing."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import keyring
import pytest
from keyring.backends import null

from hiro_commons.env_file import parse_env_text
from hirocli.constants import ENV_SECRETS_FILE, ENV_SERVICE_MANAGER
from hirocli.domain import service_keys
from hirocli.domain.credential_store import CredentialStore

FILE = "# Secrets\n# OPENAI_API_KEY=\nGOOGLE_API_KEY=g-by-hand\n"


@pytest.fixture
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A core started by a service manager: its file, its variables loaded, its account's empty keyring."""
    path = tmp_path / "hiro.env"
    path.write_text(FILE, encoding="utf-8")
    monkeypatch.setenv(ENV_SERVICE_MANAGER, "launchd")
    monkeypatch.setenv(ENV_SECRETS_FILE, str(path))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("GOOGLE_API_KEY", "g-by-hand")
    monkeypatch.setattr(keyring, "get_keyring", null.Keyring)
    monkeypatch.setattr(keyring, "get_password", null.Keyring().get_password)
    monkeypatch.setattr(keyring, "set_password", null.Keyring().set_password)
    return path


def _saved(path: Path) -> dict[str, str]:
    return parse_env_text(path.read_text(encoding="utf-8"))[0]


def test_a_typed_key_is_in_the_file_and_works_at_once(service: Path, tmp_path: Path, caplog) -> None:
    store = CredentialStore(tmp_path / "ws", "ws-1")
    store.set_api_key("openai", "sk-typed")
    assert _saved(service) == {"OPENAI_API_KEY": "sk-typed", "GOOGLE_API_KEY": "g-by-hand"}
    assert CredentialStore(tmp_path / "ws", "ws-1").get_api_key("openai") == "sk-typed"
    assert "keys file was changed" in caplog.text and "sk-typed" not in caplog.text
    assert store.remove("openai")
    assert _saved(service) == {"GOOGLE_API_KEY": "g-by-hand"} and store.get_api_key("openai") is None


def test_a_key_written_in_the_file_by_hand_can_be_removed_without_having_been_added(service: Path, tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "ws", "ws-1")
    assert store.remove("google") and _saved(service) == {}
    assert store.api_key_from_env("google") is None and not store.remove("google")


def test_a_file_hiro_may_not_write_says_what_to_run_and_saves_nothing(
    service: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog,
) -> None:
    def refuses(*_):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(service_keys, "write_env_values", refuses)
    monkeypatch.setattr(service_keys.getpass, "getuser", lambda: "hiro")
    monkeypatch.setattr(service_keys, "sys", SimpleNamespace(platform="linux"))
    store = CredentialStore(tmp_path / "ws", "ws-1")
    with pytest.raises(service_keys.KeyNotKept) as info:
        store.set_api_key("openai", "sk-typed")
    assert f"sudo chown hiro '{service.as_posix()}'" in str(info.value)
    assert not store.is_configured("openai") and store.api_key_from_env("openai") is None
    (line,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "keys file couldn't be written" in line.getMessage() and "sk-typed" not in caplog.text
    store.set_api_key("google", "g-by-hand")  # already in the file: nothing to write, as when it is found and added
    assert store.get_api_key("google") == "g-by-hand"


def test_windows_is_told_its_own_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_keys, "sys", SimpleNamespace(platform="win32"))
    assert 'icacls "hiro.env" /grant "NT SERVICE\\hiro:M"' in service_keys._permit(Path("hiro.env"))


def test_a_key_with_a_space_or_a_quote_is_refused_in_words(service: Path, tmp_path: Path) -> None:
    with pytest.raises(service_keys.KeyNotKept, match="doesn't look like a key"):
        CredentialStore(tmp_path / "ws", "ws-1").set_api_key("openai", 'sk "typed"')
    assert service.read_text(encoding="utf-8") == FILE


@pytest.mark.parametrize("argv, name", [
    (["hiro", "start", "--foreground"], "hiro.env"),
    (["hiro", "start", "--foreground", "--workspace", "home"], "hiro-home.env"),
])
def test_on_linux_the_file_is_the_one_systemd_reads(monkeypatch: pytest.MonkeyPatch, argv: list[str], name: str) -> None:
    monkeypatch.setenv(ENV_SERVICE_MANAGER, "systemd")
    monkeypatch.setattr(sys, "argv", argv)
    assert service_keys.secrets_file().as_posix() == f"/etc/hiro/{name}"


@pytest.mark.parametrize("manager", ["", "terminal"])
def test_started_by_hand_the_password_store_keeps_the_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, manager: str) -> None:
    monkeypatch.setenv(ENV_SERVICE_MANAGER, manager)
    monkeypatch.setenv(ENV_SECRETS_FILE, str(tmp_path / "hiro.env"))
    assert service_keys.secrets_file() is None
