"""Every SQLite connection the core opens is closed when its block ends (Ground B, phase 14).

A connection opened with ``sqlite3.connect`` stays open until the garbage collector runs (``hiro_commons.sqlite``):
under load the core held some 300 open files and ran out on a Mac. The core and the memory library open their files
through ``hiro_commons.sqlite.opened``. A new ``sqlite3.connect`` fails here, by name, until it goes through it or
says why it closes its connection itself.
"""

from __future__ import annotations

import re
from pathlib import Path

SERVER = Path(__file__).resolve().parents[5]  # hiroserver
ROOTS = (SERVER / "hirocli" / "src" / "hirocli", SERVER / "hiro-memory" / "src" / "hiro_memory")

# Modules that open with sqlite3.connect and close the connection themselves, and why.
CLOSE_THEMSELVES = {
    "services/ai_ask/import_homehiro.py": "a one-off read of a HomeHiro file, closed in its finally; it tells a file "
    "it can't open from one it can't read",
    "services/ai_usage/import_homehiro.py": "the same import, for AI usage",
    "services/voice/import_homehiro.py": "the same import, for voices",
}


def _opening() -> set[str]:
    found = set()
    for root in ROOTS:
        for path in root.rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            if "/tests/" in f"/{rel}" or path.name.startswith("test_") or path.name == "conftest.py":
                continue
            if re.search(r"\bsqlite3\.connect\s*\(", path.read_text(encoding="utf-8")):
                found.add(rel)
    return found


def test_the_core_opens_sqlite_only_through_opened() -> None:
    assert _opening() == set(CLOSE_THEMSELVES), "open it with hiro_commons.sqlite.opened, which closes it"
