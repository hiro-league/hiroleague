"""The core's deploy trial: the new release's database steps, tried on a copy of a workspace's databases before that
release replaces the running one (safety.md, "A migration is tried on a copy first").

    python -m hirocli.predeploy trial <folder>

<folder> is a workspace folder holding a copy of a workspace's ``db/`` and nothing it may not change: deploy/deploy.sh
has deploy/hiro-db-snapshot copy the stopped service's databases there and run this, as the service's user, with the
new release's Python. The steps are the ones the server takes on its databases when it starts:

- ``workspace.db``: its journal mode (WAL), its tables and new columns, and the one-time copies and grants
  (``ensure_db``);
- ``data.db``: its journal mode (WAL), its tables, new columns and renames (``ensure_data_db``);
- ``knowledge.db``: the knowledge catalog's tables, and its journal mode (WAL);
- the Kuzu graph: opened by this release's Kuzu, and Graphiti's schema made as the memory service makes it;
- the Qdrant store: opened by this release's client, each collection counted.

Then each is checked: no SQLite table gone or with fewer rows, SQLite finds every file sound, the graph holds as many
nodes and relations as before. The core's schema changes are add-only (the backend guide, §3.7), so no table may lose
rows here. What it did goes to the output; a step that is not safe exits 1, with its reasons in words.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

from hiro_commons.constants.storage import DATA_DB_FILENAME, DB_DIR, WORKSPACE_DB_FILENAME
from hiro_memory.graph.constants import KUZU_DB_FILENAME
from hiro_memory.knowledge.catalog_store import CatalogStore
from hirocli.services.knowledge.constants import DB_FILENAME as KNOWLEDGE_DB_FILENAME
from hirocli.services.knowledge.constants import QDRANT_DIR

SQLITE_FILES = (WORKSPACE_DB_FILENAME, DATA_DB_FILENAME, KNOWLEDGE_DB_FILENAME)


def table_rows(db: Path) -> dict[str, int]:
    """Each table's rows in one SQLite file."""
    con = sqlite3.connect(db)
    try:
        tables = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


def losses(name: str, before: dict[str, int], after: dict[str, int]) -> list[str]:
    """What a step lost in one database, in words: tables gone, tables with fewer rows."""
    out = []
    for table, n in sorted(before.items()):
        if table not in after:
            out.append(f"{name}: table {table} is gone (it had {n} rows)")
        elif after[table] < n:
            out.append(f"{name}: table {table} has {after[table]} rows, it had {n}")
    return out


def sound(db: Path) -> str:
    """SQLite's own check of a database: "ok", or what is wrong."""
    con = sqlite3.connect(db)
    try:
        return "; ".join(row[0] for row in con.execute("PRAGMA integrity_check"))
    finally:
        con.close()


def run_sqlite_steps(workspace: Path) -> None:
    """The server's start-time steps on its SQLite databases (imported here: they read nothing but the workspace)."""
    from hirocli.domain.data_store import ensure_data_db
    from hirocli.domain.db import ensure_db, use_wal_file

    ensure_db(workspace)
    ensure_data_db(workspace)
    knowledge = workspace / DB_DIR / KNOWLEDGE_DB_FILENAME
    if knowledge.exists():  # the knowledge service makes it on first use, not at start
        CatalogStore(knowledge).ensure_schema()
        use_wal_file(knowledge)


def graph_counts(path: Path) -> tuple[int, int]:
    """The Kuzu graph's nodes and relations, opened by this release's Kuzu."""
    import kuzu

    db = kuzu.Database(str(path))
    try:
        con = kuzu.Connection(db)
        try:
            tables = con.execute("CALL show_tables() RETURN name, type").get_all()
            nodes = sum(con.execute(f"MATCH (n:`{name}`) RETURN count(n)").get_next()[0] for name, kind in tables if kind == "NODE")
            rels = sum(con.execute(f"MATCH ()-[r:`{name}`]->() RETURN count(r)").get_next()[0] for name, kind in tables if kind == "REL")
            return nodes, rels
        finally:
            con.close()
    finally:
        db.close()


def graph_schema(path: Path) -> None:
    """Graphiti's schema on the graph, made as the memory service makes it when it opens the graph."""
    from graphiti_core.driver.kuzu_driver import KuzuDriver

    driver = KuzuDriver(str(path), max_concurrent_queries=1)
    driver.db.close()


def vector_points(path: Path) -> dict[str, int]:
    """Each Qdrant collection's points, opened by this release's client."""
    from qdrant_client import QdrantClient

    client = QdrantClient(path=str(path), force_disable_check_same_thread=True)
    try:
        names = [c.name for c in client.get_collections().collections]
        return {name: int(client.count(name, exact=True).count) for name in names}
    finally:
        client.close()


def trial(workspace: Path) -> tuple[list[str], list[str]]:
    """Run the start-time database steps on the copy in `workspace`. Returns what it did and what went wrong, each in
    words (nothing wrong: the new release is safe on these databases)."""
    db_dir = workspace / DB_DIR
    done: list[str] = []
    problems: list[str] = []
    before = {name: table_rows(db_dir / name) for name in SQLITE_FILES if (db_dir / name).exists()}
    started = time.monotonic()
    try:
        run_sqlite_steps(workspace)
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
        return done, [f"the databases' start-time steps failed: {type(exc).__name__}: {exc}"]
    for name, rows in before.items():
        problems += losses(name, rows, table_rows(db_dir / name))
    for name in SQLITE_FILES:
        if (db_dir / name).exists() and (said := sound(db_dir / name)) != "ok":
            problems.append(f"SQLite finds {name} unsound after the steps: {said}")
    done.append(f"SQLite: {', '.join(before) or 'no database yet'}: {sum(len(r) for r in before.values())} tables, "
                f"{sum(sum(r.values()) for r in before.values())} rows, steps run in {time.monotonic() - started:.1f} s")

    graph = db_dir / KUZU_DB_FILENAME
    if graph.exists():
        try:
            nodes, rels = graph_counts(graph)
            graph_schema(graph)
            after = graph_counts(graph)
        except RuntimeError as exc:  # Kuzu raises RuntimeError for a store it can't open or a query it refuses
            problems.append(f"the Kuzu graph: {exc}")
        else:
            if after[0] < nodes or after[1] < rels:
                problems.append(f"the Kuzu graph has {after[0]} nodes and {after[1]} relations, it had {nodes} and {rels}")
            done.append(f"Kuzu graph: opened, its schema made, {nodes} nodes and {rels} relations kept")

    vectors = db_dir / QDRANT_DIR
    if vectors.exists():
        try:
            points = vector_points(vectors)
        except (RuntimeError, ValueError, OSError) as exc:
            problems.append(f"the Qdrant store: {type(exc).__name__}: {exc}")
        else:
            done.append(f"Qdrant store: opened, {sum(points.values())} points in {len(points)} collection(s)")
    return done, problems


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "trial":
        print("usage: python -m hirocli.predeploy trial <a workspace folder holding a copy of its db/>", file=sys.stderr)
        return 2
    workspace = Path(argv[1])
    if not (workspace / DB_DIR).is_dir():
        print(f"No {DB_DIR}/ folder in {workspace}: nothing to try", file=sys.stderr)
        return 2
    done, problems = trial(workspace)
    print(*done, sep="\n")
    if problems:
        print("The new release's database steps are not safe on a copy of the live databases:", *problems, sep="\n- ")
        return 1
    print("The new release's database steps ran on a copy of the live databases: nothing lost, every file sound")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
