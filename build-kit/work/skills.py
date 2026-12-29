r"""skills: the PC's part of CodeHiro's Skills page (AI governance › Skills): the skills made for Claude on this PC.

Skills live on the PC and CodeHiro on Simone, so the PC's helper (relay.py) sends them: every skill with its documents,
whole, to ``POST /api/work/skills`` with the Work key, whenever one changed and once an hour. CodeHiro keeps the last
ones sent, so the page shows them while the PC is off. Whole each time (a few hundred kB on the LAN): a skill that is
gone needs no message of its own, and a CodeHiro that lost them has them again within the hour.

Which: the ones in the Claude folder (``~/.claude/skills``: Michel's own, links followed) and those of each project in
env0 (``<repo>/.claude/skills``). The ones Claude brings itself or through a plugin are left out: he neither wrote nor
changes them. Only their Markdown goes, never a script or another file. Standard library only.

    python skills.py        the skills it would send: their names, where they are and how many documents
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import ship

URL = ship.URL.rsplit("/events", 1)[0] + "/skills"
CLAUDE = Path.home() / ".claude"
ENV0 = ship.ROOT / "env0"


def front_matter(text: str) -> tuple[dict[str, str], str]:
    """A SKILL.md's fields (name, description...) and the text under them. A value may run over several lines."""
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    if not m:
        return {}, text
    fields: dict[str, str] = {}
    key = ""
    for line in m[1].splitlines():
        if got := re.match(r"^([A-Za-z_-]+):\s*(.*)$", line):
            key = got[1]
            fields[key] = "" if got[2] in (">", "|", ">-", "|-") else got[2]
        elif key and line.startswith((" ", "\t")):
            fields[key] = f"{fields[key]} {line.strip()}".strip()
    return {k: v.strip().strip("\"'") for k, v in fields.items()}, text[m.end():]


def places(claude: Path, env0: Path) -> Iterator[tuple[str, str, Path]]:
    """Each skill folder: (its group, the project it is in, the folder)."""
    home = env0.resolve()
    for d in sorted((claude / "skills").glob("*/SKILL.md")):
        real = d.parent.resolve()
        yield "Yours", real.relative_to(home).parts[0] if real.is_relative_to(home) else "", d.parent
    for d in sorted(env0.glob("*/.claude/skills/*/SKILL.md")):
        yield "In a project", d.parents[3].name, d.parent


def documents(folder: Path) -> list[Path]:
    """A skill's documents: its SKILL.md first, then the others in its folder."""
    others = [p for p in sorted(folder.rglob("*.md")) if p != folder / "SKILL.md" and "node_modules" not in p.parts]
    return [folder / "SKILL.md", *others]


def one(group: str, where: str, folder: Path) -> dict:
    """A skill as CodeHiro keeps it. Raises OSError or UnicodeDecodeError when a document can't be read."""
    files = documents(folder)
    texts = {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in files}
    whole = texts["SKILL.md"]
    fields, _ = front_matter(whole)
    return {
        "id": hashlib.sha1(str(folder).encode(), usedforsecurity=False).hexdigest()[:10],
        "name": fields.get("name") or folder.name,
        "description": fields.get("description", ""),
        "group": group,
        "where": where,
        "path": str(folder.resolve()),
        "changed": datetime.fromtimestamp(max(p.stat().st_mtime for p in files), UTC).isoformat(),
        "lines": len(whole.splitlines()),
        "chars": len(whole),
        "documents": [{"name": n, "text": front_matter(t)[1]} for n, t in texts.items()],
    }


def read(claude: Path = CLAUDE, env0: Path = ENV0, problem: Callable[[str], None] = print) -> list[dict]:
    """Every skill on the PC; one reached two ways (a link) is listed once, where it is met first. One that can't be
    read is left out and said to *problem*."""
    out, seen = [], set()
    for group, where, folder in places(claude, env0):
        real = folder.resolve()
        if real in seen:
            continue
        seen.add(real)
        try:
            out.append(one(group, where, folder))
        except (OSError, UnicodeDecodeError) as exc:
            problem(f"skill {folder} left out, it can't be read: {exc}")
    return out


def send(found: list[dict], key: str) -> None:
    """Hand CodeHiro every skill there is. Raises OSError (urllib's errors among them) when it didn't take them."""
    req = urllib.request.Request(URL, data=json.dumps({"skills": found}).encode(),
                                 headers={"Content-Type": "application/json", "X-Work-Key": key})
    with urllib.request.urlopen(req, timeout=ship.TIMEOUT):
        return


if __name__ == "__main__":
    for s in read():
        print(f"{s['name']}  ({s['group']}{', ' + s['where'] if s['where'] else ''})  {len(s['documents'])} document(s)  {s['path']}")
