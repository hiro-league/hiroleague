r"""Each repo's copy list (its data.toml): what a copy of its data holds, and how each piece comes along.

hiro-work reads them for both copies (hiro-docs standards/workflow.md, "Data and real systems"):
- **live -> env0** (`hiro-work refresh-data`, data.py): an item with `live = "copy"` is fetched from Simone, scrubbed
  there; `live = "own"` is never fetched, and env0 keeps its own.
- **env0 -> env1..env9** (`hiro-work start`, `resume`, `configure`): `envs = "copy"` is copied (a database with
  SQLite's backup), `"link"` hard-linked (pictures), `"none"` left out.

A list is a TOML file at the repo's root. The core's (the HiroLeague repo's) describes its workspace and holds
`[every_app]`, what the backend kit writes to every app's own database (its per-place settings and tables) and what a
column holding a secret is named like (`secret_columns`); each app's describes its data folder.

    live = "~/homehiro/data"            # its data folder on Simone

    [[item]]                             # a file or folder in the data folder; the path may be a pattern (*)
    path = "homehiro.db"
    kind = "database"                    # database | file | folder
    live = "copy"                        # live -> env0: copy | own
    envs = "copy"                        # env0 -> env1..env9: copy | link | none
    place_tables = ["websession"]        # a database's per-place tables: never from live, env0's own rows kept
    optional = false                     # true: skipped, not failed, when it can't be read (a locked file)
    copied_columns = { "people.password_hash" = "..." }  # a column named like a secret that is copied, and why: a copy
                                         # from live stops on one that is neither here nor in a per-place table
    why = "..."                          # always: what it is and why it comes along (or doesn't)

    [[setting]]                          # a per-place row of its setting table: never from live, env0's own kept
    key = "ha_token"
    needs = "reads"                      # optional: in env1..env9 left out unless the task has real reads | writes
    why = "..."

    [[switch]]                           # in env1..env9: turned off unless the task has that real system
    path = "nethiro.db"                  # a database item: table, column, value
    table = "statusitem"                 # (a JSON file item instead: key, value)
    column = "enabled"
    value = 0
    unless = "reads"                     # optional: reads | writes | ai; absent = always
    why = "..."

    [[secret]]                           # a secret the copies need, kept in the PC's dev store, never copied from env0
    name = "ha_token"                    # its name in the store (hiro-work secret set <name>)
    what = "Home Assistant's token"
    when = "reads"                       # given to env1..env9 only while the task has that real system; absent: never
    setting = "ha_token"                 # where it goes: a setting row (a per-place one), or env = "<VARIABLE>" (the
                                         # core's server), or folder = "<path>" (never given: named, not copied)
    why = "..."

    [[env]]                              # an .env.dev line in env1..env9 (the core: its server's environment)
    name = "TALKER_KEY"                  # or match = "<regex>" for every variable it matches
    drop = true                          # or value = "..."
    unless = "ai"                        # optional
    why = "..."

Every field is checked when a list is read: an unknown field or value stops hiro-work with the file and the reason.
Standard library only, as hiro_work.py.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

FILE = "data.toml"
CORE = "core"  # the core's list, in the HiroLeague repo
CORE_REPO = "hiroleague"
KINDS = ("database", "file", "folder")
LIVE = ("copy", "own")
ENVS = ("copy", "link", "none")
REAL = ("reads", "writes", "ai")


class ListError(ValueError):
    pass


@dataclass(frozen=True)
class Item:
    path: str
    kind: str
    live: str
    envs: str
    why: str
    place_tables: tuple[str, ...] = ()
    optional: bool = False
    copied_columns: tuple[tuple[str, str], ...] = ()  # ("table.column", why)

    @property
    def decided(self) -> list[str]:
        """What the list says of a database's secrets: its per-place tables, and the columns it copies ("table.column")."""
        return [*self.place_tables, *(c for c, _ in self.copied_columns)]

    @property
    def pattern(self) -> bool:
        return any(c in self.path for c in "*?[")

    def matches(self, name: str) -> bool:
        return fnmatch.fnmatchcase(name, self.path)


@dataclass(frozen=True)
class Setting:
    key: str
    why: str
    needs: str | None = None


@dataclass(frozen=True)
class Switch:
    path: str
    why: str
    value: object
    unless: str | None = None
    table: str | None = None
    column: str | None = None
    key: str | None = None


@dataclass(frozen=True)
class EnvLine:
    why: str
    name: str | None = None
    match: str | None = None
    value: str | None = None
    drop: bool = False
    unless: str | None = None

    def applies(self, real: list[str]) -> bool:
        return self.unless is None or self.unless not in real


@dataclass(frozen=True)
class Secret:
    name: str
    what: str
    why: str
    when: str | None = None  # None: never given to a copy
    setting: str | None = None
    env: str | None = None
    folder: str | None = None


