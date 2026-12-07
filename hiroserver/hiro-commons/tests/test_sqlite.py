"""``opened``: a connection for one block, committed or rolled back, and closed either way (Ground B, phase 14)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from hiro_commons.sqlite import opened


def _rows(db: Path) -> list[tuple[int]]:
    with opened(db) as conn:
        return conn.execute("SELECT x FROM t").fetchall()


def test_a_block_commits_and_closes(tmp_path: Path) -> None:
    db = tmp_path / "a.db"
    with opened(db) as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(sqlite3.ProgrammingError):  # closed: before, it stayed open until the garbage collector ran
        conn.execute("SELECT 1")
    assert _rows(db) == [(1,)]


def test_a_block_that_raises_rolls_back_and_closes(tmp_path: Path) -> None:
    db = tmp_path / "a.db"
    with opened(db) as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
    with pytest.raises(RuntimeError), opened(db) as conn:
        conn.execute("INSERT INTO t VALUES (1)")
        raise RuntimeError("the block failed")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    assert _rows(db) == []


def test_its_arguments_go_to_sqlite(tmp_path: Path) -> None:
    db = tmp_path / "a.db"
    with opened(db, isolation_level=None, timeout=12.5) as conn:
        assert conn.isolation_level is None
