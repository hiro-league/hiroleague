"""The one move of a core that ran under a person's account (Ground B, phase 13): the copy and its check, the
registry's paths, where a person's data was, the health the move waits for. No system account is touched."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hiro_commons.sqlite import opened
from hiro_commons.systemd_service import ServiceError
from hirocli import core_move


def _old(data: Path) -> core_move.OldCore:
    return core_move.OldCore(account="michel", uid=1000, gid=1000, data=data, definition=data / "x", text=b"")


def _workspace(root: Path) -> Path:
    ws = root / "workspaces" / "default"
    (ws / "db").mkdir(parents=True)
    with opened(ws / "db" / "workspace.db") as conn:
        conn.execute("CREATE TABLE installs (key TEXT, command TEXT)")
        conn.execute("INSERT INTO installs VALUES ('code', 'codehiro')")
    (ws / "config.json").write_text("{}", encoding="utf-8")
    (root / "registry.json").write_text(json.dumps({
        "default_workspace": "w1", "port_range_start": 18080,
        "workspaces": {"w1": {"id": "w1", "name": "default", "path": str(ws), "port_slot": 0}},
    }), encoding="utf-8")
    return ws


def test_a_persons_data_folder_is_where_their_hiro_kept_it() -> None:
    assert core_move.person_data_folder("linux", Path("/home/m")) == Path("/home/m/.local/share/hiro")
    assert core_move.person_data_folder("darwin", Path("/Users/m")) == Path("/Users/m/Library/Application Support/hiro")


def test_the_registry_follows_the_copy() -> None:
    registry = {"workspaces": {"a": {"path": "/home/m/.local/share/hiro/workspaces/default"},
                               "b": {"path": "/srv/elsewhere"}}}
    moved = core_move.rewrite_paths(registry, "/home/m/.local/share/hiro", "/opt/hiroleague/data")
    assert moved["workspaces"]["a"]["path"] == "/opt/hiroleague/data/workspaces/default"
    assert moved["workspaces"]["b"]["path"] == "/srv/elsewhere"  # a folder named elsewhere stays where it is
    assert registry["workspaces"]["a"]["path"].startswith("/home/m")  # the source is left as it was


def test_a_copy_that_differs_is_said_file_by_file() -> None:
    assert core_move.copy_problems({"a": 1, "b": 2}, {"a": 1, "b": 2}) == []
    problems = core_move.copy_problems({"a": 1, "b": 2}, {"a": 3, "c": 1})
    assert problems == ["b is missing in the copy", "c is in the copy only", "a: 1 bytes, its copy 3"]


def test_the_data_is_copied_checked_and_its_apps_read(tmp_path) -> None:
    old = tmp_path / "person" / "hiro"
    _workspace(old)
    home = tmp_path / "home"
    home.mkdir()
    moved = core_move.copy_data(_old(old), home)
    assert moved.data == home / "data"
    assert (moved.data / "workspaces" / "default" / "db" / "workspace.db").is_file()
    registry = json.loads((moved.data / "registry.json").read_text(encoding="utf-8"))
    assert registry["workspaces"]["w1"]["path"] == str(home / "data" / "workspaces" / "default")
    assert moved.apps == [("code", "codehiro")]
    assert moved.files == 3 and moved.kept == old.with_name("hiro-before-own-account")
    assert old.is_dir()  # the old folder is renamed later, once the copy is handed over


def test_an_unsound_database_stops_the_move_and_leaves_no_copy(tmp_path) -> None:
    old = tmp_path / "person" / "hiro"
    ws = _workspace(old)
    broken = ws / "db" / "data.db"
    broken.write_bytes(core_move.SQLITE_HEADER + b"\x00" * 200)
    home = tmp_path / "home"
    home.mkdir()
    with pytest.raises(ServiceError, match="isn't whole"):
        core_move.copy_data(_old(old), home)
    assert not (home / "data").exists()


def test_a_data_folder_already_full_is_refused(tmp_path) -> None:
    old = tmp_path / "person" / "hiro"
    _workspace(old)
    home = tmp_path / "home"
    (home / "data").mkdir(parents=True)
    (home / "data" / "something").write_text("x")
    with pytest.raises(ServiceError, match="already holds files"):
        core_move.copy_data(_old(old), home)


def test_the_health_check_reads_the_default_workspaces_port_and_token(tmp_path) -> None:
    ws = _workspace(tmp_path)
    url, token = core_move.health_target(tmp_path)
    assert url == "http://127.0.0.1:18080/status"
    assert token == ws / "run" / "control.token"
    assert core_move.health_target(tmp_path / "nothing") is None


def test_unsound_databases_finds_only_broken_ones(tmp_path) -> None:
    good = tmp_path / "good.db"
    with opened(good) as conn:
        conn.execute("CREATE TABLE t (x)")
    (tmp_path / "bad.db").write_bytes(core_move.SQLITE_HEADER + b"\x01" * 100)
    (tmp_path / "text.txt").write_text("not a database")
    bad = core_move.unsound_databases(tmp_path)
    assert len(bad) == 1 and bad[0].startswith("bad.db")
