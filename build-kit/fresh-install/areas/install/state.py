"""What the install area reads of a running install, with the core's own Python (it imports the core to find its
workspace): the control port asked with or without its token, the settings a change left, the databases' journal, an
app folder's ACL. The same on Linux, the Mac and Windows, so each system's script calls it rather than parsing files
itself; the token is read and sent here, so it is never a command's argument another account could read.

    <the core's python> state.py workspace                          the default workspace's folder
    <the core's python> state.py data-dir                           the data folder (HIRO_DATA_DIR's, when set; else
                                                                    the installed service's)
    <the core's python> state.py port <code> <token> <method> <path> [<body>]
                                                                    the port answers that code (token: none, wrong,
                                                                    right; body: JSON, or tool:<name> for that
                                                                    tool's call)
    <the core's python> state.py ready <limit s>                    the port answers 200, within the limit
    <the core's python> state.py profile                            an AI profile the install has (empty when none)
    <the core's python> state.py uses <profile or -> <key>...        each AI use points at it (- for none)
    <the core's python> state.py wal                                data.db and workspace.db in WAL, and knowledge.db
                                                                    while knowledge is shown (any there is in WAL)
    <the core's python> state.py acl <folder> <uid>                 Linux: its ACL gives that account rwx, access and
                                                                    default (read from the extended attributes: Debian
                                                                    minimal and Ubuntu's cloud image have no getfacl)

Each prints what it read and exits 0 when it holds, 1 when not. Runs inside the throwaway machine only.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DATABASES = ("data.db", "knowledge.db", "workspace.db")
KNOWLEDGE_DB = "knowledge.db"
WRONG_TOKEN = "not-the-token"
# A POSIX ACL in an extended attribute: a 4-byte header, then 8-byte entries (tag, rights, id), little-endian
_ACL_HEADER = 4
_ACL_ENTRY = struct.Struct("<HHI")
ACL_USER = 0x02
ACL_MASK = 0x10
RWX = 7


def find_the_service() -> None:
    """Look for the installed service's data folder, as the `hiro` command does. A fix (Ground B, phase 13): the core's
    data left the person's folder, and only the `hiro` command looks for the service's."""
    from hirocli.domain.workspace import find_the_service as look

    look()


def workspace() -> Path:
    """The default workspace's folder, as the `hiro` command resolves it."""
    from hirocli.domain.workspace import resolve_workspace

    return Path(resolve_workspace()[0].path)


def data_dir() -> Path:
    from hirocli.domain.workspace import registry_path

    return registry_path().parent


def port_url(ws: Path) -> str:
    """The control port's address, from the workspace's config."""
    config = json.loads((ws / "config.json").read_text(encoding="utf-8-sig"))
    host = (config.get("http_host") or "127.0.0.1").strip() or "127.0.0.1"
    return f"http://{host}:{config['http_port']}"


def token_of(ws: Path, how: str) -> str | None:
    """The token a call shows: none, a wrong one, or this start's (read from the workspace, never printed)."""
    if how == "none":
        return None
    if how == "wrong":
        return WRONG_TOKEN
    if how == "right":
        return (ws / "run" / "control.token").read_text(encoding="ascii").strip()
    raise ValueError(f"token: none, wrong or right, not {how!r}")


