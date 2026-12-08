"""hiro-work's data copy when a switch opens a system: all or nothing, and copied again after one that didn't finish.

Both bugs of Dec 3, 2026 in env1: `switch 1 --preset AI --restart` removed the data while the core it had just stopped
still held its db, and left the copy half removed; the next `switch 1 --preset AI` copied nothing, since its
switchboard already said AI, so the core had no AI providers."""

import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import hiro_work as hw

PROVIDERS = [{"name": "openai"}]


def _place(tmp_path, monkeypatch, servers_up: bool = False) -> dict:
    """env0's core data (its AI providers, a database) and a free env1, the core's copy list only (conftest). What a
    copy needs of the PC is left out: the apps, the workspace registry, the apps' .env.dev; configure keeps only what
    turns real systems off (data.make_safe), which is what the switch changes."""
    monkeypatch.setattr(hw, "ROOT", tmp_path)
    monkeypatch.setattr(hw, "TASKS", tmp_path / "tasks")
    monkeypatch.setattr(hw, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(hw, "EVENTS", tmp_path / "logs" / "events.jsonl")
    monkeypatch.setattr(hw, "APPS", [])
    monkeypatch.setattr(hw, "FREE_WAIT_S", 0)
    monkeypatch.setattr(hw, "write_env_dev", lambda env: None)
    monkeypatch.setattr(hw, "configure", lambda env, task=None: hw.data.make_safe(
        hw.data_dir(env), hw.real_of(env), hw.copy_lists()))
    hw.TASKS.mkdir()
    core0 = hw.data_dir(0) / "core" / "default"
    (core0 / "credentials").mkdir(parents=True)
    (core0 / "db").mkdir()
    (core0 / "config.json").write_text("{}", encoding="utf-8")
    (core0 / "credentials" / "credentials_index.json").write_text(json.dumps({"providers": PROVIDERS}), "utf-8")
    with sqlite3.connect(core0 / "db" / "workspace.db") as con:
        con.execute("create table people(name)")
    con.close()
    state = {"up": servers_up, "downs": 0, "ups": []}

    def stopped(env, names):
        state["up"] = False
        state["downs"] += 1

    monkeypatch.setattr(hw, "servers", lambda env: {"core": SimpleNamespace(port=7100)})
    monkeypatch.setattr(hw, "listening", lambda port: state["up"])
    monkeypatch.setattr(hw, "servers_down", stopped)
    monkeypatch.setattr(hw, "cmd_up", lambda a: state["ups"].append(a.servers))
    hw.refresh_data(1)  # a free env1 on the Safe preset: no AI providers
    return state


def _core(env: int = 1) -> Path:
    return hw.data_dir(env) / "core" / "default"


def _providers(env: int = 1):
    return json.loads((_core(env) / "credentials" / "credentials_index.json").read_text("utf-8"))["providers"]


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def _switch(preset: str, restart: bool = False) -> None:
    hw.cmd_switch(SimpleNamespace(env=1, preset=preset, set=None, sign_in=None, as_person=None, restart=restart))


def _held(monkeypatch, folder: Path, refusals: float = float("inf")) -> dict:
    """A process holds a file in a folder: Windows refuses to rename the folder (as the stopped core's db did), the
    first ``refusals`` times."""
    rename, seen = Path.rename, {"refused": 0}

    def refuses(self, target):
        if Path(self) == folder and seen["refused"] < refusals:
            seen["refused"] += 1
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", refuses)
    return seen


def test_a_switch_to_ai_and_back_gives_the_copy_data_gives(tmp_path, monkeypatch):
    _place(tmp_path, monkeypatch)
    assert _providers() == []  # Safe: left out
    _switch("AI")
    assert _providers() == PROVIDERS
    assert not hw.copy_unfinished(1) and not list(hw.data_dir(1).rglob("*.old"))
    _switch("Safe")
    assert _providers() == []


def test_a_held_folder_stops_the_copy_before_anything_is_removed(tmp_path, monkeypatch):
    _place(tmp_path, monkeypatch)
    before = _files(_core())
    _held(monkeypatch, _core())
    with pytest.raises(hw.Stop, match="still open in another process, so nothing was removed"):
        _switch("AI")
    assert _files(_core()) == before and _providers() == []  # the copy as it was
    assert hw.copy_unfinished(1)


def test_the_switch_after_one_that_did_not_finish_copies_again(tmp_path, monkeypatch, capsys):
    _place(tmp_path, monkeypatch)
    _held(monkeypatch, _core(), refusals=1)  # then the process lets go
    with pytest.raises(hw.Stop):
        _switch("AI")
    assert hw.switches.read(hw.data_dir(1))["preset"] == "AI"  # the switchboard already says AI
    _switch("AI")  # nothing opens now, but the copy didn't finish
    assert "its last data copy didn't finish" in capsys.readouterr().out
    assert _providers() == PROVIDERS and not hw.copy_unfinished(1)


def test_a_restart_waits_for_the_stopped_core_to_let_go(tmp_path, monkeypatch):
    state = _place(tmp_path, monkeypatch, servers_up=True)
    monkeypatch.setattr(hw, "FREE_WAIT_S", 10)
    monkeypatch.setattr(hw.time, "sleep", lambda s: None)
    seen = _held(monkeypatch, _core(), refusals=3)  # the core's process still exiting
    _switch("AI", restart=True)
    assert state["downs"] == 1 and seen["refused"] == 3
    assert _providers() == PROVIDERS and state["ups"] == [["core"]]


def test_a_copy_that_fails_puts_the_old_data_back(tmp_path, monkeypatch):
    _place(tmp_path, monkeypatch)
    before = _files(_core())

    def fails(src, dst, group, lists):
        (dst / "half").write_text("", encoding="utf-8")
        raise OSError("disk full")

    monkeypatch.setattr(hw.data, "copy_group", fails)
    with pytest.raises(OSError, match="disk full"):
        _switch("AI")
    assert _files(_core()) == before and hw.copy_unfinished(1)


@pytest.mark.skipif(os.name != "nt", reason="Windows' own refusal: a folder with an open file can't be renamed")
def test_a_database_still_open_keeps_the_copy_whole(tmp_path, monkeypatch):
    # Dec 3's case itself: the core's db still open when the copy starts
    _place(tmp_path, monkeypatch)
    before = _files(_core())
    con = sqlite3.connect(_core() / "db" / "workspace.db")
    try:
        con.execute("select * from people").fetchall()
        with pytest.raises(hw.Stop, match="nothing was removed"):
            _switch("AI")
    finally:
        con.close()
    assert _files(_core()) == before
    _switch("AI")
    assert _providers() == PROVIDERS


def test_a_workspace_read_during_the_copy_does_not_stop_it(tmp_path, monkeypatch):
    # Dec 8, 2026: env2's start stopped twice at the core's copy (WinError 183). The core's workspace is in the
    # machine's registry, and hirocli's load_state and load_config make a workspace's folder when they read it:
    # `hiro status`, the admin's dashboard and its Workspaces page read every registered one. One read between
    # set_aside and the core's copy made core/default again, empty, and the copy's mkdir found it there.
    _place(tmp_path, monkeypatch)
    set_aside = hw.set_aside

    def then_read(folders, wait_s):
        moved = set_aside(folders, wait_s)
        _core().mkdir()  # what load_state does to a registered workspace that isn't there
        return moved

    monkeypatch.setattr(hw, "set_aside", then_read)
    hw.refresh_data(1)
    assert (_core() / "db" / "workspace.db").exists() and (_core() / "config.json").exists()
    assert not hw.copy_unfinished(1) and not list(hw.data_dir(1).rglob("*.old"))