@dataclass(frozen=True)
class EveryApp:
    place_key_pattern: str = ""
    place_keys: tuple[str, ...] = ()
    place_tables: tuple[str, ...] = ()
    secret_columns: str = ""


@dataclass(frozen=True)
class CopyList:
    group: str  # "core", or the app's repo
    live: str  # its data folder on Simone
    items: tuple[Item, ...]
    settings: tuple[Setting, ...] = ()
    switches: tuple[Switch, ...] = ()
    env: tuple[EnvLine, ...] = ()
    every_app: EveryApp | None = None  # the core's list only
    secrets: tuple[Secret, ...] = ()

    def item(self, name: str) -> Item | None:
        """The item a top-level name (or a path, for the core's db/ files) falls under: an exact path first."""
        exact = next((i for i in self.items if i.path == name), None)
        return exact or next((i for i in self.items if i.pattern and i.matches(name)), None)

    def databases(self, side: str, how: str = "copy") -> list[Item]:
        return [i for i in self.items if i.kind == "database" and getattr(i, side) == how]

    def folders(self, side: str, how: str) -> list[Item]:
        return [i for i in self.items if i.kind == "folder" and getattr(i, side) == how]


def _fields(d: dict, where: str, required: set[str], allowed: set[str]) -> None:
    missing, unknown = required - d.keys(), d.keys() - allowed - required
    if missing:
        raise ListError(f"{where}: missing {', '.join(sorted(missing))}")
    if unknown:
        raise ListError(f"{where}: unknown field {', '.join(sorted(unknown))}")


def _one_of(value: object, choices: tuple[str, ...], where: str) -> None:
    if value not in choices:
        raise ListError(f"{where}: {value!r} is not one of {', '.join(choices)}")


