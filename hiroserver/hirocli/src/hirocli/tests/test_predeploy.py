"""The core's deploy trial (hirocli.predeploy): the start-time database steps on a copy, checked for lost rows."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import kuzu
import pytest

from hirocli import predeploy
from hirocli.domain.data_store import ensure_data_db


def _old_workspace(tmp_path: Path) -> Path:
    """A workspace whose workspace.db an older release made: people with no person_roles table yet, a few rows."""
    ws = tmp_path / "ws"
    (ws / "db").mkdir(parents=True)
    con = sqlite3.connect(ws / "db" / "workspace.db")
    con.execute("CREATE TABLE people (person_id TEXT PRIMARY KEY, name TEXT NOT NULL, role_id TEXT NOT NULL DEFAULT '', "
                "created_at TEXT NOT NULL DEFAULT '')")
    con.executemany("INSERT INTO people (person_id, name) VALUES (?, ?)", [("p1", "Maro"), ("p2", "Mark")])
    con.commit()
    con.close()
    return ws


def test_an_older_workspace_passes_and_keeps_its_rows(tmp_path):
    ws = _old_workspace(tmp_path)

    done, problems = predeploy.trial(ws)

    assert problems == []
    assert done[0].startswith("SQLite: workspace.db")
    con = sqlite3.connect(ws / "db" / "workspace.db")
    assert con.execute("SELECT count(*) FROM people").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM person_roles").fetchone()[0] == 0  # made by the steps
    con.close()
    assert (ws / "db" / "data.db").exists()


def test_an_older_data_db_gains_the_skill_records_table_and_keeps_its_rows(tmp_path):
    """Mind B's new table on a data.db an older release made: added by the start-time steps, nothing lost."""
    ws = _old_workspace(tmp_path)
    con = sqlite3.connect(ws / "db" / "data.db")
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, "
                "created_at TEXT NOT NULL)")
    con.executemany("INSERT INTO users (name, created_at) VALUES (?, '')", [("owner",), ("Joe",)])
    con.commit()
    con.close()

    _, problems = predeploy.trial(ws)

    assert problems == []
    con = sqlite3.connect(ws / "db" / "data.db")
    assert con.execute("SELECT count(*) FROM users").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM skill_record_entries").fetchone()[0] == 0
    indexes = {r[1] for r in con.execute("PRAGMA index_list(skill_record_entries)")}
    con.close()
    assert {"idx_skill_records_person", "idx_skill_records_open"} <= indexes


def test_an_older_data_db_gains_the_skill_uses_with_their_first_rows_from_the_marks_once(tmp_path):
    """The harness plan's new table: each skill a message was marked with, and each sent conversation Hiro started
    with one, becomes a use that went quiet; nothing else of the chat changes, and a second start adds none."""
    ws = _old_workspace(tmp_path)
    started = {"kind": "started", "by": "hiro", "stamp": {"skill": "about_you", "intent": "x"}}
    ensure_data_db(ws)
    con = sqlite3.connect(ws / "db" / "data.db")
    con.execute("DROP TABLE skill_uses")  # as an older release left it
    con.execute("INSERT OR IGNORE INTO users (id, name, created_at) VALUES (1, 'owner', '')")
    con.execute("INSERT INTO channels (id, name, character_id, user_id, created_at) VALUES (1, 'Chat', 'hiro', 1, '') "
                "ON CONFLICT (id) DO UPDATE SET character_id = 'hiro', user_id = 1")
    marks = [("m-1", "user", {"skills_loaded": ["about_you", "wind_down"]}), ("s-1", "agent", {"said": started}),
             ("m-2", "user", {"agent": {"tools": []}}), ("m-3", "user", None)]  # no marks; marks nobody can read
    con.executemany("INSERT INTO messages (external_id, channel_id, sender_type, sender_id, content_type, body, "
                    "metadata, created_at) VALUES (?, 1, ?, 'x', 'text', 'hello', ?, '2026-12-10T18:00:00+00:00')",
                    [(i, by, json.dumps(meta) if meta is not None else "not json") for i, by, meta in marks])
    con.commit()
    before = con.execute("SELECT * FROM messages ORDER BY id").fetchall()
    con.close()
    ws = Path(shutil.copytree(ws, tmp_path / "live"))  # a folder this process hasn't made the tables of yet

    for _start in range(2):
        _, problems = predeploy.trial(ws)
        assert problems == []

    con = sqlite3.connect(ws / "db" / "data.db")
    assert con.execute("SELECT * FROM messages ORDER BY id").fetchall() == before
    assert con.execute("SELECT skill, read_at, by_hiro, how, ended_in FROM skill_uses ORDER BY id").fetchall() == [
        ("about_you", "m-1", 0, "quiet", ""), ("wind_down", "m-1", 0, "quiet", ""),
        ("about_you", "s-1", 1, "quiet", "")]
    con.close()


def test_a_step_that_loses_rows_is_refused(tmp_path, monkeypatch):
    ws = _old_workspace(tmp_path)

    def losing(workspace: Path) -> None:  # stands in for a release whose start drops a person
        con = sqlite3.connect(workspace / "db" / "workspace.db")
        con.execute("DELETE FROM people WHERE person_id = 'p2'")
        con.commit()
        con.close()

    monkeypatch.setattr(predeploy, "run_sqlite_steps", losing)

    _, problems = predeploy.trial(ws)

    assert problems == ["workspace.db: table people has 1 rows, it had 2"]


def test_a_failing_step_is_refused_with_its_words(tmp_path, monkeypatch):
    ws = _old_workspace(tmp_path)

    def failing(workspace: Path) -> None:
        raise sqlite3.OperationalError("no such column: role_id")

    monkeypatch.setattr(predeploy, "run_sqlite_steps", failing)

    _, problems = predeploy.trial(ws)

    assert problems == ["the databases' start-time steps failed: OperationalError: no such column: role_id"]


def test_the_graph_is_opened_and_counted(tmp_path):
    ws = _old_workspace(tmp_path)
    db = kuzu.Database(str(ws / "db" / "graphiti_kuzu.db"))
    con = kuzu.Connection(db)
    con.execute("CREATE NODE TABLE Thing (id STRING, PRIMARY KEY (id))")
    con.execute("CREATE (:Thing {id: 'a'}), (:Thing {id: 'b'})")
    con.close()
    db.close()

    done, problems = predeploy.trial(ws)

    assert problems == []
    assert "Kuzu graph: opened, its schema made, 2 nodes and 0 relations kept" in done


def test_main_says_what_is_wrong_and_exits_1(tmp_path, monkeypatch, capsys):
    ws = _old_workspace(tmp_path)
    monkeypatch.setattr(predeploy, "trial", lambda workspace: ([], ["workspace.db: table people is gone (it had 2 rows)"]))

    assert predeploy.main(["trial", str(ws)]) == 1
    out = capsys.readouterr().out
    assert "not safe on a copy" in out
    assert "- workspace.db: table people is gone (it had 2 rows)" in out


@pytest.mark.parametrize("argv", [[], ["snapshot", "x"], ["trial"]])
def test_main_refuses_other_forms(argv):
    assert predeploy.main(argv) == 2


def test_main_refuses_a_folder_with_no_databases(tmp_path):
    assert predeploy.main(["trial", str(tmp_path)]) == 2
