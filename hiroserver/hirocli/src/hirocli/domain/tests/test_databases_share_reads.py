"""The core's databases take readers and one writer at once (SQLite's write-ahead log).

Before: data.db and knowledge.db kept SQLite's default journal, so a read in progress made every write wait, and past
the busy wait (5 s) the write failed with "database is locked". workspace.db had the mode only as a side effect of the
chat's LangGraph checkpointer. Starting data.db also kept it locked for writes while the characters were seeded.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from hirocli.domain import data_store
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain.db import db_path, ensure_db, use_wal_file

WRITERS, WRITES = 8, 20


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Each test makes its databases ready itself, as a fresh process would
    monkeypatch.setattr("hirocli.domain.db._initialized", set())
    monkeypatch.setattr(data_store, "_initialized", set())
    ensure_db(tmp_path)
    ensure_data_db(tmp_path)
    return tmp_path


def _mode(path: Path) -> str:
    with sqlite3.connect(path) as conn:
        return conn.execute("PRAGMA journal_mode").fetchone()[0]


def test_every_database_the_core_makes_ready_shares_reads(workspace: Path) -> None:
    knowledge = workspace / "db" / "knowledge.db"
    use_wal_file(knowledge)  # as the knowledge service and the deploy's trial do
    assert [_mode(p) for p in (db_path(workspace), data_db_path(workspace), knowledge)] == ["wal"] * 3


def test_several_parts_writing_beside_a_long_read_get_no_locked_answer(workspace: Path) -> None:
    db = data_db_path(workspace)
    reader = sqlite3.connect(db)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM users").fetchone()  # a read in progress, held while the writes run
    failures: list[str] = []

    def write(n: int) -> None:
        for i in range(WRITES):
            try:
                with sqlite3.connect(db) as conn:  # as the core opens it: Python's 5 s busy wait
                    conn.execute("INSERT INTO users (name, created_at) VALUES (?, '')", (f"writer-{n}-{i}",))
            except sqlite3.OperationalError as exc:
                failures.append(str(exc))
                return

    threads = [threading.Thread(target=write, args=(n,)) for n in range(WRITERS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    reader.rollback()
    reader.close()

    assert failures == []
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM users WHERE name LIKE 'writer-%'").fetchone()[0] == WRITERS * WRITES


def test_starting_data_db_keeps_it_open_for_writes_while_the_characters_are_seeded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hirocli.domain.db._initialized", set())
    monkeypatch.setattr(data_store, "_initialized", set())
    ensure_db(tmp_path)
    blocked: list[str] = []

    def seed_while_another_part_writes(workspace_path: Path) -> str:
        # Another part writes data.db while the seed runs, with no wait: it must not find data.db locked.
        try:
            with sqlite3.connect(data_db_path(workspace_path), timeout=0) as conn:
                conn.execute("INSERT INTO users (name, created_at) VALUES ('another part', '')")
        except sqlite3.OperationalError as exc:
            blocked.append(str(exc))
        return "hiro"

    monkeypatch.setattr("hirocli.domain.character.default_character_id", seed_while_another_part_writes)
    ensure_data_db(tmp_path)
    assert blocked == []