def parse(text: str, group: str, name: str = FILE) -> CopyList:
    """A copy list from its TOML, checked."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ListError(f"{name}: {exc}") from exc
    top = {"live", "item", "setting", "switch", "env", "secret"} | ({"every_app"} if group == CORE else set())
    _fields(doc, name, {"live", "item"}, top)
    items = []
    for n, d in enumerate(doc["item"], 1):
        where = f"{name}, item {n} ({d.get('path', '?')})"
        _fields(d, where, {"path", "kind", "live", "envs", "why"}, {"place_tables", "optional", "copied_columns"})
        _one_of(d["kind"], KINDS, where + ", kind")
        _one_of(d["live"], LIVE, where + ", live")
        _one_of(d["envs"], ENVS, where + ", envs")
        item = Item(d["path"], d["kind"], d["live"], d["envs"], d["why"], tuple(d.get("place_tables", ())),
                    bool(d.get("optional", False)), tuple(d.get("copied_columns", {}).items()))
        if item.place_tables and item.kind != "database":
            raise ListError(f"{where}: only a database has place_tables")
        if item.copied_columns and item.kind != "database":
            raise ListError(f"{where}: only a database has copied_columns")
        for column, why in item.copied_columns:
            if not re.fullmatch(r"\w+\.\w+", column) or not str(why).strip():
                raise ListError(f"{where}, copied_columns: {column}: a table.column, with why it is copied")
            if column.split(".")[0] in item.place_tables:
                raise ListError(f"{where}, copied_columns: {column}: its table is per-place, so never copied")
        if item.kind == "database" and item.pattern:
            raise ListError(f"{where}: a database is named, not a pattern")
        if item.envs == "link" and item.kind != "folder":
            raise ListError(f"{where}: only a folder is linked")
        if item.pattern and item.live == "copy":
            raise ListError(f"{where}: a pattern can't be fetched from live; name each file")
        if any(i.path == item.path for i in items):
            raise ListError(f"{where}: listed twice")
        items.append(item)
    paths = {i.path: i for i in items}
    settings = []
    for n, d in enumerate(doc.get("setting", []), 1):
        where = f"{name}, setting {n} ({d.get('key', '?')})"
        _fields(d, where, {"key", "why"}, {"needs"})
        if "needs" in d:
            _one_of(d["needs"], ("reads", "writes"), where + ", needs")
        if any(x.key == d["key"] for x in settings):
            raise ListError(f"{where}: listed twice")
        settings.append(Setting(d["key"], d["why"], d.get("needs")))
    switches = []
    for n, d in enumerate(doc.get("switch", []), 1):
        where = f"{name}, switch {n} ({d.get('path', '?')})"
        _fields(d, where, {"path", "value", "why"}, {"unless", "table", "column", "key"})
        target = paths.get(d["path"])
        if target is None or target.kind == "folder":
            raise ListError(f"{where}: its path is no database or file item")
        if target.kind == "database" and not ("table" in d and "column" in d and "key" not in d):
            raise ListError(f"{where}: a database's switch names a table and a column")
        if target.kind == "file" and not ("key" in d and "table" not in d and "column" not in d):
            raise ListError(f"{where}: a JSON file's switch names a key")
        if "unless" in d:
            _one_of(d["unless"], REAL, where + ", unless")
        if any((x.path, x.table, x.column, x.key) == (d["path"], d.get("table"), d.get("column"), d.get("key"))
               for x in switches):
            raise ListError(f"{where}: listed twice")
        switches.append(Switch(d["path"], d["why"], d["value"], d.get("unless"), d.get("table"), d.get("column"),
                               d.get("key")))
    env = []
    for n, d in enumerate(doc.get("env", []), 1):
        where = f"{name}, env {n} ({d.get('name') or d.get('match', '?')})"
        _fields(d, where, {"why"}, {"name", "match", "value", "drop", "unless"})
        if ("name" in d) == ("match" in d):
            raise ListError(f"{where}: name or match, one of them")
        if ("value" in d) == bool(d.get("drop")):
            raise ListError(f"{where}: value or drop, one of them")
        if "match" in d:
            try:
                re.compile(d["match"])
            except re.error as exc:
                raise ListError(f"{where}: match isn't a pattern: {exc}") from exc
        if "unless" in d:
            _one_of(d["unless"], REAL, where + ", unless")
        if any((x.name, x.match) == (d.get("name"), d.get("match")) for x in env):
            raise ListError(f"{where}: listed twice")
        env.append(EnvLine(d["why"], d.get("name"), d.get("match"), d.get("value"), bool(d.get("drop")),
                           d.get("unless")))
    secrets = []
    for n, d in enumerate(doc.get("secret", []), 1):
        where = f"{name}, secret {n} ({d.get('name', '?')})"
        _fields(d, where, {"name", "what", "why"}, {"when", "setting", "env", "folder"})
        places = [k for k in ("setting", "env", "folder") if k in d]
        if len(places) != 1:
            raise ListError(f"{where}: one of setting, env or folder")
        if "when" in d:
            _one_of(d["when"], REAL, where + ", when")
            if "folder" in d:
                raise ListError(f"{where}: a folder is never given to a copy (a sign-in that refreshes itself, a "
                                "session): no when")
        if not re.fullmatch(r"[a-z0-9_]+", d["name"]):
            raise ListError(f"{where}: a name is lower case letters, digits and _")
        if any(x.name == d["name"] for x in secrets):
            raise ListError(f"{where}: listed twice")
        secrets.append(Secret(d["name"], d["what"], d["why"], d.get("when"), d.get("setting"), d.get("env"),
                              d.get("folder")))
    every = None
    if group == CORE:
        e = doc.get("every_app")
        if e is None:
            raise ListError(f"{name}: the core's list holds [every_app]")
        _fields(e, f"{name}, every_app", {"place_key_pattern", "place_keys"}, {"place_tables", "secret_columns"})
        try:
            re.compile(e.get("secret_columns", ""))
        except re.error as exc:
            raise ListError(f"{name}, every_app: secret_columns isn't a pattern: {exc}") from exc
        every = EveryApp(e["place_key_pattern"], tuple(e["place_keys"]), tuple(e.get("place_tables", ())),
                         e.get("secret_columns", ""))
    return CopyList(group, doc["live"], tuple(items), tuple(settings), tuple(switches), tuple(env), every,
                    tuple(secrets))


def repo_of(group: str) -> str:
    return CORE_REPO if group == CORE else group


def load(root: Path, group: str) -> CopyList:
    """A group's list from its repo under root (an environment's folder: C:\\hiro\\env0)."""
    path = root / repo_of(group) / FILE
    if not path.exists():
        raise ListError(f"{repo_of(group)} has no copy list ({path}): every app writes one (workflow.md)")
    return parse(path.read_text(encoding="utf-8"), group, f"{repo_of(group)}/{FILE}")


def load_all(root: Path, apps: list[str], new: dict[str, Path] | None = None) -> dict[str, CopyList]:
    """The core's list, then each app's, in apps.toml's order; an app that isn't in root's repo yet (a new one, before
    its first merge) is read under the folder `new` gives for it. An app's setting the core's list already covers (the
    kit's keys, or the pattern, for a setting with no `needs`) is refused: one line per thing."""
    lists = {g: load((new or {}).get(g, root), g) for g in [CORE, *apps]}
    for g in apps:
        refuse_covered(lists[g], lists[CORE].every_app)
    return lists


def refuse_covered(lst: CopyList, every: EveryApp) -> None:
    """An app's setting line the core's list already covers: the kit's keys, or the pattern (unless it says `needs`,
    which the pattern doesn't). And a secret that goes in a setting must go in a per-place one: never copied from
    live, whatever the store holds."""
    for x in lst.secrets:
        if x.setting and not (x.setting in every.place_keys or re.search(every.place_key_pattern, x.setting)
                              or any(s.key == x.setting for s in lst.settings)):
            raise ListError(f"{repo_of(lst.group)}/{FILE}, secret {x.name}: its setting {x.setting} isn't per-place: "
                            "list it as a [[setting]] first")
    for s in lst.settings:
        if s.key in every.place_keys or (s.needs is None and re.search(every.place_key_pattern, s.key)):
            raise ListError(f"{repo_of(lst.group)}/{FILE}, setting {s.key}: the core's list already makes it "
                            "per-place (every_app): drop the line")


def with_kits_tables(lst: CopyList, every: EveryApp, own_db: str) -> CopyList:
    """An app's list with the kit's per-place tables on its own database, whether its list names them or not. A fix:
    CodeHiro took the kit's sign-in and its list didn't name websession, so live's sessions would have been copied."""
    return replace(lst, items=tuple(
        replace(i, place_tables=tuple(dict.fromkeys((*i.place_tables, *every.place_tables)))) if i.path == own_db else i
        for i in lst.items))


def unlisted(lst: CopyList, names: list[str]) -> list[str]:
    """The names in a data folder that no item covers: copied nowhere until they are listed. A database's -wal and
    -shm files go with it."""
    out = []
    for name in names:
        base = re.sub(r"-(wal|shm|journal)$", "", name)
        if lst.item(base) is None and lst.item(name) is None:
            out.append(name)
    return out


def changes(old: CopyList | None, new: CopyList) -> list[tuple[str, bool]]:
    """What changed from one version of a list to the next, in words, each with whether it widens what live gives the
    copies (something now fetched from live, a setting no longer per-place): Michel's to approve (workflow.md). A list
    with no old version is new: each item it fetches from live widens."""
    out: list[tuple[str, bool]] = []
    before = {i.path: i for i in old.items} if old else {}
    for i in new.items:
        was = before.pop(i.path, None)
        if was is None:
            out.append((f"+ {i.path}: from live {i.live}, to env1-env9 {i.envs}", i.live == "copy"))
        elif (was.live, was.envs, was.place_tables) != (i.live, i.envs, i.place_tables):
            moves = []
            if was.live != i.live:
                moves.append(f"from live {was.live} -> {i.live}")
            if was.envs != i.envs:
                moves.append(f"to env1-env9 {was.envs} -> {i.envs}")
            if was.place_tables != i.place_tables:
                moves.append(f"per-place tables {', '.join(was.place_tables) or 'none'} -> "
                             f"{', '.join(i.place_tables) or 'none'}")
            widens = (was.live == "own" and i.live == "copy") or bool(set(was.place_tables) - set(i.place_tables))
            out.append((f"~ {i.path}: {'; '.join(moves)}", widens))
        copied = {c for c, _ in was.copied_columns} if was else set()
        out += [(f"~ {i.path}: copies {c}, named like a secret", True) for c, _ in i.copied_columns if c not in copied]
    out += [(f"- {p}", False) for p in before]
    if old and old.every_app and new.every_app:
        out += [(f"- every app's table {t}: no longer per place", True)
                for t in old.every_app.place_tables if t not in new.every_app.place_tables]
        if old.every_app.secret_columns != new.every_app.secret_columns:
            out.append(("~ what a secret's column is named like", bool(old.every_app.secret_columns)))
    keys = {s.key for s in old.settings} if old else set()
    for s in new.settings:
        if s.key not in keys:
            out.append((f"+ setting {s.key}: per place", False))
    out += [(f"- setting {k}: no longer per place", True) for k in sorted(keys - {s.key for s in new.settings})]
    return out


def main(argv: list[str]) -> int:
    """`python copylist.py <repo folder>`: read and check that repo's copy list, as hiro-work will (each repo's
    ./scripts/check.sh runs it, through the check engine, when its data.toml changes)."""
    if len(argv) != 1:
        print("usage: python copylist.py <repo folder>")
        return 2
    repo = Path(argv[0]).resolve()
    group = CORE if repo.name == CORE_REPO else repo.name
    try:
        lst = load(repo.parent, group)
        if group != CORE and (repo.parent / CORE_REPO / FILE).exists():  # beside the core: what it already covers
            refuse_covered(lst, load(repo.parent, CORE).every_app)
    except ListError as exc:
        print(f"copy list: {exc}")
        return 1
    print(f"copy list: {repo.name}/{FILE} reads: {len(lst.items)} item(s), {len(lst.settings)} setting(s), "
          f"{len(lst.switches)} switch(es), {len(lst.env)} env line(s)")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