def ask_port(ws: Path, how: str, method: str, path: str, body: str | None = None, timeout: float = 20) -> tuple[int, str]:
    """The control port's answer: its HTTP code and its words."""
    headers = {"Content-Type": "application/json"} if body is not None else {}
    token = token_of(ws, how)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    data = body.encode("utf-8") if body is not None else None
    request = urllib.request.Request(port_url(ws) + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.status, answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def body_of(given: str | None) -> str | None:
    """A call's body: ``tool:<name>`` is that tool's call with no parameters (no JSON to quote through a shell)."""
    if given is not None and given.startswith("tool:"):
        return json.dumps({"tool": given[len("tool:"):], "params": {}})
    return given


def port(ws: Path, want: int, how: str, method: str, path: str, body: str | None = None) -> bool:
    code, words = ask_port(ws, how, method, path, body_of(body))
    print(f"{method} {path}, token {how}: HTTP {code}\n{words[:2000]}")
    return code == want


def ready(ws: Path, limit_s: float, every_s: float = 2) -> bool:
    """The core answers its port with its token (a start writes a new one: read at each try)."""
    deadline = time.monotonic() + limit_s
    last = ""
    while True:
        try:
            code, _ = ask_port(ws, "right", "GET", "/status", timeout=10)
            last = f"HTTP {code}"
            if code == 200:
                print(f"the core answers its port ({last})")
                return True
        except (OSError, ValueError) as exc:  # not started yet: no config, no token, nothing listening
            last = str(exc)
        if time.monotonic() >= deadline:
            print(f"the core didn't answer within {limit_s:.0f} s: {last}")
            return False
        time.sleep(every_s)


def _prefs(ws: Path) -> dict:
    return json.loads((ws / "preferences.json").read_text(encoding="utf-8-sig"))


def profile(ws: Path) -> str:
    """An AI profile the install has, for a use to point at; empty when it has none."""
    return next(iter(_prefs(ws).get("ai", {}).get("profiles", {})), "")


def uses(ws: Path, want: str | None, keys: list[str]) -> bool:
    """Each use is in the settings, pointing at the profile (None: kept with no profile)."""
    found = _prefs(ws).get("ai", {}).get("uses", {})
    print(f"ai.uses: {json.dumps(found)}")
    missing = [k for k in keys if k not in found or found[k] != want]
    for key in missing:
        print(f"{key}: {found[key]!r}, not {want!r}" if key in found else f"{key}: not kept")
    return not missing


def journal(path: Path) -> str:
    """A SQLite file's journal from its header (bytes 18 and 19 are 2 in WAL), read without opening the database: a
    running core holds it."""
    with path.open("rb") as fh:
        header = fh.read(20)
    if len(header) < 20 or not header.startswith(b"SQLite format 3\x00"):
        return "not a database"
    return "wal" if header[18] == 2 and header[19] == 2 else "rollback"


def knowledge_shown() -> bool:
    """The knowledge feature is shown in the core's feature ledger (hidden by default)."""
    from hirocli.domain.features import feature_active

    return feature_active("knowledge")


def wal(ws: Path, knowledge: bool) -> bool:
    """Each database there is in WAL; data.db and workspace.db are always there, knowledge.db while knowledge is shown.
    A fix: knowledge.db was required, and since Ground B phase 9 a core with knowledge hidden never builds it."""
    ok = True
    for name in DATABASES:
        path = ws / "db" / name
        needed = name != KNOWLEDGE_DB or knowledge
        mode = journal(path) if path.exists() else "missing" if needed else "not made: knowledge is hidden"
        print(f"{path}: {mode}")
        ok = ok and (mode == "wal" or (not needed and not path.exists()))
    return ok


def acl_entries(raw: bytes) -> list[tuple[int, int, int]]:
    """A POSIX ACL's entries (tag, rights, id) from its extended attribute's bytes."""
    count = (len(raw) - _ACL_HEADER) // _ACL_ENTRY.size
    return [_ACL_ENTRY.unpack_from(raw, _ACL_HEADER + i * _ACL_ENTRY.size) for i in range(count)]


def acl_gives(raw: bytes, uid: int) -> bool:
    """The ACL gives that account rwx, and its mask lets it have them."""
    entries = acl_entries(raw)
    named = any(tag == ACL_USER and eid == uid and rights & RWX == RWX for tag, rights, eid in entries)
    masks = [rights for tag, rights, _ in entries if tag == ACL_MASK]
    return named and all(m & RWX == RWX for m in masks)


def acl(folder: Path, uid: int) -> bool:
    ok = True
    for name in ("system.posix_acl_access", "system.posix_acl_default"):
        try:
            raw = os.getxattr(folder, name)  # type: ignore[attr-defined]  # Linux only
        except OSError as exc:
            print(f"{folder} {name}: {exc}")
            ok = False
            continue
        gives = acl_gives(raw, uid)
        print(f"{folder} {name}: {acl_entries(raw)} (tag, rights, id); account {uid} rwx: {gives}")
        ok = ok and gives
    return ok


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    kind, rest = argv[0], argv[1:]
    find_the_service()
    if kind == "workspace":
        print(workspace())
        return 0
    if kind == "data-dir":
        print(data_dir())
        return 0
    if kind == "profile":
        print(profile(workspace()))
        return 0
    if kind == "port":
        want, how, method, path, *body = rest
        return 0 if port(workspace(), int(want), how, method, path, body[0] if body else None) else 1
    if kind == "ready":
        return 0 if ready(workspace(), float(rest[0])) else 1
    if kind == "uses":
        want, *keys = rest
        return 0 if uses(workspace(), None if want == "-" else want, keys) else 1
    if kind == "wal":
        return 0 if wal(workspace(), knowledge_shown()) else 1
    if kind == "acl":
        return 0 if acl(Path(rest[0]), int(rest[1])) else 1
    print(f"no such check: {kind}\n{__doc__}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
