"""With real AI, an env1..env9 core uses the PC's store keys: a key saved under the environment's own workspace gives
way, since the core reads a saved key before its variable. env3 kept an OpenAI key saved there that the store's had
replaced (Dec 3, 2026)."""

import sys

import pytest

import hiro_work as hw

STORE = {"openai_api_key": "sk-store", "ha_token": "t"}


def test_the_store_keys_given_are_the_ai_keys_it_holds_while_ai_is_real():
    lists = hw.copy_lists()
    assert hw.data.store_key_envs([hw.data.READS, hw.data.AI], lists, STORE) == ["OPENAI_API_KEY"]
    assert hw.data.store_key_envs([hw.data.READS], lists, STORE) == []  # no real AI: no key given, none to give way


class MemoryKeyring:
    """Windows' Credential Manager in a dict: a test never reads or removes the machine's keys."""

    priority = 1

    def __init__(self):
        self.saved = {}

    def get_password(self, service, username):
        return self.saved.get((service, username))

    def set_password(self, service, username, password):
        self.saved[(service, username)] = password

    def delete_password(self, service, username):
        del self.saved[(service, username)]


def test_the_core_script_removes_only_the_environments_keys_the_store_gives(monkeypatch, capsys):
    pytest.importorskip("hirocli")
    import keyring
    import keyring.backend

    from hirocli.domain.credential_store import KEYRING_USERNAME, _service_name

    mem = type("Mem", (MemoryKeyring, keyring.backend.KeyringBackend), {})()
    before = keyring.get_keyring()
    keyring.set_keyring(mem)
    try:
        for ws, provider in [("env3-id", "openai"), ("env3-id", "anthropic"), ("env0-id", "openai")]:
            mem.set_password(_service_name(ws, provider), KEYRING_USERNAME, "saved")
        monkeypatch.setattr(sys, "argv", ["-c", "env3-id", "OPENAI_API_KEY"])
        exec(hw.FORGET_SAVED_KEYS, {"__name__": "__main__"})
    finally:
        keyring.set_keyring(before)
    assert capsys.readouterr().out.split() == ["openai"]
    assert set(mem.saved) == {(_service_name("env3-id", "anthropic"), KEYRING_USERNAME),  # the store has no key
                              (_service_name("env0-id", "openai"), KEYRING_USERNAME)}  # env0's: another workspace


def _env(tmp_path, monkeypatch, preset: str) -> list:
    monkeypatch.setattr(hw, "ROOT", tmp_path)
    monkeypatch.setattr(hw, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(hw.data, "read_store", lambda h: STORE)
    monkeypatch.setattr(hw, "registry", lambda: {"default": "env0-id", "env3": "env3-id"})
    hw.switches.write(hw.data_dir(3), 3, preset)
    calls = []
    monkeypatch.setattr(hw, "run", lambda args, cwd=None, check=True: calls.append(args) or "openai")
    return calls


def test_with_real_ai_the_environments_saved_keys_give_way(tmp_path, monkeypatch):
    calls = _env(tmp_path, monkeypatch, "AI")
    assert hw.store_keys_first(3) == ["core: the key saved for openai removed: the PC's store's is used"]
    assert calls[0][-2:] == ["env3-id", "OPENAI_API_KEY"]  # its own workspace, never env0's


def test_without_real_ai_no_saved_key_is_touched(tmp_path, monkeypatch):
    calls = _env(tmp_path, monkeypatch, "Safe")
    assert hw.store_keys_first(3) == [] and calls == []


def test_a_check_that_fails_is_said_and_the_copy_stands(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch, "AI")

    def fails(args, cwd=None, check=True):
        raise hw.Stop("uv run python failed")

    monkeypatch.setattr(hw, "run", fails)
    assert hw.store_keys_first(3)[0].startswith("! the keys saved in env3's core couldn't be checked")
