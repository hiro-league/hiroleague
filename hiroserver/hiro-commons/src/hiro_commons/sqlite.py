"""Opening a SQLite file so that its connection closes when the block ends (Ground B, phase 14).

``with sqlite3.connect(path) as conn:`` commits or rolls back when the block ends, but never closes the connection, and
in Python 3.12 a connection holds a reference cycle (its statement cache), so it is closed only when the garbage
collector runs. Under load the core kept up to about 100 connections open at once, some 300 open files, past the 256 a
Mac gives a process, and saves and sends failed with "Too many open files". Every connection the core opens to a file
goes through :func:`opened` (the core's ``test_connections_close`` holds it).
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


@contextmanager
def opened(path: str | os.PathLike[str], **kwargs: Any) -> Iterator[sqlite3.Connection]:
    """A connection to ``path`` for one block: committed when the block ends, rolled back when it raises, and closed
    either way. ``kwargs`` go to ``sqlite3.connect`` (``timeout``, ``isolation_level``, ``uri``...)."""
    conn = sqlite3.connect(path, **kwargs)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class Busy(sqlite3.OperationalError):
    """A write's turn didn't come in time: the database's writers take turns in the process (the core's
    ``data_store.writing``), and the ones before held the turn past the wait."""


def busy(exc: BaseException) -> bool:
    """Whether an error says the database was busy past its wait ("database is locked"), which passes by itself, and
    not that something is wrong with it."""
    if isinstance(exc, Busy):
        return True
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    # The primary code: SQLite's extended codes (a busy snapshot, a busy recovery) keep it in their low byte
    return (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
