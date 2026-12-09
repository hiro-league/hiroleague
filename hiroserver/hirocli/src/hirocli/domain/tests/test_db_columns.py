"""workspace.db's add-only columns (domain/db.py): a column another connection added meanwhile is no failure."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from hirocli.domain import db


class _Stale:
    """A connection whose table read is from before another connection added the column: the race two threads
    opening the database at a core's first start after an upgrade run (the merge's check, Nov 28, 2026)."""

    def __init__(self, conn: sqlite3.Connection, before: list[tuple]) -> None:
        self.conn, self.before = conn, before

    def execute(self, sql: str, *args):
        return iter(self.before) if sql.startswith("PRAGMA table_info") else self.conn.execute(sql, *args)


def test_a_column_another_connection_added_meanwhile_is_left_as_it_is(tmp_path: Path, monkeypatch) -> None:
    conn = sqlite3.connect(tmp_path / "w.db")
    conn.execute("CREATE TABLE t (id INTEGER)")
    before = list(conn.execute("PRAGMA table_info(t)"))
    conn.execute("ALTER TABLE t ADD COLUMN approved TEXT")  # the other connection, first
    monkeypatch.setattr(db, "_EXPECTED_COLUMNS", [("t", "approved", "TEXT")])
    db._add_missing_columns(_Stale(conn, before))  # raised "duplicate column name: approved"
    assert {row[1] for row in conn.execute("PRAGMA table_info(t)")} == {"id", "approved"}


def test_any_other_failure_to_add_a_column_still_fails(tmp_path: Path, monkeypatch) -> None:
    conn = sqlite3.connect(tmp_path / "w.db")
    conn.execute("CREATE TABLE t (id INTEGER)")
    monkeypatch.setattr(db, "_EXPECTED_COLUMNS", [("t", "broken", "TEXT NOT NULL")])  # NOT NULL with no default
    conn.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(sqlite3.OperationalError):
        db._add_missing_columns(conn)


class _HidesAColumn:
    """data.db's connection, whose first read of ``channels`` is from before another process added
    ``description`` (two first starts at once after an upgrade)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn, self.hidden = conn, False

    def execute(self, sql: str, *args):
        if sql == "PRAGMA table_info(channels)" and not self.hidden:
            self.hidden = True
            return iter([row for row in self.conn.execute(sql) if row[1] != "description"])
        return self.conn.execute(sql, *args)

    def __getattr__(self, name: str):
        return getattr(self.conn, name)


def test_data_db_takes_a_column_another_start_added_meanwhile(tmp_path: Path, monkeypatch) -> None:
    from contextlib import contextmanager

    from hirocli.domain import data_store

    monkeypatch.setattr(data_store, "_initialized", set())
    data_store.ensure_data_db(tmp_path)
    monkeypatch.setattr(data_store, "_initialized", set())  # the next start
    opened = data_store.opened

    @contextmanager
    def stale(path, *a, **k):
        with opened(path, *a, **k) as conn:
            yield _HidesAColumn(conn)

    monkeypatch.setattr(data_store, "opened", stale)
    data_store.ensure_data_db(tmp_path)  # raised "duplicate column name: description"


@pytest.mark.parametrize("which", ["workspace.db", "data.db"])
def test_two_first_opens_at_once_set_the_database_up_once(tmp_path: Path, monkeypatch, which: str) -> None:
    import threading
    import time

    from hirocli.domain import data_store

    module, ensure = (db, db.ensure_db) if which == "workspace.db" else (data_store, data_store.ensure_data_db)
    monkeypatch.setattr(module, "_initialized", set())
    use_wal, set_ups = module.use_wal, []

    def slow(conn):  # the first open's setup, slow enough for the other thread to arrive meanwhile
        set_ups.append(1)
        time.sleep(0.2)
        use_wal(conn)

    monkeypatch.setattr(module, "use_wal", slow)
    if which == "data.db":
        db.ensure_db(tmp_path)  # data.db seeds its first channel's character from workspace.db's side
    threads = [threading.Thread(target=ensure, args=(tmp_path,)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(set_ups) == 1
