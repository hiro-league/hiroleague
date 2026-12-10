"""The core's databases take readers and one writer at once (SQLite's write-ahead log).

Before: data.db and knowledge.db kept SQLite's default journal, so a read in progress made every write wait, and past
the busy wait (5 s) the write failed with "database is locked". workspace.db had the mode only as a side effect of the
chat's LangGraph checkpointer. Starting data.db also kept it locked for writes while the characters were seeded.

With the log, the close of the last open connection writes it back and removes it under a lock that stops everyone:
the running core keeps one connection open, so no call's close is that one (``db.kept_open``).
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from hiro_commons.sqlite import opened

from hirocli.domain import data_store
from hirocli.domain.data_store import data_db_path, ensure_data_db
from hirocli.domain import db as db_module
from hirocli.domain.db import db_path, ensure_db, kept_open, use_wal, use_wal_file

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


def _log_of(database: Path) -> Path:
    return database.with_name(database.name + "-wal")


def _add_user(database: Path, name: str) -> None:
    with opened(database) as conn:  # as every call does: its own connection, closed when it ends
        conn.execute("INSERT INTO users (name, created_at) VALUES (?, '')", (name,))


def test_while_the_core_keeps_a_connection_open_no_calls_close_is_the_last(workspace: Path) -> None:
    database = data_db_path(workspace)
    with kept_open(db_path(workspace), database):
        _add_user(database, "first")
        # The log is still there: the call's close didn't write it back under the lock that stops every reader and
        # writer (before: each call's close did, and on a slow disk a save beside it failed on "database is locked")
        assert _log_of(database).exists()
        _add_user(database, "second")
        # And the open connection keeps no read open: the log can be written back in full while it is there
        with opened(database) as conn:
            still_read, _pages, _written = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        assert still_read == 0
    with opened(database) as conn:
        names = conn.execute("SELECT name FROM users WHERE name IN ('first', 'second') ORDER BY id").fetchall()
    assert names == [("first",), ("second",)]


def _held_on_the_old_journal(path: Path) -> sqlite3.Connection:
    """Another start holding a file still on SQLite's old journal: the switch can't happen while it holds it."""
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("CREATE TABLE IF NOT EXISTS t (x)")
    holder.execute("BEGIN EXCLUSIVE")
    return holder


def test_a_start_switching_a_held_file_waits_for_it_instead_of_failing(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    holder = _held_on_the_old_journal(path)
    threading.Timer(0.3, holder.execute, args=("COMMIT",)).start()
    # timeout=0: SQLite's busy wait plays no part, as with its deadlock guard between two starts
    conn = sqlite3.connect(path, timeout=0)
    try:
        use_wal(conn)
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()
        holder.close()


def test_a_file_held_past_the_wait_still_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_module, "WAL_SWITCH_WAIT_S", 0.2)
    path = tmp_path / "old.db"
    holder = _held_on_the_old_journal(path)
    conn = sqlite3.connect(path, timeout=0)
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            use_wal(conn)
    finally:
        conn.close()
        holder.execute("COMMIT")
        holder.close()
