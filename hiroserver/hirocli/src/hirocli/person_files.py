"""What a `hiro` run through sudo leaves in the person's own folders, given back to them (Linux and the Mac).

The person installs Hiro for themselves (`uv tool install hiroleague`) and runs `sudo hiro service install` from that
copy. Root's Python then writes its compiled files (``__pycache__``) into the copy, and on the Mac, whose sudo keeps
the person's HOME, root's uv writes into their uv cache. A folder of root's can't be emptied by the person, so
`uv tool upgrade --reinstall` and `uv tool uninstall` stopped half way ("Permission denied") and left no working `hiro`.
"""

from __future__ import annotations

import atexit
import os
import stat
import sys
from pathlib import Path

from hiro_commons.log import Logger
from hiro_commons.systemd_service import is_root

log = Logger.get("CLI.SERVICE")


def _give(path: Path, uid: int, gid: int) -> int:
    """``path`` to that owner when it is root's; 1 when it was given. A link is given, its target never. A file with
    another name elsewhere (a hard link) stays root's: it may be part of a program root runs."""
    st = os.lstat(path)
    if st.st_uid != 0 or (st.st_nlink > 1 and not stat.S_ISDIR(st.st_mode)):
        return 0
    os.chown(path, uid, gid, follow_symlinks=False)
    return 1


def give_back(folder: Path, uid: int, gid: int) -> int:
    """Everything of root's in ``folder``, itself too, to that owner; returns how many. Never through a link."""
    given = 0
    failed: OSError | None = None
    for root, dirs, files in os.walk(folder, followlinks=False):
        for path in (Path(root), *(Path(root) / name for name in (*dirs, *files))):
            try:
                given += _give(path, uid, gid)
            except FileNotFoundError:
                continue  # gone since it was listed: the person's own `hiro` or uv works there too
            except OSError as exc:
                failed = exc
    if failed is not None:
        log.warning("⚠️ Some files in your own copy of Hiro stay root's: an upgrade or a removal may need sudo — "
                    "HiroServer · service", error=str(failed), path=str(folder))
    return given


def give_back_program() -> int:
    """The running program's own folder (the person's uv tool), back to the person it belongs to. A program of root's
    (the service's release) has nobody to give it to."""
    folder = Path(sys.prefix)
    owner = folder.lstat()
    return give_back(folder, owner.st_uid, owner.st_gid) if owner.st_uid != 0 else 0


def give_back_uv_cache() -> int:
    """After root ran uv: uv's cache, when it is in the home of a person (the Mac's sudo keeps HOME), back to them,
    with the folders above it root made. Root's own cache has nobody to give it to."""
    home = Path(os.environ.get("HOME") or "/")
    owner = home.stat()
    cache = Path(os.environ.get("UV_CACHE_DIR") or Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "uv")
    if owner.st_uid == 0 or home not in cache.parents or not cache.is_dir():
        return 0
    above = [p for p in cache.parents if home in p.parents]
    return sum(_give(p, owner.st_uid, owner.st_gid) for p in above) + give_back(cache, owner.st_uid, owner.st_gid)


def _at_exit() -> None:
    try:
        give_back_program()
    except OSError as exc:  # the command's own outcome stands
        log.warning("⚠️ Your own copy of Hiro couldn't be checked for root's files — HiroServer · service", error=str(exc))


def give_back_at_exit() -> None:
    """Root's run ends by giving the program's folder back, however the command ends: compiled files are written as
    late as its last import. It also heals what an earlier run left."""
    if is_root():
        atexit.register(_at_exit)
